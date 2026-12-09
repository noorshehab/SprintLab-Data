from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

from services.answer_tagging import GAP_MISCONCEPTION, normalize_content_gap_type
from services.log_setup import get_logger
from services.post_feedback.hashing import PostFeedbackHashingService
from services.post_feedback.pipeline_parent import (
    PostFeedbackRunner,
    build_openrouter_instructor_client,
)
from services.post_feedback.pipelines import (
    GAP_PRIOR,
    LANGUAGE_OPTION,
    LANGUAGE_STEM,
    MISCONCEPTION,
    WORKING_MEMORY,
    build_pipeline_parts,
)

log = get_logger('Post_Feedback')

_CALLOUT_FIELDS = (
    'language_difficulty_source',
    'extracted_info',
    'misconception_callout',
    'prerequisite_callout',
)
_TRUE_VALUES = {'true', '1', 'yes', 'y'}


@dataclass(frozen=True)
class FeedbackRequest:
    pipeline_type: str
    context: dict[str, Any]
    question_id: str
    question_text: str
    explanation: str
    diagnosis: str | None = None
    answer_id: str | None = None
    metadata: dict[str, Any] | None = None


class Post_Feedback:
    def __init__(
        self,
        data_service,
        *,
        client: Any | None = None,
        enabled: bool | None = None,
        model: str | None = None,
    ) -> None:
        self.data_service = data_service
        self.model = model or os.getenv('POST_FEEDBACK_MODEL') or 'google/gemini-2.5-flash'
        if enabled is None:
            flag = os.getenv('POST_FEEDBACK_ENABLED')
            if flag is None:
                enabled = client is not None or bool(os.getenv('OPENROUTER_API_KEY'))
            else:
                enabled = flag.strip().lower() not in {'0', 'false', 'no', 'off'}
        self.enabled = bool(enabled)
        self.client = client
        self.hashing_service = PostFeedbackHashingService()
        self.runners: dict[str, PostFeedbackRunner] = {}

        if self.enabled and self.client is None:
            api_key = os.getenv('OPENROUTER_API_KEY')
            if not api_key:
                log.warning("post feedback disabled: OPENROUTER_API_KEY is not set")
                self.enabled = False
            else:
                self.client = build_openrouter_instructor_client(api_key)

        if self.enabled:
            for pipeline_type, parts in build_pipeline_parts().items():
                parts = replace(parts, model=self.model)
                self.runners[pipeline_type] = PostFeedbackRunner(
                    parts,
                    self.client,
                    cache=self.data_service,
                    hashing_service=self.hashing_service,
                )

    def generate(
        self,
        student_id: str,
        questions: list[Any],
        diagnoses: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if not self.enabled or not questions:
            return []
        coro = self.generate_async(student_id, questions, diagnoses)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()

    async def generate_async(
        self,
        student_id: str,
        questions: list[Any],
        diagnoses: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if not self.enabled or not questions:
            return []

        if diagnoses is None:
            diagnoses = self.data_service.get_diagnoses(student_id) or []
        diagnosis_set = set(diagnoses or [])

        needs_gaps = any(
            getattr(getattr(question, 'attrs', None),
                    'prerequisite_concept_ids', None)
            for question in questions if question is not None
        )
        content_gaps = (
            self.data_service.get_content_gaps(student_id) or {}
            if needs_gaps else {}
        )

        requests = self._build_requests(questions, diagnosis_set, content_gaps)
        if not requests:
            return []

        results = await asyncio.gather(
            *(self._run_request(request) for request in requests),
            return_exceptions=True,
        )
        items = []
        for request, result in zip(requests, results):
            if isinstance(result, BaseException):
                log.warning("post feedback request failed | pipeline=%s question=%s error=%s",
                            request.pipeline_type, request.question_id, result)
                continue
            if result is not None:
                items.append(result)
        return items

    async def _run_request(self, request: FeedbackRequest) -> dict[str, Any] | None:
        runner = self.runners.get(request.pipeline_type)
        if runner is None:
            return None
        response = await runner.run(
            request.context,
            question_id=request.question_id,
            question_text=request.question_text,
            explanation=request.explanation,
            diagnosis=request.diagnosis,
            answer_id=request.answer_id,
            extra_context=request.context,
        )
        payload = response.model_dump()
        item = {
            'questionId': request.question_id,
            'pipelineType': request.pipeline_type,
            'optionId': request.answer_id,
            'callout': _callout(payload),
            'editedExplanation': payload.get('edited_explanation', ''),
            'text': response.combined_text,
            'response': payload,
        }
        if request.metadata:
            item.update(request.metadata)
        return item

    def _build_requests(
        self,
        questions: list[Any],
        diagnoses: set[str],
        content_gaps: dict[str, str],
    ) -> list[FeedbackRequest]:
        requests: list[FeedbackRequest] = []
        for question in questions:
            if question is None:
                continue
            question_id = str(getattr(question, 'id', None)
                              or getattr(question, 'q_id', ''))
            question_text = getattr(question, 'question_text', '') or ''
            explanation = getattr(question, 'explanation', '') or ''
            attrs = getattr(question, 'attrs', None)

            requests.extend(self._gap_prior_requests(
                question_id, question_text, explanation, attrs, content_gaps))
            requests.extend(self._misconception_requests(
                question_id, question_text, explanation, question))
            requests.extend(self._language_requests(
                question_id, question_text, explanation, question, diagnoses))
            requests.extend(self._working_memory_requests(
                question_id, question_text, explanation, question, diagnoses))
        return requests

    def _gap_prior_requests(
        self,
        question_id: str,
        question_text: str,
        explanation: str,
        attrs: Any,
        content_gaps: dict[str, str],
    ) -> list[FeedbackRequest]:
        if GAP_PRIOR not in self.runners:
            return []
        prerequisite_ids = getattr(attrs, 'prerequisite_concept_ids', None) or []
        for prerequisite_id in prerequisite_ids:
            if prerequisite_id not in content_gaps:
                continue
            skill = self.data_service.get_skill(prerequisite_id)
            summary = getattr(skill, 'skill_cluster_content', None) or prerequisite_id
            context = {
                'question_text': question_text,
                'explanation': explanation,
                'prerequisite_concept_id': prerequisite_id,
                'prerequisite_summary': summary,
            }
            return [FeedbackRequest(
                pipeline_type=GAP_PRIOR,
                context=context,
                question_id=question_id,
                question_text=question_text,
                explanation=explanation,
                diagnosis=content_gaps.get(prerequisite_id),
                metadata={'prerequisiteConceptId': prerequisite_id},
            )]
        return []

    def _misconception_requests(
        self,
        question_id: str,
        question_text: str,
        explanation: str,
        question: Any,
    ) -> list[FeedbackRequest]:
        if MISCONCEPTION not in self.runners:
            return []
        requests = []
        for index, option in enumerate(getattr(question, 'options', None) or []):
            if getattr(option, 'is_correct', False):
                continue
            gap_type = normalize_content_gap_type(
                getattr(option, 'content_gap_type', None))
            misconception = (
                getattr(option, 'misconception_tag', None) or '').strip()
            if gap_type != GAP_MISCONCEPTION and not misconception:
                continue
            option_id = str(getattr(option, 'option_id', '') or '') or None
            option_label = _option_label(option, index)
            option_content = getattr(option, 'content', '') or ''
            context = {
                'question_text': question_text,
                'option_label': option_label,
                'option_content': option_content,
                'misconception': misconception or option_content,
                'explanation': explanation,
            }
            requests.append(FeedbackRequest(
                pipeline_type=MISCONCEPTION,
                context=context,
                question_id=question_id,
                question_text=question_text,
                explanation=explanation,
                answer_id=option_id,
                metadata={'optionId': option_id, 'optionLabel': option_label},
            ))
        return requests

    def _language_requests(
        self,
        question_id: str,
        question_text: str,
        explanation: str,
        question: Any,
        diagnoses: set[str],
    ) -> list[FeedbackRequest]:
        if 'language' not in diagnoses:
            return []
        challenge_type = (
            getattr(question, 'language_challenge_type', None) or 'None')
        requests = []
        if LANGUAGE_STEM in self.runners and (
                getattr(question, 'language_challenging', False)
                or challenge_type != 'None'):
            context = {
                'question_text': question_text,
                'explanation': explanation,
                'language_challenge_type': challenge_type,
                'language_diagnosis': 'language',
            }
            requests.append(FeedbackRequest(
                pipeline_type=LANGUAGE_STEM,
                context=context,
                question_id=question_id,
                question_text=question_text,
                explanation=explanation,
                diagnosis='language',
            ))

        if LANGUAGE_OPTION not in self.runners:
            return requests
        for index, option in enumerate(getattr(question, 'options', None) or []):
            if getattr(option, 'is_correct', False):
                continue
            if not _is_truthy(getattr(option, 'distractor_reading_trap', False)):
                continue
            option_id = str(getattr(option, 'option_id', '') or '') or None
            option_label = _option_label(option, index)
            context = {
                'question_text': question_text,
                'option_label': option_label,
                'option_content': getattr(option, 'content', '') or '',
                'explanation': explanation,
                'language_challenge_type': challenge_type,
                'language_diagnosis': 'language',
            }
            requests.append(FeedbackRequest(
                pipeline_type=LANGUAGE_OPTION,
                context=context,
                question_id=question_id,
                question_text=question_text,
                explanation=explanation,
                diagnosis='language',
                answer_id=option_id,
                metadata={'optionId': option_id, 'optionLabel': option_label},
            ))
        return requests

    def _working_memory_requests(
        self,
        question_id: str,
        question_text: str,
        explanation: str,
        question: Any,
        diagnoses: set[str],
    ) -> list[FeedbackRequest]:
        if 'working_memory' not in diagnoses or WORKING_MEMORY not in self.runners:
            return []
        context = {
            'diagnosis': 'working_memory',
            'question_text': question_text,
            'explanation': explanation,
            'variables_count': getattr(question, 'variables_count', 0) or 0,
            'logical_steps': getattr(question, 'logical_steps', 0) or 0,
        }
        return [FeedbackRequest(
            pipeline_type=WORKING_MEMORY,
            context=context,
            question_id=question_id,
            question_text=question_text,
            explanation=explanation,
            diagnosis='working_memory',
        )]


def _callout(payload: dict[str, Any]) -> str:
    for field in _CALLOUT_FIELDS:
        value = payload.get(field)
        if value:
            return str(value).strip()
    return ''


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in _TRUE_VALUES


def _option_label(option: Any, index: int) -> str:
    try:
        order = int(getattr(option, 'display_order', index))
    except (TypeError, ValueError):
        order = index
    if 0 <= order < 26:
        return chr(ord('A') + order)
    return f'Option {order}'
