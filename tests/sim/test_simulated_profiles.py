"""Every Treatments Layout profile, simulated through the real services.

Each profile in tests/fixtures/profiles plays 20 matches (200 answers) on
the preliminary question set (tests/fixtures/questions), three times with
different seeds, through the code behind POST /matches/{id}/complete. The
assertions use the engine's LATEST diagnosis run over the full history:

  true positives   each expected diagnosis fires in at least 2 of 3 runs
  true negatives   every other diagnosis the engine has stays on the healthy
                   side of its cutoff, on average over the 3 runs - except
                   the ones the profile lists in expected.engine_also_flags,
                   each with the reason the engine cannot separate it
  treatments       each banded diagnosis gets the treatment level its
                   severity band calls for
  BKT              base profiles: mean BKT prior close to the mean latent
                   mastery, and weak < average < excellent

Where the engine cannot see what the doc describes, the check is a strict
xfail carrying the reason (expected.xfail in the profile). See
docs/test_profiles.md.
"""
from __future__ import annotations

import json
import random
import statistics
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from scripts.simulate.build_profiles import METRIC_KEY, flagged
from scripts.simulate.offline import build_analytics, run_offline
from scripts.simulate.play import load_profiles, load_question_set
from services.behavioral_diagnosis.behavioral_diagnosis import DEFAULT_PARAMETERS
from services.treatment_bands import BANDED_DIAGNOSES, band_for, treatment_value

SEEDS = (0, 1, 2)
MATCHES = 20
BKT_MEAN_TOLERANCE = 0.25
BKT_SKILL_TOLERANCE = 0.20

PROFILES = {p['profile_id']: p for p in load_profiles()}
QUESTION_SET = load_question_set()
SKILL_OF = {q['q_id']: q['skill_cluster_id'] for q in QUESTION_SET['Questions']}


@pytest.fixture(scope='module')
def runs():
    random.seed(0)
    np.random.seed(0)
    analytics = build_analytics(QUESTION_SET)
    return {pid: [run_offline(analytics, p, QUESTION_SET, MATCHES, seed)
                  for seed in SEEDS]
            for pid, p in PROFILES.items()}


def _params(check):
    out = []
    for pid, p in sorted(PROFILES.items()):
        reason = (p['expected'].get('xfail') or {}).get(check)
        marks = [pytest.mark.xfail(reason=reason, strict=True)] if reason else []
        out.append(pytest.param(pid, id=pid, marks=marks))
    return out


def test_question_set_and_profiles_line_up():
    skills = {s['skill_cluster_id'] for s in QUESTION_SET['curriculum']['skills']}
    assert len(QUESTION_SET['Questions']) == 27
    for p in PROFILES.values():
        # every cluster of both question sets, prerequisite parents included
        assert set(p['latent_masteries']) == skills, p['profile_id']
        for gap_list in p['content_gaps'].values():
            assert set(gap_list) <= skills
    assert len(PROFILES) == 19


@pytest.mark.parametrize('pid', _params('true_positives'))
def test_true_positives(runs, pid):
    expected = PROFILES[pid]['expected']['diagnoses']
    fired = Counter(d for r in runs[pid] for d in r['diagnoses'])
    missing = {d: f'{fired[d]}/{len(SEEDS)}' for d in expected if fired[d] < 2}
    assert not missing, f'expected diagnoses not found in most runs: {missing}'


@pytest.mark.parametrize('pid', _params('true_negatives'))
def test_true_negatives(runs, pid):
    exp = PROFILES[pid]['expected']
    allowed = set(exp['diagnoses']) | set(exp['engine_also_flags'])
    wrong = {}
    for diagnosis, key in METRIC_KEY.items():
        if diagnosis in allowed:
            continue
        values = [r['deltas'].get(key) for r in runs[pid]]
        values = [v for v in values if v is not None and v == v]
        if values and flagged(diagnosis, statistics.mean(values)):
            wrong[diagnosis] = round(statistics.mean(values), 3)
    assert not wrong, f'engine flags diagnoses this profile does not have: {wrong}'


@pytest.mark.parametrize('pid', _params('treatments'))
def test_treatments_follow_severity_bands(runs, pid):
    for r in runs[pid]:
        rows = {row['diagnosis_id']: row for row in r['treatments']}
        for diagnosis in sorted(r['diagnoses'] & BANDED_DIAGNOSES):
            delta = r['deltas'].get(METRIC_KEY[diagnosis])
            band = band_for(diagnosis, delta, DEFAULT_PARAMETERS[diagnosis])
            assert diagnosis in rows, (r['student_id'], diagnosis)
            assert rows[diagnosis]['value'] == treatment_value(diagnosis, band), (
                r['student_id'], diagnosis, band, delta)


def _bkt_pairs(profile, result, min_answers=3):
    counts = Counter(SKILL_OF[a['questionId']] for m in result['logs'] for a in m)
    return [(result['priors'][s], profile['latent_masteries'][s])
            for s, n in counts.items() if n >= min_answers and s in result['priors']]


def _mean_prior(pid, runs):
    return statistics.mean(b for r in runs[pid] for b, _ in _bkt_pairs(PROFILES[pid], r))


@pytest.mark.parametrize('pid', ['base_weak', 'base_average', 'base_excellent'])
def test_bkt_mean_mastery_tracks_latent(runs, pid):
    pairs = [pair for r in runs[pid] for pair in _bkt_pairs(PROFILES[pid], r)]
    bkt = statistics.mean(b for b, _ in pairs)
    latent = statistics.mean(m for _, m in pairs)
    assert abs(bkt - latent) <= BKT_MEAN_TOLERANCE, (round(bkt, 3), round(latent, 3))


def test_bkt_orders_weak_average_excellent(runs):
    assert (_mean_prior('base_weak', runs) < _mean_prior('base_average', runs)
            < _mean_prior('base_excellent', runs))


@pytest.mark.xfail(strict=True, reason=(
    'per skill, BKT whipsaws: the derived p_s is 0.01-0.10, so one wrong answer '
    'nearly erases a mastered skill, and the percentage change is copied onto '
    'similar skills; final priors sit near 0.01 or 0.99 instead of the latent '
    'mastery'))
@pytest.mark.parametrize('pid', ['base_average'])
def test_bkt_per_skill_within_tolerance(runs, pid):
    pairs = [pair for r in runs[pid] for pair in _bkt_pairs(PROFILES[pid], r)]
    mae = statistics.mean(abs(b - m) for b, m in pairs)
    assert mae <= BKT_SKILL_TOLERANCE, round(mae, 3)
