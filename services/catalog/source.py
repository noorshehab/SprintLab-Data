"""Atlas source semantics and lossless native Question projection."""
from collections import Counter
from decimal import Decimal

from services.catalog.validation import integer, parse, require, text, uuid, taxonomy

TYPES = {'MCQ': 'mcq', 'TrueOrFalse': 'true_false', 'FillBlank': 'fill_blank',
         'Ordering': 'ordering', 'MatchingPairs': 'matching', 'DragAndDrop': 'drag_drop'}
CHILDREN = [('choices', 'choiceId'), ('items', 'itemId'), ('pairs', 'pairId'), ('options', 'optionId')]


def child_ids(source):
    return [(field, row[key]) for field, key in CHILDREN for row in source.get(field, [])]


def validate_source(raw, question_id, manifest=None):
    source = parse(raw)
    require(uuid(source.get('questionId')) == question_id, 'Question ID mismatch.')
    require(isinstance(source.get('questionType'), str) and source['questionType'] in TYPES, 'Unsupported question type.')
    text(source.get('questionText'), 16000)
    timer = source.get('timerSeconds')
    require(type(timer) in (int, Decimal) and 0 < timer <= Decimal('9999999.999')
            and Decimal(timer) == Decimal(timer).quantize(Decimal('.001')), 'Invalid timer seconds.')
    for key in ('curriculumId', 'gradeId', 'languageId', 'subjectId', 'termId', 'unitId', 'lessonId', 'Skill_Cluster_ID'):
        uuid(source.get(key))
    for key in ('curriculum', 'language', 'subject'):
        text(source.get(key), 255)
    for key in ('grade', 'unit', 'lesson'):
        integer(source.get(key), 1)
    integer(source.get('term'))
    if source.get('imageId') is not None:
        uuid(source['imageId'])
    for field, key in CHILDREN:
        rows = source.get(field, [])
        require(isinstance(rows, list), 'Invalid answer collection.')
        for row in rows:
            require(isinstance(row, dict), 'Invalid answer item.')
            answer_id = row.get(key)
            require(isinstance(answer_id, str) and 1 <= len(answer_id) <= 80
                    and all(33 <= ord(c) <= 126 for c in answer_id), 'Invalid answer ID.')
    ids = child_ids(source)
    require(len(ids) == len(set(ids)), 'Reused answer ID.')
    kind = source['questionType']
    if kind == 'MCQ':
        choices = source.get('choices', [])
        require(len(choices) >= 2 and all(type(c.get('isCorrect')) is bool for c in choices)
                and sum(c['isCorrect'] for c in choices) == 1, 'MCQ needs exactly one correct choice.')
        for choice in choices:
            text(choice.get('choiceText'))
    elif kind == 'TrueOrFalse':
        require(type(source.get('correctAnswer')) is bool, 'Expected a boolean answer.')
    elif kind == 'FillBlank':
        answers = source.get('acceptedAnswers')
        require(isinstance(answers, list) and len(answers) >= 1, 'Missing accepted answers.')
        for answer in answers:
            text(answer, 255)
        require(len({a.strip().upper() for a in answers}) == len(answers), 'Duplicate accepted answer.')
    elif kind == 'Ordering':
        items = source.get('items', [])
        require(len(items) >= 2, 'Ordering needs two items.')
        for item in items:
            text(item.get('itemText'))
            integer(item.get('correctPosition'))
        require(sorted(i['correctPosition'] for i in items) == list(range(len(items))), 'Invalid ordering positions.')
    elif kind == 'MatchingPairs':
        require(source.get('pairs'), 'Missing matching pairs.')
        for pair in source['pairs']:
            text(pair.get('leftText'))
            text(pair.get('rightText'))
    else:
        options, blanks = source.get('options', []), source.get('blankAnswers')
        require(options and isinstance(blanks, list) and len(blanks) >= 1, 'Missing drag answers.')
        for option in options:
            text(option.get('optionText'))
        for blank in blanks:
            require(isinstance(blank, dict), 'Invalid blank answer.')
            integer(blank.get('blankNumber'))
            text(blank.get('correctText'))
        require(sorted(b['blankNumber'] for b in blanks) == list(range(len(blanks))), 'Invalid blank positions.')
        require(not (Counter(b['correctText'] for b in blanks) - Counter(o['optionText'] for o in options)), 'Drag answers exceed options.')
    # Exported empty collections are permitted; populated unrelated answer shapes are not.
    allowed = {'MCQ': {'choices'}, 'Ordering': {'items'}, 'MatchingPairs': {'pairs'},
               'DragAndDrop': {'options', 'blankAnswers'}, 'FillBlank': {'acceptedAnswers'}, 'TrueOrFalse': {'correctAnswer'}}[kind]
    for field in ('choices', 'items', 'pairs', 'options', 'blankAnswers', 'acceptedAnswers', 'correctAnswer'):
        require(field in allowed or source.get(field) in (None, []), 'Unexpected answer shape.')
    if manifest is not None:
        context, units, lessons, skills = taxonomy(manifest['taxonomy'], manifest['contextId'])
        for key, value in context.items():
            if key != 'contextId':
                require(source.get(key) == value, 'Question context ownership mismatch.')
        unit, lesson, skill = units.get(source['unitId']), lessons.get(source['lessonId']), skills.get(source['Skill_Cluster_ID'])
        require(unit and lesson and skill, 'Question taxonomy is incomplete.')
        require(lesson['unitId'] == unit['unitId'] and skill['lessonId'] == lesson['lessonId']
                and source['unit'] == unit['number'] and source['lesson'] == lesson['number'], 'Question hierarchy mismatch.')
        require(source.get('imageId') is None or source['imageId'] in {a['imageId'] for a in manifest['assets']}, 'Undeclared question image.')
    return source


def gradable(source):
    """True when grade_source can mark an answer right: the typed answer
    data for the question's type is present (validate_source enforces this on
    import; checked again here because selection must never serve a question
    every answer to which would be stored as correct)."""
    kind = source.get('questionType')
    if kind == 'MCQ':
        return sum(1 for c in source.get('choices') or [] if c.get('isCorrect') is True) == 1
    if kind == 'TrueOrFalse':
        return type(source.get('correctAnswer')) is bool
    if kind == 'FillBlank':
        return bool(source.get('acceptedAnswers'))
    if kind == 'Ordering':
        return len(source.get('items') or []) >= 2
    if kind == 'MatchingPairs':
        return bool(source.get('pairs'))
    if kind == 'DragAndDrop':
        return bool(source.get('options')) and bool(source.get('blankAnswers'))
    return False


def grade_source(source, response):
    """Exact typed grading; no string flattening or synthetic answer identities.

    Ordering uses item ID arrays; matching maps left pair ID to right pair ID;
    drag uses an option ID per zero-based blank, without reusing an option.
    """
    kind = source['questionType']
    if kind == 'MCQ':
        return isinstance(response, str) and any(c['choiceId'] == response and c['isCorrect'] for c in source['choices'])
    if kind == 'TrueOrFalse':
        return type(response) is bool and response == source['correctAnswer']
    if kind == 'FillBlank':
        return isinstance(response, str) and response.strip().upper() in {a.strip().upper() for a in source['acceptedAnswers']}
    if kind == 'Ordering':
        return isinstance(response, list) and response == [i['itemId'] for i in sorted(source['items'], key=lambda i: i['correctPosition'])]
    if kind == 'MatchingPairs':
        return isinstance(response, dict) and response == {p['pairId']: p['pairId'] for p in source['pairs']}
    if kind == 'DragAndDrop':
        if not isinstance(response, list) or not all(isinstance(r, str) for r in response) or len(set(response)) != len(response):
            return False
        options = {o['optionId']: o['optionText'] for o in source['options']}
        blanks = sorted(source['blankAnswers'], key=lambda b: b['blankNumber'])
        return len(response) == len(blanks) and all(r in options and options[r] == b['correctText'] for r, b in zip(response, blanks))
    return False


def project(raw):
    from services.Entities import Question
    source = parse(raw)
    options = []
    if source['questionType'] == 'MCQ':
        options = [dict(option_id=c['choiceId'], content=c['choiceText'], is_correct=c['isCorrect'], display_order=i) for i, c in enumerate(source['choices'])]
    q = Question(q_id=source['questionId'], question_type=TYPES[source['questionType']],
                 question_text=source['questionText'], explanation=None, language=source['language'],
                 grade=source['grade'], subject=source['subject'], unit_id=source['unitId'], lesson_id=source['lessonId'],
                 skill_cluster_id=source['Skill_Cluster_ID'], options=options)
    q.atlas_source = source
    q.atlas_source_json = raw
    q.timer_seconds = Decimal(source['timerSeconds'])
    q.curriculum = source['curriculum']
    q.image_id = source.get('imageId')
    q.analytics_ready = False
    q.time_pressure_flag = None
    # No fabricated difficulty, explanation, BKT probability or derived attributes.
    for name in ('difficulty_level', 'language_level', 'reasoning_level', 'p_t', 'p_s', 'p_g',
                 'cognitive_load', 'cognitive_load_index', 'time_pressure_index', 'variables_count',
                 'logical_steps', 'language_challenging', 'trick_question', 'visual_dependency',
                 'real_world_context', 'multi_concept_flag'):
        setattr(q.attrs, name, None)
    q.attrs.theoretical_solving_time = float(q.timer_seconds)
    return q


def native_matches(native, raw):
    """Conservative adoption: every authoritative field must be recoverable.

    Legacy flattened answers cannot establish equality for structured source.
    An adapter may supply atlas_source_json when it retains all authoritative data.
    """
    if getattr(native, 'atlas_source_json', None) is not None:
        return parse(native.atlas_source_json) == parse(raw)
    expected = project(raw)
    fields = ('id', 'question_type', 'question_text', 'language', 'grade', 'subject', 'unit_id', 'lesson_id', 'skill_cluster_id', 'curriculum', 'image_id', 'timer_seconds')
    if not all(hasattr(native, f) and getattr(native, f) == getattr(expected, f) for f in fields):
        return False
    # Legacy native schema has no metadata UUIDs or exact typed answers.
    return getattr(native, 'atlas_source', None) == expected.atlas_source
