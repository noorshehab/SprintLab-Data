"""Atlas catalog questions in ANALYTICS_MODE=bkt_language, end to end.

A release with all six Atlas question types is published through the private
catalog API; text analytics are derived after finalize. A student then plays
real matches through the public API: every type is served, answered with the
typed response shapes, graded, and mastery updates. Answering the
language-challenging questions wrong makes the language diagnosis fire, and
nothing else does (bkt_language).
"""
import hashlib
import json
import random
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

KEY = 'catalog-ready-test-key-' + 'x' * 32
HEADERS = {'X-Catalog-Key': KEY}

#language-challenging (negation / exception / indirect) and plain wording
HARD = ['Which of these is not a metal?', 'All of these are gases except which one?',
        'Which planet is never visible without a telescope?', 'Which value is approximately the answer?',
        'Which statement is not true about plants?', 'Which material does not conduct heat?',
        'Which animal cannot fly?', 'Pick every option except the liquid.',
        'Which number is less than ten?']
PLAIN = ['What is the boiling point of water?', 'Name the largest planet.',
         'What do plants need for photosynthesis?', 'What is the chemical symbol of iron?',
         'Which organ pumps blood?', 'What is the freezing point of water?',
         'Which gas do humans breathe in?', 'What is the unit of force?',
         'Which star is closest to Earth?']


def uid():
    return str(uuid4())


def raw(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _answers(kind):
    a, b = uid(), uid()
    if kind == 'MCQ':
        return dict(choices=[dict(choiceId=a, choiceText='first', isCorrect=True),
                             dict(choiceId=b, choiceText='second', isCorrect=False)])
    if kind == 'TrueOrFalse':
        return dict(correctAnswer=True)
    if kind == 'FillBlank':
        return dict(acceptedAnswers=['answer'])
    if kind == 'Ordering':
        return dict(items=[dict(itemId=a, itemText='one', correctPosition=0),
                           dict(itemId=b, itemText='two', correctPosition=1)])
    if kind == 'MatchingPairs':
        return dict(pairs=[dict(pairId=a, leftText='L1', rightText='R1'),
                           dict(pairId=b, leftText='L2', rightText='R2')])
    return dict(options=[dict(optionId=a, optionText='red'), dict(optionId=b, optionText='blue')],
                blankAnswers=[dict(blankNumber=0, correctText='red'), dict(blankNumber=1, correctText='blue')])


KINDS = ['MCQ', 'TrueOrFalse', 'FillBlank', 'Ordering', 'MatchingPairs', 'DragAndDrop']


def build_release():
    context = dict(contextId=uid(), curriculumId=uid(), gradeId=uid(), languageId=uid(), subjectId=uid(),
                   termId=uid(), curriculum='Egypt', grade=7, language='en', subject='Science', term=0)
    unit = dict(unitId=uid(), number=1, title='Unit')
    lesson = dict(lessonId=uid(), unitId=unit['unitId'], number=1, title='Lesson')
    skills = [dict(skillClusterId=uid(), lessonId=lesson['lessonId'], name=f'Skill {i}', position=i)
              for i in range(3)]
    questions = []
    for i, text in enumerate(HARD + PLAIN):
        kind = KINDS[i % len(KINDS)]
        source = {k: v for k, v in context.items() if k != 'contextId'}
        source.update(questionId=uid(), questionType=kind, questionText=text, timerSeconds=30,
                      unit=1, lesson=1, unitId=unit['unitId'], lessonId=lesson['lessonId'],
                      Skill_Cluster_ID=skills[i % 3]['skillClusterId'], **_answers(kind))
        questions.append(dict(questionId=source['questionId'], sourceJson=raw(source)))
    manifest = dict(schemaVersion=1, publicationId=uid(), environment='staging', contextId=context['contextId'],
                    expectedGeneration=0,
                    questions=[dict(questionId=q['questionId'], sourceSha256=sha(q['sourceJson']),
                                    replacesQuestionId=None) for q in questions],
                    taxonomy=dict(context=context, units=[unit], lessons=[lesson], skills=skills), assets=[])
    sources = {q['questionId']: json.loads(q['sourceJson']) for q in questions}
    return manifest, dict(questions=questions, assets=[]), sources


def response_for(source, right):
    """The typed response the client sends; `right` picks a correct one."""
    kind = source['questionType']
    if kind == 'MCQ':
        choice = next(c for c in source['choices'] if c['isCorrect'] is right)
        return {'optionId': choice['choiceId']}
    if kind == 'TrueOrFalse':
        return {'response': source['correctAnswer'] if right else not source['correctAnswer']}
    if kind == 'FillBlank':
        return {'response': source['acceptedAnswers'][0] if right else 'something else'}
    if kind == 'Ordering':
        order = [i['itemId'] for i in sorted(source['items'], key=lambda i: i['correctPosition'])]
        return {'response': order if right else order[::-1]}
    if kind == 'MatchingPairs':
        ids = [p['pairId'] for p in source['pairs']]
        return {'response': {i: (i if right else ids[1 - k]) for k, i in enumerate(ids)}}
    by_text = {o['optionText']: o['optionId'] for o in source['options']}
    order = [by_text[b['correctText']] for b in sorted(source['blankAnswers'], key=lambda b: b['blankNumber'])]
    return {'response': order if right else order[::-1]}


@pytest.fixture
def catalog_app(tmp_path, monkeypatch):
    from server.main import app
    from services.Interfaces import SigletonMeta
    from services.catalog.store import CatalogStore
    from services.storage.memory import InMemoryRepository
    url = 'sqlite:///' + str(tmp_path / 'catalog.sqlite')
    CatalogStore(url, 'staging', InMemoryRepository()).init_db()
    for name, value in dict(CATALOG_ENABLED='true', CATALOG_ENVIRONMENT='staging',
                            CATALOG_DATABASE_URL=url, CATALOG_API_KEY=KEY,
                            ANALYTICS_MODE='bkt_language').items():
        monkeypatch.setenv(name, value)
    SigletonMeta._instances.clear()
    manifest, chunk, sources = build_release()
    with TestClient(app) as client:
        assert client.post('/internal/catalog/releases', headers=HEADERS,
                           json=dict(manifestJson=raw(manifest), manifestSha256=sha(raw(manifest)))).status_code == 200
        url_base = '/internal/catalog/releases/' + manifest['publicationId']
        assert client.put(url_base + '/chunks/0', headers=HEADERS,
                          json=dict(chunkJson=raw(chunk), chunkSha256=sha(raw(chunk)))).status_code == 200
        assert client.post(url_base + '/finalize', headers=HEADERS).json()['status'] == 'ready'
        yield client, sources
    SigletonMeta._instances.clear()


def test_finalize_enriches_catalog_questions_with_text_analytics(catalog_app):
    from server.main import runtime
    client, sources = catalog_app
    store = runtime['data_service'].repository
    questions = {q.id: q for q in store.list_questions() if q.id in sources}
    assert len(questions) == len(sources)
    flags = {qid: q.language_challenging for qid, q in questions.items()}
    assert all(flag is not None for flag in flags.values())             # enriched after finalize
    hard = {qid for qid, s in sources.items() if s['questionText'] in HARD}
    assert sum(flags[q] for q in hard) >= 7                              # negation/exception wording
    assert not any(flags[q] for q in set(sources) - hard)
    assert all(q.language_level in ('Q1', 'Q2', 'Q3', 'Q4') for q in questions.values())
    # author-dependent values stay unknown; the Atlas source is unchanged
    q = next(iter(questions.values()))
    assert q.difficulty_level is None and q.p_g is None and q.analytics_ready is False
    assert q.atlas_source == sources[q.id]
    # backfill is idempotent
    assert store.enrich()['updated'] == 0


def test_catalog_questions_survive_treatment_filters(catalog_app):
    from server.main import runtime
    client, sources = catalog_app
    ds = runtime['data_service']
    client.post('/students', json={'studentId': 'S-treated'})
    student = ds.get_student('S-treated')
    student.upsert_treatment('general', 'difficulty_level', '>=', 0)
    student.upsert_treatment('working_memory', 'cognitive_load', '<=', 2)
    skill = next(iter(sources.values()))['Skill_Cluster_ID']
    student.upsert_treatment(skill, 'bloom_taxonomy_level', 'in', ['Remember'])
    candidates = runtime['analytics'].selection_service.get_candidate_questions('S-treated')
    # unknown values neither match nor exclude: every catalog question stays
    assert set(sources) <= set(candidates)


def test_bkt_language_end_to_end_with_all_six_types(catalog_app):
    from server.main import runtime
    client, sources = catalog_app
    ds = runtime['data_service']
    assert client.get('/health').json()['analyticsMode'] == 'bkt_language'
    challenging = {qid for qid in sources if ds.get_question(qid)[0].language_challenging}
    assert client.post('/students', json={'studentId': 'S-lang'}).status_code in (200, 201)

    rng = random.Random(3)
    served_types, graded = set(), []
    answered = 0
    while answered < 120:
        match = client.post('/matches', json={'studentId': 'S-lang'}).json()
        assert match['questions'], 'catalog questions are served'
        for item in match['questions']:
            qid = item['question']['id']
            source = sources[qid]
            served_types.add(source['questionType'])
            # struggles with challenging wording only
            right = rng.random() < (0.1 if qid in challenging else 0.9)
            body = {'studentId': 'S-lang', 'questionId': qid, 'responseTimeSeconds': 12.0,
                    **response_for(source, right)}
            assert client.post(f"/matches/{match['matchId']}/answers", json=body).status_code == 200
            graded.append((qid, right))
            answered += 1
        result = client.post(f"/matches/{match['matchId']}/complete").json()

    assert served_types == set(KINDS)
    # each answer was graded from the typed source: stored error == not right
    stored = ds.get_responses('S-lang')
    assert [bool(r[4]) for r in stored] == [not right for _, right in graded]
    # BKT: mastery on the catalog skills moved away from the start
    priors = client.get('/students/S-lang').json()['priors']
    skills = {s['Skill_Cluster_ID'] for s in sources.values()}
    assert skills <= set(priors)
    assert result['updatedPriors']
    # behavioral: only language, and it fires on the enriched catalog questions
    assert client.get('/students/S-lang').json()['diagnoses'] == ['language']
