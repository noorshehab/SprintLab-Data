"""System behaviors the profile simulations surfaced, now fixed and pinned.

Each test was a strict xfail on feature/simulated-profiles; the reason it
failed is kept in the docstring.
"""
import pytest

from scripts.runthrough import decide, normalize_base_url, question_bank_problem
from scripts.simulate.offline import build_analytics
from scripts.simulate.play import load_question_set
from services.Entities import Question

GAP_A = 'u1.l1.o1.sc_density'   # has Remember/Understand questions
GAP_B = 'u2.l1.o1.sc_pe_ke'


@pytest.fixture
def analytics():
    return build_analytics(load_question_set())


def test_theoretical_time_in_attrs_is_accepted():
    """POST /questions/batch accepts attrs.theoretical_time (the API schema has
    it); the entity used to crash on it with an unexpected-keyword TypeError."""
    q = Question(q_id='q1', question_text='t', explanation='e', skill_cluster_id='s',
                 attrs={'theoretical_time': 35, 'logical_steps': 3})
    assert q.attrs.theoretical_time == 35
    assert q.attrs.theoretical_solving_time == 35


def test_current_diagnoses_follow_the_latest_run(analytics):
    """Diagnoses used to only grow: add_diagnosis appended (memory) or upserted
    (MySQL) and never removed one the latest run no longer found."""
    ds = analytics.data_service
    ds.add_student('S1')
    ds.add_diagnosis('S1', ['stress'], deltas={'stress_ratio': 2.5}, timestamp='t1')
    ds.add_diagnosis('S1', ['language'], deltas={'language': -0.3}, timestamp='t2')
    assert ds.get_diagnoses('S1') == ['language']
    # history keeps both runs
    assert [h['diagnoses'] for h in ds.get_diagnoses_history('S1', window=5)] == [
        ['stress'], ['language']]
    # and the treatment plan follows the current set
    plan = analytics.treatment_service.set_treatment_plan('S1')
    assert 'stress' not in {row['diagnosis_id'] for row in plan}


def test_a_run_that_finds_nothing_clears_the_current_set(analytics):
    ds = analytics.data_service
    ds.add_student('S1')
    ds.add_diagnosis('S1', ['working_memory'], deltas={'working_memory': -0.4},
                     timestamp='t1')
    ds.add_diagnosis('S1', [], deltas={'working_memory': 0.0}, timestamp='t2')
    assert ds.get_diagnoses('S1') == []
    assert analytics.treatment_service.set_treatment_plan('S1') == []


def _answers(questions, wrong=True):
    return [{'questionId': q.id,
             'optionId': next(o.option_id for o in q.options if o.is_correct != wrong),
             'responseTimeSeconds': 5.0, 'stressTrigger': int(i > 0)}
            for i, q in enumerate(questions)]


def test_no_behavioral_diagnosis_before_100_answers(analytics):
    """POST /matches/{id}/complete used to force a diagnosis after every match,
    from the first 10 answers on. BKT still updates every match."""
    ds = analytics.data_service
    ds.add_student('S1')
    questions = ds.list_questions()[:10]
    for match in range(9):
        result = analytics._complete_player('S1', f'm{match}', _answers(questions))
        assert result['behavioralScores'] == []
        assert result['deltaMastery']
    assert ds.get_diagnoses_history('S1', window=5) == []

    result = analytics._complete_player('S1', 'm9', _answers(questions))
    assert ds.count_responses('S1') == 100
    assert result['behavioralScores']
    assert len(ds.get_diagnoses_history('S1', window=5)) == 1


def test_diagnostics_route_still_diagnoses_on_demand(analytics):
    """POST /diagnostics/run (admin) keeps force=True: it diagnoses whatever
    the number of answers."""
    ds = analytics.data_service
    ds.add_student('S1')
    q = ds.list_questions()[0]
    wrong = next(o.option_id for o in q.options if not o.is_correct)
    analytics.run_diagnostics('S1', [
        ('d1', '2026-01-01T00:00:00', q.id, wrong, None, False, 5.0, 0, 0, None)])
    assert len(ds.get_diagnoses_history('S1', window=5)) == 1


def _skills(candidates):
    return {q.skill_cluster_id for q in candidates.values()}


def test_two_content_gaps_still_leave_questions(analytics):
    """Content-gap rows used to be AND-ed into one query: one gap limited the
    whole match to that skill and two gaps on different skills matched
    nothing."""
    ds = analytics.data_service
    ds.add_student('S1')
    ds.update_content_gaps('S1', {GAP_A: 'Gap_Absence', GAP_B: 'Gap_Absence'})
    analytics.treatment_service.set_treatment_plan('S1')
    candidates = analytics.selection_service.get_candidate_questions('S1')
    assert len(_skills(candidates)) > 2
    # the gap skills are limited to Remember/Understand; other skills are not
    for q in candidates.values():
        if q.skill_cluster_id in (GAP_A, GAP_B):
            assert q.bloom_taxonomy_level in ('Remember', 'Understand'), q.id
    assert any(q.bloom_taxonomy_level not in ('Remember', 'Understand')
               for q in candidates.values())


def test_gap_skill_without_easy_questions_keeps_other_skills(analytics):
    ds = analytics.data_service
    ds.add_student('S1')
    hard_only = next(
        s for s in {q.skill_cluster_id for q in ds.list_questions()}
        if all(q.bloom_taxonomy_level not in ('Remember', 'Understand')
               for q in ds.list_questions() if q.skill_cluster_id == s))
    ds.update_content_gaps('S1', {hard_only: 'Gap_Absence'})
    analytics.treatment_service.set_treatment_plan('S1')
    candidates = analytics.selection_service.get_candidate_questions('S1')
    assert candidates and hard_only not in _skills(candidates)


def test_match_is_never_empty_when_constraints_match_nothing(analytics):
    ds = analytics.data_service
    ds.add_student('S1')
    ds.create_treatment('S1', 'working_memory', 'cognitive_load', '<=', -1)
    assert analytics.selection_service.get_candidate_questions('S1')


@pytest.mark.parametrize('raw', [
    'learning-intelligence-staging-api.noxed.tech\r\n',
    ' https://learning-intelligence-staging-api.noxed.tech/ ',
])
def test_runthrough_base_url_tolerates_ci_variable_forms(raw):
    """The staging run-through failed: API_BASE_URL had no scheme and a
    trailing CRLF ('unknown url type')."""
    assert normalize_base_url(raw) == 'https://learning-intelligence-staging-api.noxed.tech'


class _FakeApi:
    def __init__(self, questions):
        self.questions = questions

    def get(self, path, **kw):
        assert path == '/questions' and kw['body'] == {'allQs': 'True'}
        return {'Questions': self.questions}


def test_runthrough_refuses_a_question_bank_without_options():
    """Staging's bank held only unit-test fixture questions with no options:
    every answer counted as correct and 110 answers produced no diagnosis."""
    bare = [{'id': f'q{i}', 'options': []} for i in range(27)]
    problem = question_bank_problem(_FakeApi(bare))
    assert problem and '27 questions, 0 with answer options' in problem
    playable = [{'id': f'q{i}', 'options': [{'option_id': 'a', 'is_correct': True},
                                            {'option_id': 'b', 'is_correct': False}]}
                for i in range(10)]
    assert question_bank_problem(_FakeApi(playable + bare)) is None


def test_runthrough_attention_student_fades_within_each_match():
    """The run-through's attention student used to miss every other question
    (a uniformly weak student), which the per-match attention measure rightly
    does not flag. It now fades over the last questions of each match."""
    import random
    from services.behavioral_diagnosis import behavioral_diagnosis as bd
    import pandas as pd
    rng = random.Random(0)
    errors = [int(decide('attention', m * 10 + p, {}, rng, p, 10).wrong)
              for m in range(20) for p in range(10)]
    early = sum(e for i, e in enumerate(errors) if i % 10 < 7) / 140
    late = sum(e for i, e in enumerate(errors) if i % 10 >= 7) / 60
    assert late > early + 0.4
    value = bd.attention(pd.DataFrame({'error': errors, 'match_id': [i // 10 for i in range(200)],
                                       'timestamps': range(200)}))
    row = bd.DEFAULT_PARAMETERS['attention_span']
    assert bd.CI(value, row['mean'], row['std'], row['sample_size'])
