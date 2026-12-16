"""Play simulated students through real matches over an HTTP client.

`client` is anything with post(path, body) and get(path, params=None)
returning parsed JSON; scripts/runthrough.py passes its urllib client, the
tests pass a wrapper around FastAPI's TestClient.
"""
from __future__ import annotations

import json
from pathlib import Path

from .atlas import atlas_response
from .student import SimStudent

ROOT = Path(__file__).resolve().parents[2]
QUESTION_SET = ROOT / 'tests' / 'fixtures' / 'questions' / 'test_set.json'
PROFILE_DIR = ROOT / 'tests' / 'fixtures' / 'profiles'
MATCH_SIZE = 10


def load_question_set(path=QUESTION_SET) -> dict:
    return json.loads(Path(path).read_text(encoding='utf8'))


def load_profiles(path=PROFILE_DIR) -> list[dict]:
    path = Path(path)
    files = [path] if path.is_file() else sorted(path.glob('*.json'))
    return [json.loads(f.read_text(encoding='utf8')) for f in files]


def seed_question_set(client, question_set: dict) -> int:
    """Curriculum records, then the questions (one batch: one reprocess)."""
    cur = question_set['curriculum']
    for route, key in (('units', 'units'), ('lessons', 'lessons'),
                       ('objectives', 'objectives'), ('skills', 'skills')):
        for record in cur[key]:
            client.post(f'/curriculum/{route}', record)
    result = client.post('/questions/batch', {'Questions': question_set['Questions']})
    return result.get('NumInserted', 0)


def play_match(client, student_id: str, sim: SimStudent) -> list[dict]:
    match = client.post('/matches', {'studentId': student_id})
    if not match.get('questions'):
        return []  # the server found no question for this student's plan
    log = []
    sim.start_match()
    for item in match.get('questions') or []:
        q = item['question']
        a = sim.answer(q)
        body = {'studentId': student_id, 'questionId': q['id'],
                'responseTimeSeconds': a['seconds'],
                'stressTrigger': a['stress_trigger'], 'timeout': False,
                'hintsUsed': 0}
        if q.get('atlasDefinition'):
            # Atlas catalog question: typed answer graded from its source
            body.update(atlas_response(q['atlasDefinition'], not a['wrong']))
        elif a['option_id'] is None:
            body['response'] = 0 if a['wrong'] else 1
        else:
            body['optionId'] = a['option_id']
        client.post(f"/matches/{match['matchId']}/answers", body)
        log.append({'questionId': q['id'], 'unit': q.get('unit_id'),
                    'optionId': a['option_id'], 'wrong': a['wrong'],
                    'seconds': a['seconds'], 'stressTrigger': a['stress_trigger'],
                    'rushed': a['rushed']})
    client.post(f"/matches/{match['matchId']}/complete")
    return log


def play_student(client, student_id: str, profile: dict, question_tags: dict,
                 matches: int, seed: int = 0) -> list[list[dict]]:
    """Create the student and play ``matches`` matches; returns one answer log
    per match. A match the server returns empty is kept as [] (it cannot be
    completed) and does not count, up to 3 extra attempts."""
    client.post('/students', {'studentId': student_id})
    sim = SimStudent(profile, question_tags, seed=seed)
    logs, played, attempts = [], 0, 0
    while played < matches and attempts < matches + 3:
        log = play_match(client, student_id, sim)
        logs.append(log)
        played += bool(log)
        attempts += 1
    return logs
