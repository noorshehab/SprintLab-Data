"""API lifecycle tests against the full in-process graph.

Covers the seven spec routes end to end: batch insert (with corpus
reprocessing), questions query, diagnostics job, match creation,
answer submission and completion.
"""
import pytest
from fastapi.testclient import TestClient

from server.main import _job_store, _match_store, app


@pytest.fixture
def client():
    _match_store._matches.clear()
    _job_store._jobs.clear()
    with TestClient(app) as c:
        yield c


SEED_QUESTIONS = [
    {'q_id': f'q{i}', 'skill_cluster_id': 'KC-BIO-01' if i % 2 == 0 else 'KC-PHYS-01',
     'unit_id': 'U1', 'difficulty_level': 0.2 + 0.1 * i, 'p_g': 0.1,
     'question_text': ('What is the powerhouse of the cell and how does it '
                       'produce energy for the organism during respiration?'
                       if i % 2 == 0 else
                       'A ball rolls down an inclined plane; calculate its '
                       'final velocity after three seconds of acceleration.'),
     'correct_answer_content': 'x = y + z * 2',
     'explanation': ('The mitochondrion is the powerhouse of the cell.'
                     if i % 2 == 0 else
                     'Use v = u + at with the given acceleration and time.'),
     'options': [{'option_id': f'q{i}-A', 'content': 'A', 'is_correct': True},
                 {'option_id': f'q{i}-B', 'content': 'B', 'is_correct': False}],
     }
    for i in range(8)
]


def test_health(client):
    body = client.get('/health').json()
    assert body['status'] == 'ok'
    assert body['runtimeReady'] is True


def test_batch_insert_reprocesses_corpus(client):
    resp = client.post('/questions/batch', json={'Questions': SEED_QUESTIONS})
    assert resp.status_code == 201
    assert resp.json()['NumInserted'] == len(SEED_QUESTIONS)

    #reprocessing derived quartiles + BKT params onto every question
    all_qs = client.request('GET', '/questions', json={'allQs': 'True'}).json()['Questions']
    assert len(all_qs) == len(SEED_QUESTIONS)
    for q in all_qs:
        assert q['explanation']
        assert q['language_level'] in ('Q1', 'Q2', 'Q3', 'Q4')
        assert q['reasoning_level'] in ('Q1', 'Q2', 'Q3', 'Q4')
        assert q['p_t'] >= 0

    #duplicate insert does not double count
    dup = client.post('/questions/batch',
                      json={'Questions': SEED_QUESTIONS[:1]}).json()
    assert dup['NumInserted'] == 0


def test_get_questions_by_ids(client):
    client.post('/questions/batch', json={'Questions': SEED_QUESTIONS})
    body = client.request('GET', '/questions', json={'allQs': 'False',
                                          'ids': ['q0', 'q2']}).json()
    assert {q['id'] for q in body['Questions']} == {'q0', 'q2'}

    #no filter -> error
    assert client.request('GET', '/questions', json={'allQs': 'False'}).status_code == 400


def test_explanation_is_mandatory(client):
    question = dict(SEED_QUESTIONS[0])
    question.pop('explanation')
    resp = client.post('/questions/batch', json={'Questions': [question]})
    assert resp.status_code == 422


def test_option_misconception_tag_roundtrip(client):
    question = dict(SEED_QUESTIONS[0])
    question['q_id'] = 'q-misconception'
    question['options'] = [
        {'option_id': 'q-misconception-A', 'content': 'A', 'is_correct': True},
        {'option_id': 'q-misconception-B', 'content': 'B', 'is_correct': False,
         'misconception_tag': 'confuses-power-with-energy'},
    ]
    resp = client.post('/questions/batch', json={'Questions': [question]})
    assert resp.status_code == 201

    body = client.request(
        'GET', '/questions', json={'allQs': 'False', 'ids': ['q-misconception']}
    ).json()
    options = body['Questions'][0]['options']
    assert options[0]['misconception_tag'] is None
    assert options[1]['misconception_tag'] == 'confuses-power-with-energy'


def test_response_exposes_all_prewritten_atags(client):
    question = dict(SEED_QUESTIONS[0])
    question['q_id'] = 'q-atags'
    question['options'] = [
        {'option_id': 'q-atags-A', 'content': 'correct', 'is_correct': True,
         'display_order': 0},
        {'option_id': 'q-atags-B', 'content': 'wrong', 'is_correct': False,
         'display_order': 1, 'content_gap_type': 'Gap_Misconception',
         'distractor_impulsive': True},
    ]
    assert client.post('/questions/batch',
                       json={'Questions': [question]}).status_code == 201
    client.post('/students', json={'studentId': 'S-ATAG'})
    client.post('/diagnostics/run', json={
        'studentId': 'S-ATAG',
        'Answers': [{'questionId': 'q-atags', 'optionId': 'q-atags-B',
                     'responseTimeSeconds': 1.0}],
    })

    records = client.get('/students/S-ATAG/responses').json()['responses']
    assert len(records) == 1
    assert records[0]['error'] is True
    assert set(records[0]['answerTags']) == {
        'Distractor_Impulsive', 'Gap_Misconception'}
    assert records[0]['answerTag'] in records[0]['answerTags']


def test_full_match_lifecycle(client):
    client.post('/questions/batch', json={'Questions': SEED_QUESTIONS})
    client.post('/students', json={'studentId': 'S-API'})
    client.post('/students', json={'studentId': 'S-GHOST'})  # unused

    #diagnostics job completes (background tasks run inline under TestClient)
    job = client.post('/diagnostics/run', json={
        'studentId': 'S-API',
        'Answers': [{'questionId': 'q0', 'response': 1,
                     'responseTimeSeconds': 12.5},
                    {'questionId': 'q1', 'response': 0,
                     'responseTimeSeconds': 40.0,
                     'stressTrigger': 1}]}).json()
    assert job['status'] == 'processing'

    status = client.get(f"/diagnostics/{job['jobId']}").json()
    assert status['status'] == 'completed'
    assert status['result']['treatmentPlanWritten'] is True
    assert status['result']['priorsWritten'] >= 0

    unknown = client.get('/diagnostics/missing')
    assert unknown.status_code == 404

    #create a match - bandit serves from the seeded pool
    created = client.post('/matches', json={'studentId': 'S-API'})
    assert created.status_code == 201
    match = created.json()
    match_id = match['matchId']
    assert match_id
    served_ids = {q['question']['id'] for q in match['questions']}
    assert served_ids and served_ids <= {f'q{i}' for i in range(8)}

    #append answers including stress + impulsive-atag variants so those
    #behavioral metrics have signal
    for i, qid in enumerate(sorted(served_ids)):
        answer = {
            'questionId': qid,
            'response': 1 if i % 3 else 0,
            'responseTimeSeconds': 10.0 + i,
            'timeout': False,
            'hintsUsed': 0,
            'date': '2024-01-01T00:00:00',
        }
        if i % 2:
            answer['stressTrigger'] = 1
        if i % 3 == 0:
            answer['answerTag'] = 'Distractor_Impulsive'
        assert client.post(f'/matches/{match_id}/answers',
                           json=answer).json()['accepted'] is True

    assert client.post('/matches/nope/answers',
                       json={'questionId': 'q0', 'response': 1, 'timeout': False, 'hintsUsed': 0, 'date': '2024-01-01T00:00:00'}).status_code == 404
    assert client.post('/matches', json={'studentId': 'NOPE'}).status_code == 404

    #complete -> progress tracking over accumulated answers
    done = client.post(f'/matches/{match_id}/complete')
    assert done.status_code == 200
    result = done.json()

    assert set(result.keys()) == {'deltaMastery', 'updatedPriors',
                                  'behavioralScores', 'updatedTreatmentPlan'}
    assert isinstance(result['deltaMastery'], dict)
    assert isinstance(result['updatedPriors'], dict)
    assert isinstance(result['updatedTreatmentPlan'], list)
    for constraint in result['updatedTreatmentPlan']:
        assert {'Topic', 'Attribute', 'Operator', 'Threshold'} <= set(constraint)

    #BKT runs after every match; the behavioral diagnosis waits for 100
    #answers (tests/sim/test_api_simulation.py plays past that point)
    assert result['behavioralScores'] == []

    #student profile reflects the loop
    profile = client.get('/students/S-API').json()
    assert profile['priors']
    assert profile['responsesCount'] >= len(served_ids) + 2


def test_group_match_creation_splits_waiting_players(client):
    client.post('/questions/batch', json={'Questions': SEED_QUESTIONS})
    for student_id in ('S-G1', 'S-G2', 'S-G3'):
        client.post('/students', json={'studentId': student_id})

    created = client.post('/matches', json={
        'playerIds': ['S-G1', 'S-G2', 'S-G3'],
        'groupSize': 2,
    })

    assert created.status_code == 201
    groups = created.json()['groups']
    assert len(groups) == 2
    assert sorted(
        player_id for group in groups for player_id in group['playerIds']
    ) == ['S-G1', 'S-G2', 'S-G3']
    assert all(group['matchId'] for group in groups)
    assert all(group['questions'] for group in groups)

    invalid = client.post('/matches', json={
        'studentId': 'S-G1',
        'playerIds': ['S-G1', 'S-G2'],
        'groupSize': 2,
    })
    assert invalid.status_code == 422
