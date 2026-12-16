"""Validate the backend's immutable per-player completed-match event."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

EVENT_TYPE = 'student.question-history.recorded.v1'
MAX_EVENT_BYTES = 16 * 1024 * 1024


class InvalidHistoryEvent(ValueError):
    """A permanent contract error; messages never include the original payload."""


def _require(condition, message):
    if not condition:
        raise InvalidHistoryEvent(message)


def _object(value):
    _require(isinstance(value, dict), 'Expected a JSON object.')
    return value


def _integer(value, minimum=0, maximum=2**63 - 1):
    _require(type(value) is int and minimum <= value <= maximum, 'Invalid integer field.')
    return value


def _identifier(value):
    _require(isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,18}', value)
             and int(value) <= 2**63 - 1, 'Expected a positive Int64 decimal string.')


def _uuid(value):
    _require(isinstance(value, str), 'Expected a canonical UUID.')
    try:
        _require(str(UUID(value)) == value and UUID(value).int != 0, 'Expected a canonical UUID.')
    except (ValueError, AttributeError) as exc:
        raise InvalidHistoryEvent('Expected a canonical UUID.') from exc


def _text(value, maximum):
    _require(isinstance(value, str) and bool(value.strip()) and len(value) <= maximum,
             'Invalid text field.')


def _utc(value):
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        _require(stamp.utcoffset() == timedelta(0), 'Expected a UTC timestamp.')
        return stamp
    except (ValueError, TypeError, AttributeError) as exc:
        raise InvalidHistoryEvent('Invalid UTC timestamp.') from exc


def _seconds(value, milliseconds):
    _require(type(value) in (int, float) and math.isfinite(value)
             and Decimal(str(value)) == Decimal(milliseconds) / 1000,
             'Seconds do not match the measured milliseconds.')


def _response(answer):
    response = answer['response']
    if response is None:
        return  # Legacy/missing selection is unknown, not an invented timeout.
    _uuid(answer['questionId'])
    response = _object(response)
    fields = ['selectedChoiceId', 'selectedAnswer', 'answerText', 'ordering', 'matching', 'dragDrop']
    _require(set(response) == set(fields), 'Invalid typed response fields.')
    for field in fields[3:]:
        _require(type(response[field]) is list and len(response[field]) <= 100, 'Invalid response list.')
    active = [response[fields[0]] is not None, response[fields[1]] is not None,
              response[fields[2]] is not None] + [bool(response[key]) for key in fields[3:]]
    types = ['mcq', 'trueorfalse', 'fillblank', 'ordering', 'matchingpairs', 'draganddrop']
    kind = answer['questionType'].lower()
    _require(kind in types and sum(active) == 1 and active[types.index(kind)],
             'Response does not match question type.')
    if response['selectedChoiceId'] is not None:
        _text(response['selectedChoiceId'], 80)
    if response['selectedAnswer'] is not None:
        _require(type(response['selectedAnswer']) is bool, 'Expected a boolean selection.')
    if response['answerText'] is not None:
        _require(isinstance(response['answerText'], str) and len(response['answerText']) <= 4000,
                 'Invalid fill-blank response.')
    for row in response['ordering']:
        row = _object(row)
        _text(row['itemId'], 80)
        _integer(row['selectedPosition'])
    for row in response['matching']:
        row = _object(row)
        _text(row['leftPairId'], 80)
        _text(row['selectedRightPairId'], 80)
    for row in response['dragDrop']:
        row = _object(row)
        _integer(row['blankNumber'])
        _text(row['selectedOptionId'], 80)


def validate_event(event):
    """Return the same validated data; do not transform identities or run analytics."""
    try:
        event = _object(event)
        _require(event['eventType'] == EVENT_TYPE and type(event['schemaVersion']) is int
                 and event['schemaVersion'] == 1, 'Unsupported event type or schema version.')
        _uuid(event['eventId'])
        _require(event['source'] == 'sprintlabs.backend', 'Unsupported event source.')
        _require(isinstance(event['environment'], str)
                 and re.fullmatch(r'[A-Za-z0-9._-]{1,64}', event['environment']), 'Invalid environment identity.')
        _identifier(event['matchId'])
        _identifier(event['playerProfileId'])
        _utc(event['occurredAtUtc'])
        match = _object(event['match'])
        _text(match['matchCode'], 64)
        _require(match['mirrorRoomId'] is None or
                 isinstance(match['mirrorRoomId'], str) and len(match['mirrorRoomId']) <= 128,
                 'Invalid room identifier.')
        _require(match['matchType'] in ('Ranked', 'Friendly', 'Private'), 'Invalid match type.')
        if match['communityId'] is not None:
            _identifier(match['communityId'])
        _require(_utc(match['startedAtUtc']) <= _utc(match['endedAtUtc']), 'Invalid match period.')
        _integer(match['totalPlayers'], 1, 128)
        result = _object(event['result'])
        for field in ['correctAnswers', 'wrongAnswers', 'maxStreak', 'answerTimeTotalMs', 'questionTimeTotalMs']:
            _integer(result[field])
        _integer(result['position'], 1, match['totalPlayers'])
        _require(type(result['isWinner']) is bool and result['isWinner'] == (result['position'] == 1),
                 'Invalid placement result.')
        answers = event['answers']
        _require(type(answers) is list and len(answers) <= 1000, 'Invalid answer list.')
        streak = maximum = correct = elapsed = allowed = 0
        for index, answer in enumerate(answers, 1):
            answer = _object(answer)
            _require(type(answer['sequence']) is int and answer['sequence'] == index, 'Invalid answer order.')
            _text(answer['questionType'], 64)
            if answer['questionId'] is not None:
                _uuid(answer['questionId'])
            if answer['legacyQuestionId'] is not None:
                _identifier(answer['legacyQuestionId'])
            _require(type(answer['isCorrect']) is bool, 'Invalid correctness field.')
            elapsed += _integer(answer['answerTimeMs'], maximum=2**31 - 1)
            allowed += _integer(answer['questionTimeMs'], 1, 2**31 - 1)
            _require(answer['answerTimeMs'] <= answer['questionTimeMs'], 'Invalid answer timing.')
            _seconds(answer['elapsedSeconds'], answer['answerTimeMs'])
            _seconds(answer['allowedSeconds'], answer['questionTimeMs'])
            _require(type(answer['streakBeforeAnswer']) is int and answer['streakBeforeAnswer'] == streak,
                     'Invalid streak sequence.')
            correct += int(answer['isCorrect'])
            streak = streak + 1 if answer['isCorrect'] else 0
            _require(type(answer['streakAfterAnswer']) is int and answer['streakAfterAnswer'] == streak,
                     'Invalid streak result.')
            maximum = max(maximum, streak)
            _require(answer['timedOut'] is None or type(answer['timedOut']) is bool, 'Invalid timeout field.')
            for field in ['stressTrigger', 'hintsUsed']:
                if answer[field] is not None:
                    _integer(answer[field])
            _response(answer)
        _require((correct, len(answers) - correct, maximum, elapsed, allowed) ==
                 (result['correctAnswers'], result['wrongAnswers'], result['maxStreak'],
                  result['answerTimeTotalMs'], result['questionTimeTotalMs']), 'Answer totals do not match results.')
        return event
    except (KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise InvalidHistoryEvent('Missing or invalid event fields.') from exc


def _unique_keys(pairs):
    value = {}
    for key, item in pairs:
        _require(key not in value, 'Duplicate JSON keys are not allowed.')
        value[key] = item
    return value


def _non_finite(_):
    raise InvalidHistoryEvent('Non-finite JSON number.')


def decode_event(body: bytes):
    _require(isinstance(body, bytes) and len(body) <= MAX_EVENT_BYTES, 'Invalid event body size.')
    try:
        event = json.loads(body.decode('utf-8'), object_pairs_hook=_unique_keys, parse_constant=_non_finite)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise InvalidHistoryEvent('Invalid JSON event.') from exc
    return validate_event(event)
