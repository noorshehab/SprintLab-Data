"""API-to-service adapters for analytics workflows."""
from __future__ import annotations
from typing import Any
from uuid import uuid4

from services.log_setup import get_logger

log = get_logger('pipelines')


def _answer_tuple(answer, match_id: str, date: str = '') -> tuple:
    """Map an API answer onto the Response-table tuple contract."""
    option_id = getattr(answer, 'optionId', None)
    response = option_id if option_id is not None else getattr(answer, 'response', None)
    return (match_id,
            getattr(answer, 'date', None) or date,
            answer.questionId,
            response,
            None,
            bool(getattr(answer, 'timeout', False)),
            getattr(answer, 'responseTimeSeconds', 0.0),
            getattr(answer, 'stressTrigger', 0),
            getattr(answer, 'hintsUsed', 0),
            getattr(answer, 'answerTag', None))


def _answer_tuples(answers, match_id: str, date: str = '') -> list[tuple]:
    return [_answer_tuple(a, match_id, date) for a in answers]


def run_diagnostics(runtime, student_id: str, answers,
                    match_id: str | None = None) -> dict[str, Any]:
    analytics = runtime['analytics']
    match_id = match_id or f"diagnostics-{uuid4()}"
    responses = _answer_tuples(answers, match_id)
    return analytics.run_diagnostics(student_id, responses, match_id=match_id)


def complete_match(runtime, match: dict) -> dict[str, Any]:
    return runtime['analytics'].complete_match(match)
