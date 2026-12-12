"""Run a simulated student through the real services without HTTP.

The question set goes through the same insert + corpus reprocessing as
POST /questions/batch, so every derived attribute (quartiles, cognitive
load, time pressure, BKT probabilities) is the engine's own. Each match is
10 questions drawn at random (random topic order, no repeats inside a
match) and is completed through LearningAnalytics._complete_player, the
code behind POST /matches/{id}/complete.

What this leaves out on purpose: question selection. Treatments do not
change what is served here, so the diagnosis sees the profile's behavior on
an unfiltered mix. scripts/simulate/play.py plays the same profiles through
the API, selection included.

Needs the app's dependencies (pandas etc.); only play.py/student.py are
stdlib-only.
"""
from __future__ import annotations

import random

from scripts.simulate.play import MATCH_SIZE
from scripts.simulate.student import SimStudent


def build_analytics(question_set: dict):
    from services.Data_service import Data_Service, SigletonMeta
    from services.LearningAnalytics import LearningAnalytics
    from services.storage.memory import InMemoryRepository

    SigletonMeta._instances.clear()
    ds = Data_Service(repository=InMemoryRepository())
    analytics = LearningAnalytics(ds)
    for q in question_set['Questions']:
        analytics.add_question(**q)
    analytics.reprocess_corpus()
    return analytics


def run_offline(analytics, profile: dict, question_set: dict, matches: int,
                seed: int, prefix: str = 'sim') -> dict:
    from server.dto import question_dto

    ds = analytics.data_service
    sid = f"{prefix}-{profile['profile_id']}-{seed}"
    ds.add_student(sid)
    rng = random.Random(seed * 7919 + 17)
    sim = SimStudent(profile, question_set['sim_tags'], seed=seed)
    questions = [question_dto(q) for q in ds.list_questions()]
    questions.sort(key=lambda q: q['id'])
    logs = []
    for m in range(matches):
        served = rng.sample(questions, min(MATCH_SIZE, len(questions)))
        sim.start_match()
        answers, log = [], []
        for q in served:
            a = sim.answer(q)
            answers.append({'questionId': q['id'], 'optionId': a['option_id'],
                            'responseTimeSeconds': a['seconds'],
                            'stressTrigger': a['stress_trigger'], 'hintsUsed': 0})
            log.append({'questionId': q['id'], 'unit': q.get('unit_id'),
                        'optionId': a['option_id'], 'wrong': a['wrong'],
                        'seconds': a['seconds'], 'stressTrigger': a['stress_trigger'],
                        'rushed': a['rushed']})
        analytics._complete_player(sid, f'{sid}-m{m}', answers)
        logs.append(log)

    history = ds.get_diagnoses_history(sid, window=1)
    latest = history[-1] if history else {}
    return {'student_id': sid, 'logs': logs,
            'deltas': dict(latest.get('deltas') or {}),
            'diagnoses': set(latest.get('diagnoses') or []),
            'accumulated': set(ds.get_diagnoses(sid)),
            'priors': dict(ds.get_priors(sid)),
            'treatments': list(ds.get_treatments(sid) or []),
            'content_gaps': dict(ds.get_content_gaps(sid) or {}),
            'empty_matches': 0}
