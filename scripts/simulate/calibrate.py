"""Run every profile through the real app (in memory) and report how the
engine's own metrics land against each profile's targets.

    python -m scripts.simulate.calibrate --seeds 5 --matches 12

Used to tune EFFECTS in build_profiles.py; prints per profile the mean
engine delta per metric and how often each diagnosis fired across seeds.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
from collections import Counter, defaultdict

os.environ.setdefault('STORAGE_MODE', 'memory')
os.environ.setdefault('EMBEDDING_FALLBACK', '1')
os.environ.setdefault('USE_SCIBERT_NER', '0')
os.environ.setdefault('POST_FEEDBACK_ENABLED', '0')
os.environ['OPENROUTER_API_KEY'] = ''
os.environ.setdefault('SPRINTLAB_LOG_LEVEL', 'ERROR')

METRICS = ('language', 'working_memory', 'processing_speed', 'flexibility',
           'attention', 'reasoning', 'frustration', 'stress_ratio',
           'impulse_error_rate')


class LocalClient:
    """post/get over FastAPI's TestClient, raising on HTTP errors."""

    def __init__(self, test_client):
        self.c = test_client

    def post(self, path, body=None):
        r = self.c.post(path, json=body)
        if r.status_code >= 400:
            raise RuntimeError(f'POST {path} -> {r.status_code}: {r.text[:300]}')
        return r.json() if r.content else None

    def get(self, path, params=None):
        r = self.c.get(path, params=params)
        if r.status_code >= 400:
            raise RuntimeError(f'GET {path} -> {r.status_code}: {r.text[:300]}')
        return r.json()


def run_profile(client, profile, tags, matches, seed, prefix='sim'):
    from scripts.simulate.play import play_student
    sid = f"{prefix}-{profile['profile_id']}-{seed}"
    logs = play_student(client, sid, profile, tags, matches, seed=seed)
    state = client.get(f'/students/{sid}')
    history = client.get(f'/students/{sid}/diagnoses/history', params={'window': 1})
    latest = (history.get('history') or [{}])[-1]
    priors = client.get(f'/students/{sid}/priors').get('priors') or {}
    #diagnoses is the latest run over the full history; the student's
    #stored set only ever grows (see docs/test_profiles.md), kept apart
    return {'student_id': sid, 'logs': logs, 'state': state,
            'deltas': latest.get('deltas') or {}, 'priors': priors,
            'diagnoses': set(latest.get('diagnoses') or []),
            'accumulated': set(state.get('diagnoses') or []),
            'treatments': state.get('treatments') or [],
            'empty_matches': sum(1 for m in logs if not m)}


def bkt_error(profile, result, min_answers=3):
    """Mean |BKT prior - latent mastery| over skills answered min_answers+ times."""
    import json
    from scripts.simulate.play import QUESTION_SET
    skill_of = {q['q_id']: q['skill_cluster_id'] for q in
                json.loads(QUESTION_SET.read_text(encoding='utf8'))['Questions']}
    counts = Counter(skill_of.get(a['questionId']) for m in result['logs'] for a in m)
    errors = [abs(result['priors'][s] - profile['latent_masteries'][s])
              for s, n in counts.items()
              if n >= min_answers and s in result['priors'] and s in profile['latent_masteries']]
    return statistics.mean(errors) if errors else float('nan')


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--seeds', type=int, default=3)
    parser.add_argument('--matches', type=int, default=12)
    parser.add_argument('--only', default='')
    parser.add_argument('--mode', choices=('offline', 'api'), default='offline')
    parser.add_argument('--write', default='',
                        help='write detection rates + mean metrics to this JSON file')
    args = parser.parse_args(argv)

    import numpy as np
    from fastapi.testclient import TestClient
    from server.main import app
    from scripts.simulate.play import load_profiles, load_question_set, seed_question_set

    np.random.seed(0)
    qset = load_question_set()
    tags = qset['sim_tags']
    profiles = [p for p in load_profiles()
                if not args.only or any(o in p['profile_id'] for o in args.only.split(','))]
    from scripts.simulate.offline import build_analytics, run_offline
    with TestClient(app) as tc:
        if args.mode == 'api':
            client = LocalClient(tc)
            seed_question_set(client, qset)
            runner = lambda p, seed: run_profile(client, p, tags, args.matches, seed)
        else:
            analytics = build_analytics(qset)
            runner = lambda p, seed: run_offline(analytics, p, qset, args.matches, seed)
        summary = {}
        for p in profiles:
            maes = []
            fired = Counter()
            values = defaultdict(list)
            err = []
            empty = 0
            for seed in range(args.seeds):
                r = runner(p, seed)
                maes.append(bkt_error(p, r))
                fired.update(r['diagnoses'])
                for k in METRICS:
                    v = r['deltas'].get(k)
                    if v is not None:
                        values[k].append(v)
                empty += r['empty_matches']
                answers = [a for m in r['logs'] for a in m]
                err.append(sum(a['wrong'] for a in answers) / len(answers))
            exp = set(p['expected']['diagnoses'])
            print(f"\n{p['profile_id']}  expect={sorted(exp)}  err={statistics.mean(err):.2f}"
                  + (f'  EMPTY MATCHES={empty}' if empty else ''))
            print('   fired: ' + ', '.join(
                f"{d}{'*' if d in exp else ''}={n}/{args.seeds}" for d, n in sorted(fired.items())))
            summary[p['profile_id']] = {
                'seeds': args.seeds, 'matches': args.matches,
                'error_rate': round(statistics.mean(err), 3),
                'fired': {d: n / args.seeds for d, n in sorted(fired.items())},
                'metrics': {k: round(statistics.mean(v), 3) for k, v in values.items() if v},
                'bkt_mae': round(statistics.mean(maes), 3)}
            print(f'   BKT mean abs error vs latent: {statistics.mean(maes):.3f}')
            print('   ' + '  '.join(
                f"{k[:10]}={statistics.mean(v):+.3f}" for k, v in values.items() if v))
        if args.write:
            import json
            with open(args.write, 'w', encoding='utf8') as fh:
                json.dump(summary, fh, indent=1)
                fh.write('\n')


if __name__ == '__main__':
    sys.exit(main())

