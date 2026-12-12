"""API routes the lifecycle test does not reach: student state, treatments,
hints, skills, curriculum, query, error paths, hint placement in match
creation and grouped match completion."""
import pytest
from fastapi.testclient import TestClient

from server.main import _job_store, _match_store, app, runtime
from services.Entities import PostHint, PreHint
from tests.api.test_endpoints import SEED_QUESTIONS

PRE_HINTS = [
    ('pre_working_memory', 'Write things down if you need', 'working_memory', 'working_memory'),
    ('pre_flexibility', "We're gonna do something different now", 'flexibility', 'flexibility'),
    ('pre_language', 'Read the question carefully. Every word matters', 'language', 'language'),
    ('pre_impulsiveness', "Don't be impulsive. Think about every option", 'impulsiveness', 'impulsiveness'),
    ('post_stress', "Keep going, You're still in this", 'stress', 'post_stress'),
]


def _questions_with_options():
    out = []
    for i, q in enumerate(SEED_QUESTIONS):
        q = dict(q)
        q['options'] = [
            {'option_id': f"{q['q_id']}-A", 'content': 'right', 'is_correct': True,
             'display_order': 0},
            {'option_id': f"{q['q_id']}-B", 'content': 'wrong', 'is_correct': False,
             'display_order': 1, 'distractor_impulsive': i % 2 == 0},
        ]
        out.append(q)
    return out


@pytest.fixture
def client():
    _match_store._matches.clear()
    _job_store._jobs.clear()
    with TestClient(app) as c:
        c.post('/questions/batch', json={'Questions': _questions_with_options()})
        yield c


@pytest.fixture
def ds(client):
    return runtime['data_service']


def _seed_hints(ds):
    for hint_id, text, diagnosis, hint_type in PRE_HINTS:
        ds.add_pre_hint(PreHint(hint_id, text, diagnosis, hint_type))


def _diagnose(client, student_id):
    client.post('/students', json={'studentId': student_id})
    job = client.post('/diagnostics/run', json={
        'studentId': student_id,
        'Answers': [{'questionId': f'q{i}', 'optionId': f'q{i}-{"A" if i % 2 else "B"}',
                     'responseTimeSeconds': 5.0 + i} for i in range(8)],
    }).json()
    assert client.get(f"/diagnostics/{job['jobId']}").json()['status'] == 'completed'


#--- student state -------------------------------------------------------

def test_student_state_routes(client):
    _diagnose(client, 'S-STATE')

    assert client.get('/students/S-STATE/responses/count').json() == {'count': 8}
    priors = client.get('/students/S-STATE/priors').json()['priors']
    assert priors and all(0.0 <= v <= 1.0 for v in priors.values())
    assert isinstance(client.get('/students/S-STATE/priors/history').json()['history'], list)
    assert isinstance(client.get('/students/S-STATE/diagnoses').json()['diagnoses'], list)
    history = client.get('/students/S-STATE/diagnoses/history').json()['history']
    assert len(history) == 1 and 'deltas' in history[0]
    assert isinstance(client.get('/students/S-STATE/content-gaps').json()['contentGaps'], dict)

    profile = client.get('/students/S-STATE').json()
    assert profile['studentId'] == 'S-STATE' and profile['responsesCount'] == 8


def test_diagnoses_history_with_uncomputable_metrics(client, ds):
    """Staging returned 500 here: a run whose metrics are NaN (a student with
    no errors yet) stores null deltas, which the response model rejected."""
    client.post('/students', json={'studentId': 'S-NAN'})
    ds.add_diagnosis('S-NAN', [], deltas={'stress_ratio': float('nan'), 'attention': None,
                                          'language': -0.1}, timestamp='t1')
    response = client.get('/students/S-NAN/diagnoses/history')
    assert response.status_code == 200
    assert response.json()['history'] == [{'timestamp': 't1', 'diagnoses': [], 'deltas': {
        'stress_ratio': None, 'attention': None, 'language': -0.1}}]


def test_unknown_student_is_404(client):
    assert client.get('/students/NOPE').status_code == 404
    assert client.post('/diagnostics/run', json={'studentId': 'NOPE', 'Answers': []}).status_code == 404
    row = {'diagnosisId': 'x', 'questionAttribute': 'cognitive_load', 'queryOperator': '<=', 'value': 2}
    assert client.post('/students/NOPE/treatments', json=row).status_code == 404
    assert client.put('/students/NOPE/treatments', json={'treatments': [row]}).status_code == 404
    assert client.post('/matches', json={'playerIds': ['NOPE', 'NOPE2'], 'groupSize': 2}).status_code == 404


#--- treatments ----------------------------------------------------------

def test_treatment_rows_get_post_put(client):
    client.post('/students', json={'studentId': 'S-TR'})
    assert client.get('/students/S-TR/treatments').json() == {'treatments': []}

    row = {'diagnosisId': 'working_memory', 'questionAttribute': 'cognitive_load',
           'queryOperator': '<=', 'value': 3}
    after_post = client.post('/students/S-TR/treatments', json=row).json()['treatments']
    assert after_post == [row]
    assert client.get('/students/S-TR/treatments').json()['treatments'] == [row]

    replacement = [
        {'diagnosisId': 'processing_speed', 'questionAttribute': 'time_pressure_index',
         'queryOperator': '<=', 'value': 2},
        {'diagnosisId': 'flexibility', 'questionAttribute': 'interleave',
         'queryOperator': '==', 'value': 0},
    ]
    after_put = client.put('/students/S-TR/treatments',
                           json={'treatments': replacement}).json()['treatments']
    assert sorted(after_put, key=lambda r: r['diagnosisId']) == sorted(
        replacement, key=lambda r: r['diagnosisId'])


#--- hints ---------------------------------------------------------------

def test_pre_hint_routes(client, ds):
    _seed_hints(ds)
    all_hints = client.get('/hints/pre').json()['hints']
    assert {h['hintId'] for h in all_hints} == {h[0] for h in PRE_HINTS}

    language = client.get('/hints/pre', params={'diagnosis': 'language'}).json()['hints']
    assert [h['hintId'] for h in language] == ['pre_language']

    one = client.get('/hints/pre/pre_flexibility').json()
    assert one['hintText'] == "We're gonna do something different now"
    assert client.get('/hints/pre/missing').status_code == 404


def test_post_hint_routes(client, ds):
    ds.add_post_hint(PostHint('ph-1', 'Check the units', 'q0', 1))
    ds.add_post_hint(PostHint('ph-0', 'Re-read the stem', 'q0', 0))
    ds.add_post_hint(PostHint('ph-2', 'Other question', 'q1', 0))

    assert len(client.get('/hints/post').json()['hints']) == 3
    q0 = client.get('/hints/post', params={'question_id': 'q0'}).json()['hints']
    assert [h['hintId'] for h in q0] == ['ph-0', 'ph-1']
    assert client.get('/hints/post/ph-2').json()['question_id'] == 'q1'
    assert client.get('/hints/post/missing').status_code == 404


#--- curriculum, skills, query -------------------------------------------

def test_curriculum_and_skill_routes(client):
    assert client.post('/curriculum/units', json={
        'unit_id': 'U-T', 'curriculum': 'EG', 'grade': '8', 'unit_name': 'Cells'}
    ).json() == {'id': 'U-T'}
    assert client.post('/curriculum/lessons', json={
        'lesson_id': 'L-T', 'unit_id': 'U-T', 'lesson_name': 'Organelles'}
    ).json() == {'id': 'L-T'}
    assert client.post('/curriculum/objectives', json={
        'learning_objective_id': 'LO-T', 'lesson_id': 'L-T'}).json() == {'id': 'LO-T'}
    assert client.post('/curriculum/skills', json={
        'skill_cluster_id': 'KC-T', 'lesson_id': 'L-T', 'unit_id': 'U-T',
        'similar_skills': ['KC-BIO-01']}).status_code == 201

    skill = client.get('/skills/KC-T').json()
    assert skill['skillClusterId'] == 'KC-T'
    assert skill['similarSkills'] == ['KC-BIO-01']
    assert client.get('/skills/KC-NOPE').status_code == 404


def test_questions_query_route(client):
    body = client.post('/questions/query', json={'conditions': [
        {'Topic': 'general', 'Attribute': 'difficulty_level', 'Operator': '>=',
         'Threshold': 0.0}]}).json()
    assert {q['id'] for q in body['Questions']} == {q['q_id'] for q in SEED_QUESTIONS}


#--- matches -------------------------------------------------------------

def test_complete_errors(client):
    client.post('/students', json={'studentId': 'S-EMPTY'})
    match_id = client.post('/matches', json={'studentId': 'S-EMPTY'}).json()['matchId']
    assert client.post(f'/matches/{match_id}/complete').status_code == 400
    assert client.post('/matches/missing/complete').status_code == 404


def test_match_creation_places_pre_hints_and_stress_feedback(client, ds):
    _seed_hints(ds)
    client.post('/students', json={'studentId': 'S-HINTS'})
    ds.add_diagnosis('S-HINTS', ['impulsiveness', 'stress'])

    match = client.post('/matches', json={'studentId': 'S-HINTS'}).json()

    assert [h['hintId'] for h in match['pre_hints']] == ['pre_impulsiveness']
    assert all('preHintIds' in q for q in match['questions'])
    for q in match['questions']:
        impulsive = any(o['distractor_impulsive'] for o in q['question']['options'])
        assert q['preHintIds'] == (['pre_impulsiveness'] if impulsive else [])
    assert any(q['preHintIds'] for q in match['questions'])
    stress = [h for h in match['post_hints'] if h['hintId'] == 'post_stress']
    assert stress and stress[0]['text'] == "Keep going, You're still in this"
    assert stress[0]['trigger'] == 'incorrect'


def test_group_match_completion_reports_each_player(client):
    for student_id in ('S-GA', 'S-GB'):
        client.post('/students', json={'studentId': student_id})
    group = client.post('/matches', json={'playerIds': ['S-GA', 'S-GB'],
                                          'groupSize': 2}).json()['groups'][0]
    match_id = group['matchId']
    for i, q in enumerate(group['questions']):
        qid = q['question']['id']
        for player in group['playerIds']:
            option = f"{qid}-{'A' if (i + (player == 'S-GB')) % 2 else 'B'}"
            assert client.post(f'/matches/{match_id}/answers', json={
                'studentId': player, 'questionId': qid, 'optionId': option,
                'responseTimeSeconds': 7.0}).json()['accepted']

    result = client.post(f'/matches/{match_id}/complete').json()

    # each player is completed separately; neither has 100 answers yet, so no\n    # behavioral diagnosis runs (BKT still updates both)\n    assert result['behavioralScores'] == []\n    assert result['updatedPriors']
    for player in ('S-GA', 'S-GB'):
        count = client.get(f'/students/{player}/responses/count').json()['count']
        assert count == len(group['questions'])
