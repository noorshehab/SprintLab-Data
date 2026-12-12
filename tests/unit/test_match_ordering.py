"""Ordering contract tests for diagnosis-driven question serving.

flexibility and attention_span dictate HOW questions are served, i.e. their
ORDER in Match_Service.set_match:
  - flexibility      -> block practice: same skill cluster first (lesson
                        fallback for small clusters), then escalating
                        interleave levels 0-3; applied before attention_span
  - attention_span   -> hardest questions first (difficulty descending);
                        escalation lets the N hardest drift N positions later
  - stress           -> no longer affects question order
Query treatments (language, working_memory, processing_speed, gaps) are
built in Question_Selection_Service; ordering-only treatments never reach
the database.
"""
from types import SimpleNamespace

import pandas as pd
import pytest

from services.Data_service import Data_Service
from services.Match_Service import Match_Service
from services.question_bandit.MAB import ContextualBandit
from services.question_bandit.Question_Selection_service import Question_Selection_Service

# q_id, unit, difficulty, skill_cluster_id, lesson_id
QUESTIONS = [
    ('q1', 'U1', 0.10, 'KC-1', 'L1'),
    ('q2', 'U2', 0.30, 'KC-1', 'L1'),
    ('q3', 'U1', 0.50, 'KC-1', 'L1'),
    ('q4', 'U1', 0.70, 'KC-1', 'L1'),
    ('q5', 'U3', 0.20, 'KC-2', 'L2'),
    ('q6', 'U2', 0.60, 'KC-2', 'L2'),
    ('q7', 'U3', 0.90, 'KC-2', 'L2'),
    ('q8', 'U1', 0.40, 'KC-3', 'L3'),
]


def _pipeline_with_treatments(treatments):
    ds = Data_Service()
    ds.add_student('S_order')
    s = ds.get_student('S_order')
    # permissive plan so every seeded question is a candidate
    s.upsert_treatment('general', 'difficulty_level', '>=', 0)
    for diagnosis_id, attribute, operator, value in treatments:
        s.upsert_treatment(diagnosis_id, attribute, operator, value)
    for q_id, unit, difficulty, cluster, lesson in QUESTIONS:
        ds.add_question(q_id=q_id, skill_cluster_id=cluster, lesson_id=lesson,
                        unit_id=unit, difficulty_level=difficulty, p_g=0.1,
                        options=_options(q_id))
    match = Match_Service(Question_Selection_Service(ContextualBandit(), ds), ds)
    return match


def _ids(result):
    return [item['q'].id for item in result]


def _item(qid, cluster, lesson, difficulty):
    q = SimpleNamespace(id=qid, skill_cluster_id=cluster, lesson_id=lesson)
    return {'q': q, 'difficulty': difficulty, 'unit': None,
            'skill_cluster_id': cluster, 'lesson_id': lesson}


#--- flexibility block/interleave helpers ----------------------------------

def _items():
    return [_item(qid, cluster, lesson, diff)
            for qid, _unit, diff, cluster, lesson in QUESTIONS]


def test_build_blocks_groups_by_skill_cluster():
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(_items())

    assert [[item['q'].id for item in block] for block in blocks] == [
        ['q1', 'q2', 'q3', 'q4'], ['q5', 'q6', 'q7']]
    assert [item['q'].id for item in pool] == ['q8']


def test_build_blocks_lesson_fallback_for_small_clusters():
    # two questions per skill cluster cannot form a block; their shared
    # lesson can
    items = [_item('a', 'KC-A', 'L1', 0.1), _item('b', 'KC-A', 'L1', 0.2),
             _item('c', 'KC-B', 'L1', 0.3), _item('d', 'KC-C', 'L2', 0.4)]
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(items)

    assert [[item['q'].id for item in block] for block in blocks] == [['a', 'b', 'c']]
    assert [item['q'].id for item in pool] == ['d']


def test_build_blocks_under_3_goes_to_random_pool():
    items = [_item('a', 'KC-A', 'L1', 0.1), _item('b', 'KC-B', 'L2', 0.2)]
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(items)

    assert blocks == []
    assert [item['q'].id for item in pool] == ['a', 'b']


def test_interleave_level_0_keeps_blocks_contiguous():
    items = _items()
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(items)
    out = match._interleave_blocks(blocks, pool, 0)

    assert [item['q'].id for item in out] == [
        'q1', 'q2', 'q3', 'q4', 'q5', 'q6', 'q7', 'q8']


def test_interleave_level_1_inserts_one_random_between_blocks():
    items = _items()
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(items)
    out = match._interleave_blocks(blocks, pool, 1)

    assert [item['q'].id for item in out] == [
        'q1', 'q2', 'q3', 'q4', 'q8', 'q5', 'q6', 'q7']


def test_interleave_level_2_inserts_two_between_blocks():
    items = _items()
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(items)
    out = match._interleave_blocks(blocks, pool, 2)

    assert [item['q'].id for item in out] == [
        'q1', 'q2', 'q3', 'q8', 'q4', 'q5', 'q6', 'q7']


def test_interleave_level_3_round_robins_clusters():
    items = _items()
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(items)
    out = match._interleave_blocks(blocks, pool, 3)

    # round robin KC-1, KC-2, KC-3: k1, k2, k3, k1, k2, k1, k2, k1
    assert [item['q'].id for item in out] == [
        'q1', 'q5', 'q8', 'q2', 'q6', 'q3', 'q7', 'q4']


def test_interleave_never_drops_or_duplicates():
    items = _items()
    match = _pipeline_with_treatments([])
    blocks, pool = match._build_flexibility_blocks(items)
    for level in (0, 1, 2, 3):
        out = match._interleave_blocks(
            [list(block) for block in blocks], list(pool), level)
        assert sorted(item['q'].id for item in out) == sorted(q[0] for q in QUESTIONS)


#--- attention_span helpers -------------------------------------------------

def test_attention_span_level_0_is_strict_hardest_first():
    items = _items()
    match = _pipeline_with_treatments([])
    out = match._treat_attention_span(items, [
        {'diagnosis_id': 'attention_span', 'question_attribute': 'interleave_difficult',
         'query_operator': '==', 'value': 0}])

    assert [item['difficulty'] for item in out] == sorted(
        [item['difficulty'] for item in items], reverse=True)


def test_attention_span_creep_moves_hardest_to_end_gradually():
    items = _items()
    match = _pipeline_with_treatments([])
    diffs = lambda rows: [item['difficulty'] for item in rows]

    strict = diffs(match._treat_attention_span(items, [
        {'diagnosis_id': 'attention_span', 'question_attribute': 'interleave_difficult',
         'query_operator': '==', 'value': 0}]))
    creep1 = diffs(match._treat_attention_span(items, [
        {'diagnosis_id': 'attention_span', 'question_attribute': 'interleave_difficult',
         'query_operator': '==', 'value': 1}]))
    creep2 = diffs(match._treat_attention_span(items, [
        {'diagnosis_id': 'attention_span', 'question_attribute': 'interleave_difficult',
         'query_operator': '==', 'value': 2}]))
    creep3 = diffs(match._treat_attention_span(items, [
        {'diagnosis_id': 'attention_span', 'question_attribute': 'interleave_difficult',
         'query_operator': '==', 'value': 3}]))

    # strict: hardest first
    assert strict == sorted(diffs(items), reverse=True)
    # level 1: hardest moved one position later
    assert creep1 == [0.7, 0.9] + sorted((0.1, 0.2, 0.3, 0.4, 0.5, 0.6), reverse=True)
    # level 2: two hardest moved two positions later
    assert creep2 == [0.6, 0.5, 0.9, 0.7] + sorted((0.1, 0.2, 0.3, 0.4), reverse=True)
    # level 3: three hardest moved to the end
    assert creep3 == [0.5, 0.4, 0.3, 0.9, 0.7, 0.6, 0.2, 0.1]


def test_attention_span_applies_creep_within_flexibility_blocks():
    items = _items()
    match = _pipeline_with_treatments([])
    treatments = [
        {'diagnosis_id': 'flexibility', 'question_attribute': 'interleave',
         'query_operator': '==', 'value': 0},
        {'diagnosis_id': 'attention_span', 'question_attribute': 'interleave_difficult',
         'query_operator': '==', 'value': 2},
    ]
    questions, blocks = match._treat_flexibility(items, treatments)
    out = match._treat_attention_span(questions, treatments, blocks)

    # block sequence preserved; creep applies inside each block
    kc1 = [item for item in out if item['skill_cluster_id'] == 'KC-1']
    kc2 = [item for item in out if item['skill_cluster_id'] == 'KC-2']
    assert [item['difficulty'] for item in kc1] == [0.3, 0.1, 0.7, 0.5]
    assert [item['difficulty'] for item in kc2] == [0.2, 0.9, 0.6]
    assert out.index(kc1[0]) < out.index(kc2[0])


#--- full chain (QSS -> query -> bandit -> ordering) ------------------------

def test_no_diagnosis_preserves_bandit_ranking():
    match = _pipeline_with_treatments([])
    result, _, _ = match.set_match('S_order')
    assert sorted(_ids(result)) == sorted(q[0] for q in QUESTIONS)


def test_flexibility_level_0_keeps_blocks_contiguous():
    match = _pipeline_with_treatments([('flexibility', 'interleave', '==', 0)])
    result, _, _ = match.set_match('S_order')

    ids = _ids(result)
    assert len(ids) == len(QUESTIONS)
    #each cluster's positions are contiguous (blocks not interleaved)
    for cluster in ('KC-1', 'KC-2'):
        positions = [i for i, item in enumerate(result)
                      if item['skill_cluster_id'] == cluster]
        assert positions == list(range(positions[0], positions[0] + len(positions)))


def test_attention_span_serves_hardest_first():
    match = _pipeline_with_treatments([('attention_span', 'interleave_difficult', '==', 0)])
    result, _, _ = match.set_match('S_order')

    ids = _ids(result)
    assert ids[0] == 'q7'  # difficulty 0.9 first
    difficulties = [item['difficulty'] for item in result]
    assert difficulties == sorted(difficulties, reverse=True)


def test_stress_no_longer_reorders_questions():
    without_stress = _pipeline_with_treatments([]).set_match('S_order')[0]
    with_stress = _pipeline_with_treatments([('stress', 'stress_ratio', '==', 0)]).set_match('S_order')[0]

    assert sorted(_ids(with_stress)) == sorted(_ids(without_stress))


def test_combined_flexibility_and_attention_span():
    """flexibility applied first (blocks/interleave), attention second
    (each block hardest first)."""
    match = _pipeline_with_treatments([
        ('flexibility', 'interleave', '==', 0),
        ('attention_span', 'interleave_difficult', '==', 0),
    ])
    result, _, _ = match.set_match('S_order')

    ids = _ids(result)
    kc1 = [item for item in result if item['skill_cluster_id'] == 'KC-1']
    kc2 = [item for item in result if item['skill_cluster_id'] == 'KC-2']
    #each block hardest first
    assert [item['difficulty'] for item in kc1] == [0.7, 0.5, 0.3, 0.1]
    assert [item['difficulty'] for item in kc2] == [0.9, 0.6, 0.2]
    #blocks stay contiguous; block order follows the bandit ranking of first appearances
    for cluster in ('KC-1', 'KC-2'):
        positions = [i for i, item in enumerate(result)
                     if item['skill_cluster_id'] == cluster]
        assert positions == list(range(positions[0], positions[0] + len(positions)))


@pytest.mark.parametrize('treatments', [
    [('flexibility', 'interleave', '==', 1)],
    [('flexibility', 'interleave', '==', 2)],
    [('flexibility', 'interleave', '==', 3)],
    [('attention_span', 'interleave_difficult', '==', 1)],
    [('attention_span', 'interleave_difficult', '==', 2)],
    [('attention_span', 'interleave_difficult', '==', 3)],
    [('flexibility', 'interleave', '==', 1),
     ('attention_span', 'interleave_difficult', '==', 1)],
], ids=['flex-1', 'flex-2', 'flex-3', 'att-1', 'att-2', 'att-3', 'flex+att'])
def test_ordering_never_drops_questions(treatments):
    match = _pipeline_with_treatments(treatments)
    result, _, _ = match.set_match('S_order')
    assert sorted(_ids(result)) == sorted(q[0] for q in QUESTIONS)


def _options(q_id):
    """Two answer options, one correct: the selection serves only questions
    it can grade."""
    return [{'option_id': f'{q_id}-A', 'content': 'A', 'is_correct': True},
            {'option_id': f'{q_id}-B', 'content': 'B', 'is_correct': False}]
