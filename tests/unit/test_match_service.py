import pytest

from services.Data_service import Data_Service
from services.question_bandit.MAB import ContextualBandit
from services.question_bandit.Question_Selection_service import Question_Selection_Service
from services.Match_Service import Match_Service


@pytest.fixture
def data_service():
    ds = Data_Service()
    ds.add_student('S1')
    s = ds.get_student('S1')
    # permissive treatment plan so QSS's query matches every seeded question
    s.upsert_treatment('general', 'difficulty_level', '>=', 0)
    # KC-2 forms a block (4 questions); KC-1 cannot (2) so it goes to the random pool
    ds.add_question(q_id='qA', skill_cluster_id='KC-1', unit_id='U1', difficulty_level=0.9, p_g=0.1, options=_options('qA'))
    ds.add_question(q_id='qB', skill_cluster_id='KC-1', unit_id='U2', difficulty_level=0.2, p_g=0.1, options=_options('qB'))
    ds.add_question(q_id='qC', skill_cluster_id='KC-2', unit_id='U1', difficulty_level=0.5, p_g=0.1, options=_options('qC'))
    ds.add_question(q_id='qD', skill_cluster_id='KC-2', unit_id='U2', difficulty_level=0.7, p_g=0.1, options=_options('qD'))
    ds.add_question(q_id='qE', skill_cluster_id='KC-2', unit_id='U1', difficulty_level=0.4, p_g=0.1, options=_options('qE'))
    ds.add_question(q_id='qF', skill_cluster_id='KC-2', unit_id='U2', difficulty_level=0.3, p_g=0.1, options=_options('qF'))
    return ds


def _make_match(ds):
    qss = Question_Selection_Service(ContextualBandit(), ds)
    return Match_Service(qss, ds)


def test_constructor_wires_selection_to_data_service(data_service):
    match = _make_match(data_service)
    assert match.Q_S.data_service is data_service


def test_set_match_returns_question_dicts(data_service):
    match = _make_match(data_service)
    # stub the bandit selection so we control the candidate set
    match.Q_S.Bandit.select = lambda *a, **k: __import__('pandas').DataFrame(
        [{'q_id': qid} for qid in ['qA', 'qB', 'qC', 'qD', 'qE', 'qF']])

    result, _, _ = match.set_match('S1')

    assert isinstance(result, list)
    assert {item['q'].id for item in result} == {'qA', 'qB', 'qC', 'qD', 'qE', 'qF'}
    assert all('difficulty' in item and 'unit' in item for item in result)


def test_set_match_serves_skill_clusters_as_blocks(data_service):
    match = _make_match(data_service)
    match.Q_S.Bandit.select = lambda *a, **k: __import__('pandas').DataFrame(
        [{'q_id': qid} for qid in ['qA', 'qB', 'qC', 'qD', 'qE', 'qF']])
    data_service.get_student('S1').upsert_treatment('flexibility', 'interleave', '==', 0)

    result, _, _ = match.set_match('S1')  # S1 has flexibility

    # KC-2 block (input order) first, then the KC-1 questions in the random pool
    assert [item['q'].id for item in result] == ['qC', 'qD', 'qE', 'qF', 'qA', 'qB']


def test_set_match_attention_span_creep(data_service):
    match = _make_match(data_service)
    match.Q_S.Bandit.select = lambda *a, **k: __import__('pandas').DataFrame(
        [{'q_id': qid} for qid in ['qA', 'qB', 'qC', 'qD', 'qE', 'qF']])
    data_service.get_student('S1').upsert_treatment(
        'attention_span', 'interleave_difficult', '==', 1)

    result, _, _ = match.set_match('S1')  # hardest drifts one later

    assert [item['q'].id for item in result] == ['qD', 'qA', 'qC', 'qE', 'qF', 'qB']


def test_update_computes_rewards_and_calls_bandit(data_service):
    match = _make_match(data_service)
    calls = []
    match.Q_S.update = lambda sc, qc, rw: calls.append((sc, qc, rw))

    match.update('priors_updated', {'student_id': 'S1', 'questions': ['qA'],
                                    'priors_before': {'KC-1': 0.5},
                                    'priors_after': {'KC-1': 0.75}})

    assert len(calls) == 1
    sc, qc, rw = calls[0]
    assert sc['id'] == 'S1'
    # the context is the mastery the question was chosen with (before)
    assert sc['priors'] == {'KC-1': 0.5}
    assert rw == [pytest.approx(0.25)]  # mastery 0.5 -> 0.75 on the question's skill


def test_update_ignores_unknown_student(data_service):
    match = _make_match(data_service)
    called = []
    match.Q_S.update = lambda *a: called.append(a)
    match.update('priors_updated', {'student_id': 'GHOST', 'questions': []})
    assert not called


def test_set_match_returns_generated_post_feedback(data_service):
    class FakePostFeedback:
        enabled = True

        def __init__(self):
            self.calls = []

        def generate(self, student_id, questions, diagnoses=None):
            self.calls.append((student_id, [q.id for q in questions], diagnoses))
            return [{'questionId': questions[0].id, 'pipelineType': 'test'}]

    match = Match_Service(
        Question_Selection_Service(ContextualBandit(), data_service),
        data_service,
        post_feedback=FakePostFeedback(),
    )
    match.Q_S.Bandit.select = lambda *a, **k: __import__('pandas').DataFrame(
        [{'q_id': qid} for qid in ['qA', 'qB']])

    _, _, post_feedback = match.set_match('S1')

    assert post_feedback == [{'questionId': 'qA', 'pipelineType': 'test'}]
    assert match.post_feedback.calls[0][0] == 'S1'
    assert match.post_feedback.calls[0][1] == ['qA', 'qB']


def test_set_group_matches_uses_match_players_and_profile_path(data_service):
    from services.MatchPlayersService import MatchProfile

    class FakeMatchPlayers:
        def __init__(self):
            self.calls = []

        def match_players(self, player_ids, group_size):
            self.calls.append((player_ids, group_size))
            return [MatchProfile(
                player_ids=('S1', 'S2'),
                diagnoses=(),
                deltas={},
                priors={'KC-1': 0.4},
            )]

    players = FakeMatchPlayers()
    match = Match_Service(
        Question_Selection_Service(ContextualBandit(), data_service),
        data_service,
        match_players=players,
    )
    match.Q_S.Bandit.select = lambda *a, **k: __import__('pandas').DataFrame(
        [{'q_id': qid} for qid in ['qA', 'qB']])

    results = match.set_group_matches(['S1', 'S2'], 2)

    assert players.calls == [(['S1', 'S2'], 2)]
    assert len(results) == 1
    assert results[0]['profile'].player_ids == ('S1', 'S2')
    assert [item['q'].id for item in results[0]['questions']] == ['qA', 'qB']


def _options(q_id):
    """Two answer options, one correct: the selection serves only questions
    it can grade."""
    return [{'option_id': f'{q_id}-A', 'content': 'A', 'is_correct': True},
            {'option_id': f'{q_id}-B', 'content': 'B', 'is_correct': False}]
