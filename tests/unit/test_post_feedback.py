import asyncio

import pytest

from services.Entities import Option, Question
from services.post_feedback.Post_Feedback import Post_Feedback
from services.post_feedback.hashing import (
    CacheKeySpec,
    PostFeedbackHashingService,
)
from services.post_feedback.pipeline_parent import PipelineParts, PostFeedbackRunner
from services.post_feedback.pipelines import (
    GAP_PRIOR,
    LANGUAGE_OPTION,
    LANGUAGE_STEM,
    MISCONCEPTION,
    WORKING_MEMORY,
)
from services.post_feedback.response_templates import (
    MisconceptionPostFeedbackResponse,
    PrerequisitePostFeedbackResponse,
)


class _DataServiceStub:
    def __init__(self, content_gaps=None, skills=None):
        self.content_gaps = content_gaps or {}
        self.skills = skills or {}
        self.cache = {}

    def get_diagnoses(self, student_id):
        return []

    def get_content_gaps(self, student_id):
        return dict(self.content_gaps)

    def get_skill(self, skill_id):
        return self.skills.get(skill_id)

    def get_post_feedback(self, cache_key):
        return self.cache.get(cache_key)

    def upsert_post_feedback(self, cache_key, pipeline_type, template_version,
                             model, question_id, answer_id, post_feedback):
        self.cache[cache_key] = {
            'cache_key': cache_key,
            'pipeline_type': pipeline_type,
            'template_version': template_version,
            'model': model,
            'question_id': question_id,
            'answer_id': answer_id,
            'post_feedback': post_feedback,
        }


class _SkillStub:
    def __init__(self, content):
        self.skill_cluster_content = content


class _FakeRunner:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def run(self, context, **kwargs):
        self.calls.append((context, kwargs))
        return self.response


def _question():
    return Question(
        q_id='q1',
        question_type='mcq',
        question_text='Which statement is true?',
        explanation='The correct statement follows the rule.',
        options=[
            Option(option_id='q1-A', content='correct', is_correct=True,
                   display_order=0),
            Option(option_id='q1-B', content='wrong one', is_correct=False,
                   display_order=1, content_gap_type='Gap_Misconception',
                   misconception_tag='mixes up the rule',
                   distractor_reading_trap=True),
            Option(option_id='q1-C', content='wrong two', is_correct=False,
                   display_order=2, misconception_tag='ignores the unit'),
        ],
        attrs={
            'prerequisite_concept_ids': ['KC-1'],
            'language_challenging': True,
            'language_challenge_type': 'Negation',
            'variables_count': 3,
            'logical_steps': 2,
        },
    )


def test_hash_is_deterministic_and_context_sensitive():
    service = PostFeedbackHashingService()
    base = dict(
        pipeline_type='misconception',
        template_version='v1',
        model='model',
        question_id='q1',
        question_text='  Which   statement? ',
        explanation='Because.',
        answer_id='q1-B',
        extra_context={'misconception': 'mix up'},
    )
    first = service.hash_question_feedback(**base)
    second = service.hash_question_feedback(**base)
    assert first == second

    changed = dict(base)
    changed['answer_id'] = 'q1-C'
    assert service.hash_question_feedback(**changed) != first

    spec = CacheKeySpec(
        pipeline_type='misconception', template_version='v1', model='model',
        payload={'question_id': 'q1', 'text': 'a   b'})
    assert service.hash_spec(spec) == service.hash_spec(CacheKeySpec(
        pipeline_type='misconception', template_version='v1', model='model',
        payload={'question_id': 'q1', 'text': 'a b'}))


def test_build_requests_generates_independent_pipelines():
    data_service = _DataServiceStub(
        content_gaps={'KC-1': 'Gap_Absence'},
        skills={'KC-1': _SkillStub('The prerequisite rule.')})
    feedback = Post_Feedback(data_service)
    feedback.enabled = True
    feedback.runners = {
        GAP_PRIOR: _FakeRunner(None),
        MISCONCEPTION: _FakeRunner(None),
        LANGUAGE_STEM: _FakeRunner(None),
        LANGUAGE_OPTION: _FakeRunner(None),
        WORKING_MEMORY: _FakeRunner(None),
    }

    requests = feedback._build_requests(
        [_question()], {'language', 'working_memory'}, data_service.content_gaps)

    by_type = {}
    for request in requests:
        by_type.setdefault(request.pipeline_type, []).append(request)

    assert len(by_type[GAP_PRIOR]) == 1
    assert by_type[GAP_PRIOR][0].metadata == {'prerequisiteConceptId': 'KC-1'}
    assert by_type[GAP_PRIOR][0].context['prerequisite_summary'] == 'The prerequisite rule.'
    assert {item.answer_id for item in by_type[MISCONCEPTION]} == {'q1-B', 'q1-C'}
    assert len(by_type[LANGUAGE_STEM]) == 1
    assert [item.answer_id for item in by_type[LANGUAGE_OPTION]] == ['q1-B']
    assert len(by_type[WORKING_MEMORY]) == 1


def test_generate_async_returns_all_generated_items():
    data_service = _DataServiceStub()
    feedback = Post_Feedback(data_service)
    feedback.enabled = True
    misconception = _FakeRunner(MisconceptionPostFeedbackResponse(
        misconception_callout='Mixes up the rule.',
        edited_explanation='Use the stated rule instead.'))
    feedback.runners = {MISCONCEPTION: misconception}

    items = asyncio.run(feedback.generate_async('S1', [_question()], []))

    assert len(items) == 2
    assert {item['optionId'] for item in items} == {'q1-B', 'q1-C'}
    assert all(item['pipelineType'] == MISCONCEPTION for item in items)
    assert all(item['text'] for item in items)
    assert len(misconception.calls) == 2


def test_runner_caches_validated_response():
    pytest.importorskip('jinja2')
    from jinja2 import Template

    class CountingRunner(PostFeedbackRunner):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.calls = 0

        async def call_model(self, rendered_prompt):
            self.calls += 1
            return PrerequisitePostFeedbackResponse(
                prerequisite_callout='Recall the rule.',
                edited_explanation='Apply it here.')

    parts = PipelineParts(
        pipeline_type='gap_prior',
        template_version='v1',
        template=Template('{{ question_text }}'),
        response_model=PrerequisitePostFeedbackResponse,
        model='test-model',
    )
    cache = _DataServiceStub()
    runner = CountingRunner(parts, object(), cache=cache)
    kwargs = dict(
        question_id='q1',
        question_text='Question?',
        explanation='Because.',
    )
    first = asyncio.run(runner.run({'question_text': 'Question?'}, **kwargs))
    second = asyncio.run(runner.run({'question_text': 'Question?'}, **kwargs))

    assert first == second
    assert runner.calls == 1
    assert len(cache.cache) == 1
