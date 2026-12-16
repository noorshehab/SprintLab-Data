"""Drive the SprintLab API the way a real run-through would.

For each synthetic student: create the student, then repeatedly create a
match, answer every question according to a behavior profile, and complete
the match, until the student has enough answers for a first diagnosis and
several re-diagnoses. Then check that the outcome makes sense: the profile's
diagnosis shows up, treatment rows exist, and hints are placed.

Students are named rt-<timestamp>-<profile>-<n> so they are easy to find.
Nothing is ever deleted.

    python scripts/runthrough.py --base-url http://localhost:8000 --students 6
    python scripts/runthrough.py --base-url https://staging.example --students 2 \
        --profiles stress,attention

Against a fresh in-memory server, add --seed-questions 40 to insert a small
synthetic question bank first (never do that against a shared database: it
adds questions and reprocesses the corpus).

Exit code 0 when every check passed (skips allowed), 1 otherwise.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

try:  # imported as scripts.runthrough (tests) or run as a script
    from scripts.simulate.atlas import atlas_response
except ImportError:
    from simulate.atlas import atlas_response

PROFILES = ('average', 'weak', 'stress', 'impulsive', 'attention', 'working_memory')

#diagnosis each profile is built to trigger (None: nothing specific)
EXPECTED = {
    'average': None,
    'weak': None,
    'stress': 'stress',
    'impulsive': 'impulsiveness',
    'attention': 'attention_span',
    'working_memory': 'working_memory',
}
#diagnoses a profile must NOT show, because it never produces their signal
MUST_NOT = {
    'average': {'stress', 'impulsiveness'},
    'weak': {'stress', 'impulsiveness'},
    'attention': {'stress', 'impulsiveness'},
    'working_memory': {'stress', 'impulsiveness'},
    'stress': {'impulsiveness'},
    'impulsive': {'stress'},
}
HINT_DIAGNOSES = ('working_memory', 'flexibility', 'language', 'impulsiveness')
#every behavioral diagnosis; a server that does not report its analytics mode
#(older than ANALYTICS_MODE) runs them all
ALL_DIAGNOSES = frozenset({'reasoning', 'language', 'flexibility', 'attention_span',
                           'frustration', 'working_memory', 'processing_speed',
                           'stress', 'impulsiveness'})


#--- HTTP --------------------------------------------------------------------

def normalize_base_url(base_url: str) -> str:
    """Tolerate the forms the URL arrives in from CI variables: stray
    whitespace or line breaks, and a bare host without a scheme."""
    url = (base_url or '').strip()
    if url and '://' not in url:
        url = 'https://' + url
    return url.rstrip('/')


class Api:
    def __init__(self, base_url: str, timeout: float = 120.0):
        self.base = normalize_base_url(base_url)
        self.timeout = timeout
        self.calls = 0

    def request(self, method: str, path: str, body=None, params=None, ok=(200, 201, 202)):
        url = self.base + path
        if params:
            url += '?' + urllib.parse.urlencode(params)
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={'Content-Type': 'application/json',
                                              'User-Agent': 'sprintlab-runthrough'})
        self.calls += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:  # plain-text error pages ("Internal Server Error")
            payload = raw.decode(errors='replace')[:300]
        if status not in ok:
            raise RuntimeError(f'{method} {path} -> {status}: {str(payload)[:300]}')
        return payload

    def get(self, path, **kw):
        return self.request('GET', path, **kw)

    def post(self, path, body=None, **kw):
        return self.request('POST', path, body, **kw)


#--- behavior profiles -------------------------------------------------------

@dataclass
class Answer:
    wrong: bool
    stress: int = 0
    seconds: float = 20.0
    impulsive: bool = False


def decide(profile: str, n: int, question: dict, rng: random.Random,
           position: int = 0, match_length: int = 10) -> Answer:
    """What a student with this profile does on their n-th answer, the
    position-th question (0-based) of a match of match_length."""
    load = question.get('cognitive_load') or 0
    if profile == 'average':
        return Answer(wrong=rng.random() < 0.3, seconds=rng.uniform(15, 40))
    if profile == 'weak':
        return Answer(wrong=rng.random() < 0.6, seconds=rng.uniform(20, 60))
    if profile == 'stress':
        triggered = rng.random() < 0.35
        wrong = rng.random() < (0.9 if triggered else 0.15)
        return Answer(wrong=wrong, stress=int(triggered), seconds=rng.uniform(10, 30))
    if profile == 'impulsive':
        wrong = rng.random() < 0.45
        return Answer(wrong=wrong, impulsive=wrong, seconds=rng.uniform(3, 8))
    if profile == 'attention':
        # focus fades during each match: accurate early, errors pile up over
        # the last questions (attention is measured within each match)
        late = position >= match_length - 3
        return Answer(wrong=rng.random() < (0.75 if late else 0.1),
                      seconds=rng.uniform(15, 40) + position * 1.5)
    if profile == 'working_memory':
        # struggles only on the heaviest questions (the metric compares the
        # top quartile of cognitive load against the rest)
        wrong = rng.random() < (0.9 if load >= 4 else 0.1)
        return Answer(wrong=wrong, seconds=rng.uniform(20, 50))
    raise ValueError(profile)


def pick_option(question: dict, answer: Answer, rng: random.Random):
    options = question.get('options') or []
    if not options:
        return None
    right = [o for o in options if o.get('is_correct')]
    wrong = [o for o in options if not o.get('is_correct')]
    if not answer.wrong:
        return (right or options)[0]['option_id']
    impulsive = [o for o in wrong if o.get('distractor_impulsive')]
    calm = [o for o in wrong if not o.get('distractor_impulsive')]
    pool = (impulsive or wrong) if answer.impulsive else (calm or wrong)
    return rng.choice(pool)['option_id'] if pool else options[0]['option_id']


#--- run ---------------------------------------------------------------------

@dataclass
class StudentRun:
    student_id: str
    profile: str
    answered: int = 0
    matches: int = 0
    untagged: int = 0  # questions without options: correctness not controllable
    checks: list = field(default_factory=list)  # (status, name, detail)

    def check(self, ok, name, detail=''):
        self.checks.append(('PASS' if ok else 'FAIL', name, detail))

    def skip(self, name, detail):
        self.checks.append(('SKIP', name, detail))


def play_match(api: Api, run: StudentRun, rng: random.Random):
    match = api.post('/matches', {'studentId': run.student_id})
    questions = match.get('questions') or []
    if not questions:
        raise RuntimeError(f'no questions served to {run.student_id}')
    for position, item in enumerate(questions):
        q = item['question']
        answer = decide(run.profile, run.answered, q, rng, position, len(questions))
        option_id = pick_option(q, answer, rng)
        body = {'studentId': run.student_id, 'questionId': q['id'],
                'responseTimeSeconds': round(answer.seconds, 2),
                'stressTrigger': answer.stress, 'timeout': False, 'hintsUsed': 0}
        if q.get('atlasDefinition'):
            body.update(atlas_response(q['atlasDefinition'], not answer.wrong))
        elif option_id is None:
            run.untagged += 1
            body['response'] = 0 if answer.wrong else 1
        else:
            body['optionId'] = option_id
        api.post(f"/matches/{match['matchId']}/answers", body)
        run.answered += 1
    api.post(f"/matches/{match['matchId']}/complete")
    run.matches += 1
    return match


def verify(api: Api, run: StudentRun, available_hints: dict,
           enabled: frozenset = ALL_DIAGNOSES, mode: str = 'full'):
    profile = api.get(f'/students/{run.student_id}')
    diagnoses = set(profile.get('diagnoses') or [])
    treatments = profile.get('treatments') or []
    run.check(profile.get('responsesCount') == run.answered, 'responses stored',
              f"{profile.get('responsesCount')} of {run.answered}")
    # BKT runs in every analytics mode
    run.check(bool(profile.get('priors')), 'mastery tracked',
              f"{len(profile.get('priors') or {})} skills")

    # ANALYTICS_MODE: a profile's diagnosis is expected only if the server
    # runs it, and nothing outside the enabled set may appear
    outside = diagnoses - enabled
    run.check(not outside, f'only diagnoses enabled in mode {mode}',
              f'unexpected={sorted(outside)}' if outside else '')
    expected = EXPECTED[run.profile]
    if expected and expected in enabled:
        run.check(expected in diagnoses, f'diagnosed {expected}',
                  f'diagnoses={sorted(diagnoses)}')
    elif expected:
        run.skip(f'diagnosed {expected}', f'not enabled in mode {mode}')
    unexpected = MUST_NOT[run.profile] & diagnoses
    run.check(not unexpected, 'no unrelated stress/impulsiveness',
              f'unexpected={sorted(unexpected)}' if unexpected else '')

    treated = {t['diagnosisId'] for t in treatments}
    banded = diagnoses & {'working_memory', 'processing_speed', 'flexibility', 'attention_span'}
    run.check(banded <= treated, 'treatment rows for banded diagnoses',
              f'missing={sorted(banded - treated)}' if banded - treated else
              f'{len(treatments)} rows')
    if 'attention_span' in diagnoses:
        creep = next((t['value'] for t in treatments
                      if t['diagnosisId'] == 'attention_span'), None)
        run.check(creep in (0, 2, 3), 'attention creep level', f'value={creep}')

    #one more match to look at hint placement
    match = api.post('/matches', {'studentId': run.student_id})
    questions = match.get('questions') or []
    run.check(all('preHintIds' in q for q in questions), 'questions carry preHintIds')
    pre_ids = {h['hintId'] for h in match.get('pre_hints') or []}
    for diagnosis in sorted(diagnoses & set(HINT_DIAGNOSES)):
        if not available_hints.get(diagnosis):
            run.skip(f'{diagnosis} pre-hint', 'no pre-hint seeded on this server')
            continue
        placed = {hid for q in questions for hid in q.get('preHintIds') or []}
        run.check(bool(pre_ids & set(available_hints[diagnosis])),
                  f'{diagnosis} pre-hint offered', f'pre_hints={sorted(pre_ids)}')
        if diagnosis == 'impulsiveness':
            needs = [q for q in questions
                     if any(o.get('distractor_impulsive') for o in q['question'].get('options') or [])]
            if needs:
                run.check(all(set(available_hints[diagnosis]) & set(q['preHintIds'])
                              for q in needs), 'impulse hint before impulsive questions',
                          f'{len(needs)} questions')
        elif not placed:
            run.skip(f'{diagnosis} hint placement', 'no question in this match needed it')
    if 'stress' in diagnoses:
        if available_hints.get('stress'):
            run.check(any(h.get('hintId') == 'post_stress' for h in match.get('post_hints') or []),
                      'stress post-feedback present')
        else:
            stress_items = [h for h in match.get('post_hints') or []
                            if h.get('pipelineType') == 'post_stress']
            run.check(bool(stress_items), 'stress post-feedback present')


def seed_questions(api: Api, count: int, tag: str):
    rng = random.Random(7)
    clusters = ['KC-RT-BIO', 'KC-RT-PHYS', 'KC-RT-CHEM']
    questions = []
    for i in range(count):
        qid = f'{tag}-q{i}'
        questions.append({
            'q_id': qid, 'skill_cluster_id': clusters[i % 3], 'unit_id': f'U{i % 2}',
            'lesson_id': f'L{i % 6}', 'question_type': 'mcq',
            'question_text': (f'Question {i}: a sample of {rng.randint(2, 9)} cells divides '
                              f'{rng.randint(2, 5)} times; how many cells are there now?'),
            'explanation': 'Multiply by two for every division.',
            'difficulty_level': round(0.1 + (i % 9) / 10, 2), 'p_g': 0.25,
            # cognitive load is re-derived from these on every batch insert
            'variables_count': 1 + (i % 5) * 2,
            'logical_steps': 1 + i % 4,
            'bloom_taxonomy_level': ['Remember', 'Understand', 'Apply', 'Analyze',
                                     'Evaluate'][i % 5],
            'options': [
                {'option_id': f'{qid}-A', 'content': 'right', 'is_correct': True,
                 'display_order': 0},
                {'option_id': f'{qid}-B', 'content': 'too fast', 'is_correct': False,
                 'display_order': 1, 'distractor_impulsive': True},
                {'option_id': f'{qid}-C', 'content': 'wrong', 'is_correct': False,
                 'display_order': 2},
            ],
        })
    result = api.post('/questions/batch', {'Questions': questions})
    return result.get('NumInserted', 0)


#--- Treatments Layout profiles (tests/fixtures/profiles) ----------------------

class _ApiClient:
    """Adapter so scripts/simulate/play.py can drive this script's Api."""

    def __init__(self, api: Api):
        self.api = api

    def post(self, path, body=None):
        return self.api.post(path, body)

    def get(self, path, params=None):
        return self.api.get(path, params=params)


def run_fixture_profiles(api: Api, profiles: list, tags: dict, matches: int,
                         tag: str, seed: int, enabled: frozenset = ALL_DIAGNOSES,
                         mode: str = 'full') -> list:
    from simulate.play import play_student

    runs = []
    client = _ApiClient(api)
    for i, profile in enumerate(profiles):
        pid = profile['profile_id']
        run = StudentRun(f'{tag}-{pid}', pid)
        runs.append(run)
        try:
            logs = play_student(client, run.student_id, profile, tags, matches,
                                seed=seed + i)
            run.answered = sum(len(m) for m in logs)
            run.matches = sum(1 for m in logs if m)
            empty = sum(1 for m in logs if not m)
            history = api.get(f'/students/{run.student_id}/diagnoses/history',
                              params={'window': 1}).get('history') or [{}]
            latest = set(history[-1].get('diagnoses') or [])
            exp = profile['expected']
            known = (exp.get('xfail') or {}).get('true_positives')
            if isinstance(known, dict):  # {'reason', 'strict'}
                known = known.get('reason')
            outside = latest - enabled
            run.check(not outside, f'only diagnoses enabled in mode {mode}',
                      f'unexpected={sorted(outside)}' if outside else '')
            for diagnosis in exp['diagnoses']:
                if diagnosis not in enabled:
                    run.skip(f'diagnosed {diagnosis}', f'not enabled in mode {mode}')
                elif diagnosis in latest:
                    run.check(True, f'diagnosed {diagnosis}')
                elif known:
                    run.skip(f'diagnosed {diagnosis}', 'known engine gap: ' + known[:90])
                else:
                    # one run on a live server (question selection, treatments,
                    # a shared bandit) misses a diagnosis now and then even when
                    # the offline calibration catches it 90%+ of the time; the
                    # detection-rate checks live in tests/sim, so here it WARNs
                    rate = (exp.get('calibration') or {}).get('fired', {}).get(diagnosis)
                    detail = f'latest run={sorted(latest)}' + (
                        f'; caught in {rate:.0%} of calibration runs' if rate is not None else '')
                    run.checks.append(('WARN', f'diagnosed {diagnosis}', detail))
            allowed = set(exp['diagnoses']) | set(exp['engine_also_flags'])
            extra = (latest & enabled) - allowed
            if extra and (exp.get('xfail') or {}).get('true_negatives'):
                run.skip('no unrelated diagnoses', 'known engine gap: ' + ', '.join(sorted(extra)))
            elif extra:
                # one run is noisy: each CI metric false-flags ~10-25% of single
                # runs on this set (docs/test_profiles.md); the pytest suite
                # checks true negatives over several runs instead
                run.checks.append(('WARN', 'no unrelated diagnoses',
                                   f'unexpected in this run={sorted(extra)}'))
            else:
                run.check(True, 'no unrelated diagnoses')
            run.check(run.answered >= 100, '100+ answers',
                      f'{run.answered} answers' + (f', {empty} empty matches' if empty else ''))
        except Exception as exc:
            run.check(False, 'run completed', str(exc))
        print(f'  {run.student_id}: {run.answered} answers in {run.matches} matches')
    return runs


def question_bank_problem(api, minimum: int = 10) -> str | None:
    """Why the server's question bank can't support a run-through, or None."""
    questions = api.get('/questions', body={'allQs': 'True'}).get('Questions') or []
    playable = [q for q in questions if q.get('atlasDefinition') or (
                len(q.get('options') or []) >= 2
                and any(o.get('is_correct') for o in q['options']))]
    if len(playable) >= minimum:
        return None
    return (f'{len(questions)} questions, {len(playable)} with answer options and a '
            f'correct one (need {minimum}); load a real question set first')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--base-url', default='http://localhost:8000')
    parser.add_argument('--students', type=int, default=len(PROFILES),
                        help='students to run; profiles are assigned round-robin')
    parser.add_argument('--profiles', default=','.join(PROFILES),
                        help=f'comma list from: {", ".join(PROFILES)}; or a profile '
                             'file/folder such as tests/fixtures/profiles')
    parser.add_argument('--question-set', default='',
                        help='load a question set (e.g. tests/fixtures/questions/test_set.json) '
                             'first: curriculum + questions (fresh local servers only)')
    parser.add_argument('--matches', type=int, default=12,
                        help='matches per student when --profiles is a fixture path')
    parser.add_argument('--answers', type=int, default=130,
                        help='answers per student (first diagnosis needs 100)')
    parser.add_argument('--seed-questions', type=int, default=0,
                        help='insert N synthetic questions first (fresh local servers only)')
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    fixture_profiles = None
    if Path(args.profiles).exists():
        from simulate.play import load_profiles
        fixture_profiles = load_profiles(args.profiles)
        profiles = []
    else:
        profiles = [p.strip() for p in args.profiles.split(',') if p.strip()]
        bad = [p for p in profiles if p not in PROFILES]
        if bad:
            parser.error(f'unknown profiles: {bad}')

    api = Api(args.base_url)
    rng = random.Random(args.seed)
    tag = f'rt-{time.strftime("%Y%m%d%H%M%S")}'
    started = time.time()

    health = api.get('/health')
    if not health.get('runtimeReady'):
        print(f'server not ready: {health}')
        return 1
    mode = health.get('analyticsMode') or 'full'
    enabled = frozenset(health['enabledDiagnoses']) if 'enabledDiagnoses' in health \
        else ALL_DIAGNOSES
    print(f'analytics mode: {mode} (diagnoses: {", ".join(sorted(enabled)) or "none"})')
    if args.seed_questions:
        print(f'seeded {seed_questions(api, args.seed_questions, tag)} questions')
    tags = {}
    if args.question_set:
        from simulate.play import load_question_set, seed_question_set
        qset = load_question_set(args.question_set)
        tags = qset.get('sim_tags') or {}
        print(f'loaded {seed_question_set(_ApiClient(api), qset)} questions from '
              f'{args.question_set}')

    problem = question_bank_problem(api)
    if problem:
        # without options the server can't tell right from wrong: every answer
        # counts as correct, nothing is ever diagnosed, and the run would only
        # add useless rt- students
        print(f'FAIL  question bank: {problem}')
        return 1

    available_hints: dict[str, list[str]] = {}
    hint_errors = []
    for diagnosis in (*HINT_DIAGNOSES, 'stress'):
        try:
            hints = api.get('/hints/pre', params={'diagnosis': diagnosis}).get('hints') or []
        except RuntimeError as exc:
            hint_errors.append(str(exc))
            hints = []
        available_hints[diagnosis] = [h['hintId'] for h in hints]

    runs = []
    if fixture_profiles is not None:
        runs = run_fixture_profiles(api, fixture_profiles, tags, args.matches, tag, args.seed,
                                    enabled, mode)
    for i in range(0 if fixture_profiles is not None else args.students):
        profile = profiles[i % len(profiles)]
        run = StudentRun(f'{tag}-{profile}-{i}', profile)
        runs.append(run)
        try:
            api.post('/students', {'studentId': run.student_id})
            while run.answered < args.answers:
                play_match(api, run, rng)
            verify(api, run, available_hints, enabled, mode)
        except Exception as exc:  # report and keep going with the next student
            run.check(False, 'run completed', str(exc))
        print(f'  {run.student_id}: {run.answered} answers in {run.matches} matches')

    print(f'\nRun-through against {args.base_url} ({api.calls} requests, '
          f'{time.time() - started:.0f}s)\n')
    failed = 0
    for run in runs:
        statuses = [c[0] for c in run.checks]
        verdict = 'FAIL' if 'FAIL' in statuses else 'PASS'
        failed += verdict == 'FAIL'
        print(f'{verdict}  {run.student_id}  [{run.profile}]')
        for status, name, detail in run.checks:
            print(f'      {status:4}  {name}' + (f'  ({detail})' if detail else ''))
        if run.untagged:
            print(f'      NOTE  {run.untagged} answers were to questions without options')
    print(f'\n{len(runs) - failed}/{len(runs)} students passed')
    if hint_errors:
        print(f'FAIL  pre-hint lookup: {hint_errors[0]}'
              + (f' (and {len(hint_errors) - 1} more)' if len(hint_errors) > 1 else ''))
    return 1 if failed or hint_errors else 0


if __name__ == '__main__':
    sys.exit(main())
