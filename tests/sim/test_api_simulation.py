"""Simulated students through the HTTP API, question selection included.

Loads the preliminary question set (curriculum routes + one batch), then
plays two profiles whose signal survives treatment-driven selection through
real matches: POST /matches, answers, complete. This is what
scripts/runthrough.py --profiles does against a live server.
"""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from scripts.simulate.calibrate import LocalClient
from scripts.simulate.play import load_profiles, load_question_set, play_student, seed_question_set
from server.main import _job_store, _match_store, app

PROFILES = {p['profile_id']: p for p in load_profiles()}


@pytest.fixture
def client():
    _match_store._matches.clear()
    _job_store._jobs.clear()
    np.random.seed(0)
    with TestClient(app) as c:
        yield LocalClient(c)


def test_question_set_loads_through_the_api(client):
    qset = load_question_set()
    assert seed_question_set(client, qset) == 27
    stored = client.c.request('GET', '/questions', json={'allQs': 'True'}).json()['Questions']
    assert len(stored) == 27
    by_id = {q['id']: q for q in stored}
    # source tags survive; derived fields are filled by reprocessing
    assert by_id['EX_BIO_008_YEAST']['bloom_taxonomy_level'] == 'Analyze'
    assert by_id['EG7_Q08']['logical_steps'] == 4
    assert all(q['language_level'] in ('Q1', 'Q2', 'Q3', 'Q4') for q in stored)
    skill = client.get('/skills/u1.l2.o1.sc_config')
    assert skill


@pytest.mark.parametrize('pid', ['single_stress', 'single_impulsiveness'])
def test_profile_plays_real_matches(client, pid):
    qset = load_question_set()
    seed_question_set(client, qset)
    sid = f'api-{pid}'
    logs = play_student(client, sid, PROFILES[pid], qset['sim_tags'], matches=12, seed=0)

    answered = sum(len(m) for m in logs)
    assert answered >= 100
    assert client.get(f'/students/{sid}/responses/count')['count'] == answered
    latest = client.get(f'/students/{sid}/diagnoses/history', params={'window': 1})['history'][-1]
    for diagnosis in PROFILES[pid]['expected']['diagnoses']:
        assert diagnosis in latest['diagnoses'], latest
    match = client.post('/matches', {'studentId': sid})
    assert all('preHintIds' in q for q in match['questions'])
