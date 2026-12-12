from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, TypeVar

try:
    import instructor
    from jinja2 import Template
    from openai import AsyncOpenAI
except ImportError:
    instructor = None
    Template = Any
    AsyncOpenAI = None

from pydantic import BaseModel

from services.log_setup import get_logger
from services.post_feedback.hashing import PostFeedbackHashingService

ResponseModelT = TypeVar("ResponseModelT", bound=BaseModel)
log = get_logger('PostFeedbackRunner')


@dataclass(frozen=True)
class PipelineParts(Generic[ResponseModelT]):
    """Composed parts that define a single post-feedback pipeline."""
    pipeline_type: str
    template_version: str
    template: Template
    response_model: type[ResponseModelT]
    model: str = "google/gemini-2.5-flash"
    max_retries: int = 3


class PostFeedbackRunner(Generic[ResponseModelT]):
    """Executes a composed pipeline: render template -> call LLM -> validate BaseModel."""

    def __init__(
        self,
        parts: PipelineParts[ResponseModelT],
        instructor_client: instructor.AsyncInstructor,
        cache: Any | None = None,
        hashing_service: PostFeedbackHashingService | None = None,
    ) -> None:
        self.parts = parts
        self.client = instructor_client
        self.cache = cache
        self.hashing_service = hashing_service or PostFeedbackHashingService()

    def build_prompt(self, query_context: dict[str, Any]) -> str:
        return self.parts.template.render(**query_context)

    async def call_model(self, rendered_prompt: str) -> ResponseModelT:
        return await self.client.chat.completions.create(
            model=self.parts.model,
            messages=[{"role": "user", "content": rendered_prompt}],
            response_model=self.parts.response_model,
            max_retries=self.parts.max_retries,
            extra_body={
                "provider": {
                    "require_parameters": True,
                    "allow_fallbacks": True,
                }
            },
        )

    async def run(
        self,
        query_context: dict[str, Any],
        *,
        question_id: str,
        question_text: str,
        explanation: str,
        diagnosis: str | None = None,
        answer_id: str | None = None,
        extra_context: dict[str, Any] | None = None,
    ) -> ResponseModelT:
        cache_key = self.hashing_service.hash_question_feedback(
            pipeline_type=self.parts.pipeline_type,
            template_version=self.parts.template_version,
            model=self.parts.model,
            question_id=question_id,
            question_text=question_text,
            explanation=explanation,
            diagnosis=diagnosis,
            answer_id=answer_id,
            extra_context=extra_context,
        )

        if self.cache is not None:
            cached = self.cache.get_post_feedback(cache_key)
            if cached is not None:
                try:
                    return self.parts.response_model.model_validate(
                        cached.get('post_feedback'))
                except Exception as exc:
                    log.warning("invalid cached post feedback | key=%s error=%s",
                                cache_key, exc)

        rendered_prompt = self.build_prompt(query_context)
        result = await self.call_model(rendered_prompt)

        if self.cache is not None:
            try:
                self.cache.upsert_post_feedback(
                    cache_key,
                    self.parts.pipeline_type,
                    self.parts.template_version,
                    self.parts.model,
                    question_id,
                    answer_id,
                    result.model_dump(),
                )
            except Exception as exc:
                log.warning("failed to cache post feedback | key=%s error=%s",
                            cache_key, exc)
        return result


def build_openrouter_instructor_client(api_key: str) -> instructor.AsyncInstructor:
    if instructor is None or AsyncOpenAI is None:
        raise RuntimeError(
            "post feedback dependencies are not installed: "
            "install openai, instructor and jinja2")
    raw_client = AsyncOpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
    )
    return instructor.from_openai(raw_client, mode=instructor.Mode.TOOLS)