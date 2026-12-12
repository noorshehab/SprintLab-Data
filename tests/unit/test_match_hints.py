"""Per-question pre-hint placement and the static stress post-feedback."""
from types import SimpleNamespace

import pandas as pd
import pytest

from server import dto
from services.Data_service import Data_Service
from services.Entities import PreHint
from services.Match_Service import (
    Match_Service, STRESS_POST_HINT_ID, STRESS_POST_HINT_TEXT)
from services.question_bandit.MAB import ContextualBandit
from services.question_bandit.Question_Selection_service import Question_Selection_Service
from services.storage.scripts import seed_pre_hints


class _NoPostFeedback:
    enabled = False

    def generate(self, *args, **kwargs):
        return []


def _hint(hint_id, diagnosis, hint_type=None):
    return PreHint(hint_id, f'text for {hint_id}', diagnosis, hint_type or diagnosis)


def _item(qid, block=None, **attrs):
    options = attrs.pop('options', [])
    q = SimpleNamespace(id=qid, options=options, **attrs)
    return {'q': q, 'difficulty': 1, 'unit': 'U1', 'block': block}


@pytest.fixture
def match():
    ds = Data_Service()
    return Match_Service(SimpleNamespace(), ds, post_feedback=_NoPostFeedback(),
                         match_players=SimpleNamespace())


ALL_HINTS = [
    _hint('pre_flexibility', 'flexibility'),
    _hint('pre_language', 'language'),
    _hint('pre_working_memory', 'working_memory'),
    _hint('pre_impulsiveness', 'impulsiveness'),
]


def test_flexibility_hint_on_first_question_of_each_new_block(match):
    a1, a2, b1, b2, pool = (_item('a1'), _item('a2'), _item('b1'),
                            _item('b2'), _item('p1'))
    blocks = [[a1, a2], [b1, b2]]
    questions = [a1, a2, b1, b2, pool]

    match._place_pre_hints(questions, ['flexibility'], ALL_HINTS, blocks)

    assert [q['pre_hint_ids'] for q in questions] == [
        [], [], ['pre_flexibility'], [], ['pre_flexibility']]


def test_flexibility_hint_needs_blocks(match):
    questions = [_item('a'), _item('b')]
    match._place_pre_hints(questions, ['flexibility'], ALL_HINTS, [])
    assert all(q['pre_hint_ids'] == [] for q in questions)


def test_language_working_memory_and_impulse_hints_follow_question_attributes(match):
    plain = _item('plain', language_challenging=0, cognitive_load=1)
    wordy = _item('wordy', language_challenging=1, cognitive_load=1)
    heavy = _item('heavy', language_challenging=0, cognitive_load=4)
    trap = _item('trap', cognitive_load=2, options=[
        SimpleNamespace(distractor_impulsive=False),
        SimpleNamespace(distractor_impulsive=True)])
    questions = [plain, wordy, heavy, trap]

    match._place_pre_hints(
        questions, ['language', 'working_memory', 'impulsiveness'], ALL_HINTS)

    assert [q['pre_hint_ids'] for q in questions] == [
        [], ['pre_language'], ['pre_working_memory'], ['pre_impulsiveness']]


def test_hints_only_for_present_diagnoses(match):
    wordy = _item('wordy', language_challenging=True, cognitive_load=5)
    match._place_pre_hints([wordy], ['language'], ALL_HINTS)
    assert wordy['pre_hint_ids'] == ['pre_language']


def test_stress_post_hint_static_text(match):
    hints = match._static_post_hints(['stress'])
    assert len(hints) == 1
    assert hints[0]['hintId'] == STRESS_POST_HINT_ID
    assert hints[0]['text'] == STRESS_POST_HINT_TEXT == "Keep going, You're still in this"
    assert hints[0]['trigger'] == 'incorrect'
    assert match._static_post_hints(['working_memory']) == []


def test_stress_post_hint_uses_seeded_text_and_stays_out_of_pre_hints(match):
    match.D_S.add_pre_hint(_hint('post_stress', 'stress', 'post_stress'))
    match.D_S.get_pre_hint('post_stress').hint_text = 'seeded'
    match.D_S.add_pre_hint(_hint('pre_language', 'language'))

    assert [h.hint_id for h in match._pre_hints(['stress', 'language'])] == ['pre_language']
    assert match._static_post_hints(['stress'])[0]['hintId'] == 'post_stress'


def test_set_match_wires_per_question_hints_and_stress_feedback():
    ds = Data_Service()
    ds.add_student('S1')
    student = ds.get_student('S1')
    student.upsert_treatment('general', 'difficulty_level', '>=', 0)
    student.upsert_treatment('flexibility', 'interleave', '==', 0)
    for qid, cluster in [('qA', 'KC-1'), ('qB', 'KC-1'), ('qC', 'KC-1'),
                         ('qD', 'KC-2'), ('qE', 'KC-2'), ('qF', 'KC-2')]:
        ds.add_question(q_id=qid, skill_cluster_id=cluster, unit_id='U1',
                        difficulty_level=0.5, p_g=0.1, options=_options(qid))
    ds.add_diagnosis('S1', ['flexibility', 'stress'])
    for hint in ALL_HINTS:
        ds.add_pre_hint(hint)
    ds.add_pre_hint(_hint('post_stress', 'stress', 'post_stress'))

    qss = Question_Selection_Service(ContextualBandit(), ds)
    match = Match_Service(qss, ds, post_feedback=_NoPostFeedback())
    match.Q_S.Bandit.select = lambda *a, **k: pd.DataFrame(
        [{'q_id': qid} for qid in ['qA', 'qB', 'qC', 'qD', 'qE', 'qF']])

    questions, pre_hints, post_hints = match.set_match('S1')

    assert set(ds.get_diagnoses('S1')) >= {'flexibility', 'stress'}
    assert [h.hint_id for h in pre_hints] == ['pre_flexibility']
    assert [item['pre_hint_ids'] for item in questions] == [
        [], [], [], ['pre_flexibility'], [], []]
    assert [h['hintId'] for h in post_hints] == ['post_stress']

    serialized = dto.match_questions_dto(questions)
    assert serialized[3]['preHintIds'] == ['pre_flexibility']
    assert serialized[0]['preHintIds'] == []


def test_seed_covers_stress_post_hint():
    stress = [h for h in seed_pre_hints.PRE_HINTS if h['diagnosis'] == 'stress']
    assert stress == [{
        'hint_id': 'post_stress',
        'hint_text': "Keep going, You're still in this",
        'diagnosis': 'stress',
        'hint_type': 'post_stress',
    }]


def test_threshold_seed_skips_unchanged_current_row():
    from services.storage.scripts import seed_diagnostic_thresholds as seed
    values = seed._row_values('stress', {'threshold': 2.0, 'test_type': 'threshold'})
    current = [{'Mean': None, 'Std': None, 'SampleSize': None,
                'Threshold': 2.0, 'TestType': 'threshold'}]
    assert seed._matches_current(current, values)
    assert not seed._matches_current([{**current[0], 'Threshold': 3.0}], values)
    assert not seed._matches_current([], values)


def _options(q_id):
    """Two answer options, one correct: the selection serves only questions
    it can grade."""
    return [{'option_id': f'{q_id}-A', 'content': 'A', 'is_correct': True},
            {'option_id': f'{q_id}-B', 'content': 'B', 'is_correct': False}]
