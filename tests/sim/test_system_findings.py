"""System behaviors the profile simulations surfaced, pinned as tests.

The strict xfails describe what the Treatments Layout spec expects and the
system does not do yet; each one fails loudly (XPASS) once it is fixed, so
whoever fixes it flips the test.
"""
import pytest

from scripts.simulate.offline import build_analytics
from scripts.simulate.play import load_question_set
from services.Entities import Question


@pytest.fixture(scope='module')
def question_set():
    return load_question_set()


def test_theoretical_time_in_attrs_is_accepted():
    """POST /questions/batch accepts attrs.theoretical_time (the API schema has
    it); the entity used to crash on it with an unexpected-keyword TypeError."""
    q = Question(q_id='q1', question_text='t', explanation='e', skill_cluster_id='s',
                 attrs={'theoretical_time': 35, 'logical_steps': 3})
    assert q.attrs.theoretical_time == 35
    assert q.attrs.theoretical_solving_time == 35


@pytest.mark.xfail(strict=True, reason=(
    "a student's diagnoses only ever grow: add_diagnosis appends (memory) or "
    "upserts (MySQL) and never removes a diagnosis the latest run no longer "
    "finds, so one noisy early run keeps its treatment forever"))
def test_current_diagnoses_follow_the_latest_run(question_set):
    analytics = build_analytics(question_set)
    ds = analytics.data_service
    ds.add_student('S1')
    ds.add_diagnosis('S1', ['stress'], deltas={'stress_ratio': 2.5}, timestamp='t1')
    ds.add_diagnosis('S1', ['language'], deltas={'language': -0.3}, timestamp='t2')
    assert sorted(ds.get_diagnoses('S1')) == ['language']


@pytest.mark.xfail(strict=True, reason=(
    'POST /matches/{id}/complete forces a diagnosis after every match, from '
    'the first 10 answers on; the Treatments Layout spec diagnoses over 100+ '
    'questions (the engine\'s own 100-answer gate is bypassed by force=True)'))
def test_no_diagnosis_before_100_answers(question_set):
    analytics = build_analytics(question_set)
    ds = analytics.data_service
    ds.add_student('S1')
    questions = ds.list_questions()[:10]
    answers = [{'questionId': q.id,
                'optionId': next(o.option_id for o in q.options if not o.is_correct),
                'responseTimeSeconds': 5.0, 'stressTrigger': int(i > 0)}
               for i, q in enumerate(questions)]
    analytics._complete_player('S1', 'm1', answers)
    assert ds.get_diagnoses_history('S1', window=5) == []


@pytest.mark.xfail(strict=True, reason=(
    'content-gap treatment rows restrict the WHOLE match to their skill '
    '(conditions are AND-ed, a gap row\'s Topic is its skill cluster), so two '
    'gaps on different skills leave no candidate question; in the API '
    'simulation students regularly get empty matches this way'))
def test_two_content_gaps_still_leave_questions(question_set):
    analytics = build_analytics(question_set)
    ds = analytics.data_service
    ds.add_student('S1')
    ds.update_content_gaps('S1', {'u1.l1.o1.sc_density': 'Gap_Absence',
                                  'u2.l1.o1.sc_pe_ke': 'Gap_Absence'})
    analytics.treatment_service.set_treatment_plan('S1')
    assert analytics.selection_service.get_candidate_questions('S1')
