"""The question-selection bandit learns from every completed match.

Before: the reward update ran only on the add_student_response path, only
once the student had diagnoses, and compared the two newest *expired*
priors-history snapshots (a match behind, split by second, missing skills
read as 0 / -100%). POST /matches/{id}/complete never fed it.
"""
from unittest.mock import patch

import pytest

from scripts.simulate.offline import build_analytics
from scripts.simulate.play import load_question_set
from services.Match_Service import Match_Service


@pytest.fixture
def analytics():
    return build_analytics(load_question_set())


def _answers(questions, wrong):
    return [{'questionId': q.id,
             'optionId': next(o.option_id for o in q.options if o.is_correct != wrong),
             'responseTimeSeconds': 20.0}
            for q in questions]


#--- reward -----------------------------------------------------------------

def test_reward_is_the_mastery_change_on_the_question_skills():
    before = {'A': 0.4, 'B': 0.6}
    assert Match_Service.question_reward(['A'], before, {'A': 0.55, 'B': 0.6}) == pytest.approx(0.15)
    assert Match_Service.question_reward(['A', 'B'], before, {'A': 0.5, 'B': 0.5}) == pytest.approx(0.0)
    assert Match_Service.question_reward(['B'], before, {'A': 0.4, 'B': 0.3}) == pytest.approx(-0.3)


def test_skills_missing_on_one_side_are_left_out_not_read_as_zero():
    # B has no value before the match: only A counts (not a +100% for B)
    assert Match_Service.question_reward(['A', 'B'], {'A': 0.4}, {'A': 0.5, 'B': 0.7}) == pytest.approx(0.1)
    # no skill with both values: no reward at all
    assert Match_Service.question_reward(['B'], {'A': 0.4}, {'A': 0.5, 'B': 0.7}) is None


#--- wiring -------------------------------------------------------------------

def test_complete_feeds_the_bandit_every_match_without_diagnoses(analytics):
    ds = analytics.data_service
    ds.add_student('S1')
    questions = ds.list_questions()[:10]
    with patch.object(analytics.selection_service, 'update',
                      wraps=analytics.selection_service.update) as update:
        for m in range(3):
            analytics._complete_player('S1', f'm{m}', _answers(questions, wrong=False))
    assert ds.get_diagnoses('S1') == []
    # a new student has no mastery stored before their first match, so that
    # match gives no before/after pair; every later match feeds the bandit
    assert update.call_count == 2
    context, frame, rewards = update.call_args.args
    assert context['id'] == 'S1'
    assert len(frame) == len(rewards) > 0


def test_improving_student_earns_positive_rewards_declining_negative(analytics):
    ds = analytics.data_service
    questions = ds.list_questions()[:10]
    results = {}
    for student, wrong in (('UP', False), ('DOWN', True)):
        ds.add_student(student)
        analytics._complete_player(student, f'{student}-m0', _answers(questions, wrong))
        before = dict(ds.get_priors(student))
        # no change in mastery -> zero reward
        rewards = analytics.match_service.reward_match(
            student, [q.id for q in questions], before, before)
        assert all(r == 0 for r in rewards.values())
        analytics._complete_player(student, f'{student}-m1', _answers(questions, wrong))
        after = ds.get_priors(student)
        results[student] = Match_Service.question_reward(
            questions[0].get_skills(), before, after)
    assert results['UP'] > 0
    assert results['DOWN'] < 0


def test_group_completion_rewards_each_player(analytics):
    ds = analytics.data_service
    for sid in ('P1', 'P2'):
        ds.add_student(sid)
    questions = ds.list_questions()[:10]
    answers = ([{**a, 'studentId': 'P1'} for a in _answers(questions, wrong=False)]
               + [{**a, 'studentId': 'P2'} for a in _answers(questions, wrong=True)])
    with patch.object(analytics.match_service, 'reward_match',
                      wraps=analytics.match_service.reward_match) as spy:
        analytics.complete_match({'matchId': 'g1', 'playerIds': ['P1', 'P2'],
                                  'answers': answers})
    assert sorted(call.args[0] for call in spy.call_args_list) == ['P1', 'P2']


def test_bandit_statistics_are_persisted(analytics):
    ds = analytics.data_service
    ds.add_student('S1')
    questions = ds.list_questions()[:10]
    for m in range(2):
        analytics._complete_player('S1', f'm{m}', _answers(questions, wrong=False))
    stats = ds.get_bandit_stats()
    assert stats
    assert sum(int(v['count']) for v in stats.values()) >= len(questions)


def test_a_bandit_failure_does_not_fail_the_match(analytics):
    ds = analytics.data_service
    ds.add_student('S1')
    questions = ds.list_questions()[:10]
    with patch.object(analytics.selection_service, 'update', side_effect=RuntimeError('boom')):
        result = analytics._complete_player('S1', 'm0', _answers(questions, wrong=False))
    assert result['deltaMastery']
