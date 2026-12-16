"""Strict wire validation; errors contain no database or secret details."""
import hashlib
import json
import re
from decimal import Decimal
from uuid import UUID

MAX_BODY = 16 * 1024 * 1024
MAX_CHUNK = 8 * 1024 * 1024
MAX_IMAGE = 5 * 1024 * 1024


class CatalogError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require(condition, message='Invalid catalog content.', status=400):
    if not condition:
        raise CatalogError(message, status)


def uuid(value):
    try:
        parsed = UUID(value)
        require(parsed.int != 0 and str(parsed) == value, 'Expected a canonical nonempty UUID.')
    except (ValueError, TypeError, AttributeError):
        raise CatalogError('Expected a canonical nonempty UUID.') from None
    return value


def digest(value):
    return hashlib.sha256(utf8(value)).hexdigest()


def utf8(value):
    require(isinstance(value, str), 'Expected a JSON string.')
    try:
        return value.encode('utf-8')
    except UnicodeEncodeError:
        raise CatalogError('Invalid UTF-8 text.') from None


def hash_value(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value), 'Invalid SHA256.')
    return value


def _pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, 'Duplicate JSON property.')
        result[key] = value
    return result


def parse(raw, limit=MAX_CHUNK):
    require(len(utf8(raw)) <= limit, 'Catalog payload exceeds its limit.')
    try:
        value = json.loads(raw, object_pairs_hook=_pairs, parse_float=Decimal,
                           parse_constant=lambda _: require(False, 'Non-finite JSON number.'))
    except (ValueError, TypeError, RecursionError):
        raise CatalogError('Invalid JSON object.') from None
    require(isinstance(value, dict), 'Expected a JSON object.')
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            utf8(item)
        elif isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return value


def verified(raw, expected, limit=MAX_CHUNK):
    hash_value(expected)
    require(isinstance(raw, str), 'Expected a JSON string.')
    require(len(utf8(raw)) <= limit, 'Catalog payload exceeds its limit.')
    require(digest(raw) == expected, 'Content hash does not match.')
    return parse(raw, limit)


def integer(value, minimum=0):
    require(type(value) is int and value >= minimum, 'Invalid nonnegative integer.')


def text(value, maximum=4000):
    require(isinstance(value, str) and value.strip() and len(value) <= maximum, 'Invalid text.')


def unique_rows(rows, key, minimum=0, maximum=None):
    require(isinstance(rows, list) and len(rows) >= minimum
            and (maximum is None or len(rows) <= maximum), 'Invalid catalog item count.')
    result = {}
    for row in rows:
        require(isinstance(row, dict), 'Invalid catalog item.')
        item_id = uuid(row.get(key))
        require(item_id not in result, 'Duplicate catalog ID.')
        result[item_id] = row
    return result


def taxonomy(value, context_id):
    require(isinstance(value, dict), 'Missing taxonomy.')
    context = value.get('context')
    require(isinstance(context, dict) and uuid(context.get('contextId')) == context_id, 'Context mismatch.')
    for key in ('curriculumId', 'gradeId', 'languageId', 'subjectId', 'termId'):
        uuid(context.get(key))
    for key in ('curriculum', 'language', 'subject'):
        text(context.get(key), 255)
    integer(context.get('grade'), 1)
    integer(context.get('term'))
    units = unique_rows(value.get('units'), 'unitId')
    lessons = unique_rows(value.get('lessons'), 'lessonId')
    skills = unique_rows(value.get('skills'), 'skillClusterId')
    for unit in units.values():
        integer(unit.get('number'), 1)
        text(unit.get('title'))
    for lesson in lessons.values():
        require(uuid(lesson.get('unitId')) in units, 'Lesson has no declared unit.')
        integer(lesson.get('number'), 1)
        text(lesson.get('title'))
    for skill in skills.values():
        require(uuid(skill.get('lessonId')) in lessons, 'Skill has no declared lesson.')
        integer(skill.get('position'))
        text(skill.get('name'))
    return context, units, lessons, skills


def manifest(raw, expected, environment):
    value = verified(raw, expected, MAX_BODY)
    require(type(value.get('schemaVersion')) is int and value['schemaVersion'] == 1, 'Unknown catalog schema.')
    uuid(value.get('publicationId'))
    uuid(value.get('contextId'))
    require(value.get('environment') == environment, 'Catalog environment mismatch.')
    integer(value.get('expectedGeneration'))
    questions = unique_rows(value.get('questions'), 'questionId', 1, 5000)
    for question in questions.values():
        hash_value(question.get('sourceSha256'))
        if question.get('replacesQuestionId') is not None:
            require(uuid(question['replacesQuestionId']) != question['questionId'], 'A revision cannot replace itself.')
    assets = unique_rows(value.get('assets'), 'imageId')
    for asset in assets.values():
        hash_value(asset.get('sha256'))
        integer(asset.get('length'), 1)
        require(asset['length'] <= MAX_IMAGE and asset.get('contentType') == 'image/png', 'Invalid image declaration.')
    taxonomy(value.get('taxonomy'), value['contextId'])
    return value
