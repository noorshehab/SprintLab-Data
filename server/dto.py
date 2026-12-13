"""Entity -> DTO serializers (whitelisted fields, never raw entities)."""
from __future__ import annotations
import math
import json
from typing import Any

OPTION_DTO_FIELDS = [
    'option_id', 'content', 'is_correct', 'display_order',
    'content_gap_type', 'misconception_tag', 'distractor_reading_trap',
    'distractor_impulsive', 'prior_skill_reference',
]

QUESTION_DTO_FIELDS = [
    #identity / taxonomy
    'id', 'question_type', 'question_text', 'explanation', 'question_language',
    'skill_cluster_id', 'skill_ids', 'unit_id', 'lesson_id',
    'subject', 'grade', 'grade_band',
    #serving-relevant derived + treated fields
    'difficulty_level', 'language_level', 'reasoning_level',
    'cognitive_load', 'cognitive_load_index', 'time_pressure_index', 'logical_steps',
    'theoretical_time',
    'variables_count', 'time_pressure_flag', 'visual_dependency',
    'multi_concept_flag', 'bloom_taxonomy_level',
    #BKT parameters
    'p_t', 'p_s', 'p_g',
    #content needed for future reprocessing
    'question_text', 'correct_answer_content',
    #A-Tags presence flag
    'option_count',
]


def _scalar(value: Any) -> Any:
    if isinstance(value, set):
        return list(value)
    if hasattr(value, 'item') and not isinstance(value, (str, bytes)):
        try:
            value = value.item()
        except (TypeError, ValueError):
            pass
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _serialize_option(opt: Any) -> dict[str, Any]:
    out = {}
    for field in OPTION_DTO_FIELDS:
        out[field] = _scalar(getattr(opt, field, None))
    return out


def question_dto(q: Any) -> dict[str, Any]:
    out = {}
    for field in QUESTION_DTO_FIELDS:
        if field == 'option_count':
            out['option_count'] = len(getattr(q, 'options', []))
            continue
        out[field] = _scalar(getattr(q, field, None))
    # serialize options
    out['options'] = [_serialize_option(opt) for opt in getattr(q, 'options', [])]
    if getattr(q, 'atlas_source', None) is not None:
        # Typed answer structure and original Atlas IDs are never flattened.
        # Pydantic serializes Decimal as a string inside an Any response model.
        # Re-read the retained JSON so its numeric contract remains numeric.
        source = json.loads(q.atlas_source_json)
        out['atlasDefinition'] = source
        out['timerSeconds'] = source['timerSeconds']
        out['analyticsReady'] = q.analytics_ready
    return out


def match_questions_dto(questions: list[dict]) -> list[dict[str, Any]]:
    """set_match returns [{'q': entity, 'difficulty': x, 'unit': y,
    'pre_hint_ids': [...]}]. preHintIds lists the match pre_hints to show
    right before this question."""
    return [{'question': question_dto(item['q']),
             'difficulty': item['difficulty'],
             'unit': item['unit'],
             'preHintIds': list(item.get('pre_hint_ids') or [])}
            for item in questions]


def treatment_dto(row: dict[str, Any]) -> dict[str, Any]:
    return {
        'diagnosisId': row['diagnosis_id'],
        'questionAttribute': row['question_attribute'],
        'queryOperator': row.get('query_operator', '='),
        'value': row.get('value'),
    }


def student_dto(s: Any, data_service: Any) -> dict[str, Any]:
    return {
        'studentId': s.id,
        'priors': data_service.get_priors(s.id),
        'contentGaps': data_service.get_content_gaps(s.id),
        'diagnoses': data_service.get_diagnoses(s.id),
        'treatments': [treatment_dto(row) for row in data_service.get_treatments(s.id)],
        'responsesCount': data_service.count_responses(s.id),
    }


def response_dto(record: dict[str, Any]) -> dict[str, Any]:
    answer_tags = record.get('answerTags')
    if answer_tags is None:
        answer_tag = record.get('answerTag')
        answer_tags = [answer_tag] if answer_tag else []
    return {
        'matchId': record['matchId'],
        'date': record.get('date'),
        'questionId': record['questionId'],
        'optionId': record.get('optionId'),
        'response': record.get('response'),
        'error': bool(record.get('error')),
        'timeout': bool(record.get('timeout')),
        'responseTimeSeconds': float(record.get('responseTimeSeconds') or 0.0),
        'stressTrigger': int(record.get('stressTrigger') or 0),
        'hintsUsed': int(record.get('hintsUsed') or 0),
        'answerTag': record.get('answerTag') or (answer_tags[0] if answer_tags else None),
        'answerTags': answer_tags,
    }


def hint_dto(hint: Any) -> dict[str, Any]:
    out = {'hintId': hint.hint_id, 'hintText': hint.get_text()}
    for field in ('diagnosis', 'hint_type',
                  'question_id', 'hint_order'):
        if hasattr(hint, field):
            out[field] = getattr(hint, field)
    return out
