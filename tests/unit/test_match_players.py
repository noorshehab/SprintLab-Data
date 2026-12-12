import pytest

from services.MatchPlayersService import (
    MatchPlayersService,
    PlayerSnapshot,
)


class FakeDataService:
    def __init__(self, players):
        self.players = players

    def get_student(self, student_id):
        return self.players.get(student_id)

    def get_diagnoses(self, student_id):
        return self.players.get(student_id, {}).get('diagnoses', [])

    def get_priors(self, student_id):
        return self.players.get(student_id, {}).get('priors', {})

    def get_content_gaps(self, student_id):
        return self.players.get(student_id, {}).get('content_gaps', {})

    def get_diagnoses_history(self, student_id, window=1):
        deltas = self.players.get(student_id, {}).get('deltas')
        return [{'deltas': deltas}] if deltas is not None else []


def _service(players):
    return MatchPlayersService(FakeDataService(players))


def test_load_players_dedupes_and_skips_unknown():
    svc = _service({
        'A': {
            'diagnoses': ['working_memory'],
            'deltas': {'working_memory': -1.5},
            'priors': {'KC-1': 0.3},
            'content_gaps': {'KC-9': 'Gap_Absence'},
        },
    })

    loaded = svc.load_players(['A', 'A', 'GHOST'])

    assert [snapshot.student_id for snapshot in loaded] == ['A']
    assert loaded[0].deltas == {'working_memory': -1.5}
    assert loaded[0].priors == {'KC-1': 0.3}
    assert loaded[0].content_gaps == {'KC-9': 'Gap_Absence'}


def test_match_players_groups_nearest_players():
    svc = _service({
        'A': {'deltas': {'reasoning': 0.0}},
        'B': {'deltas': {'reasoning': 0.1}},
        'C': {'deltas': {'reasoning': 10.0}},
        'D': {'deltas': {'reasoning': 10.1}},
    })

    groups = svc.match_players(['A', 'B', 'C', 'D'], 2)

    assert len(groups) == 2
    assert {frozenset(group.player_ids) for group in groups} == {
        frozenset(('A', 'B')),
        frozenset(('C', 'D')),
    }


def test_match_players_allows_partial_final_group():
    svc = _service({
        'A': {'deltas': {'reasoning': 0.0}},
        'B': {'deltas': {'reasoning': 0.1}},
        'C': {'deltas': {'reasoning': 10.0}},
    })

    groups = svc.match_players(['A', 'B', 'C'], 2)

    assert len(groups) == 2
    assert sum(len(group.player_ids) for group in groups) == 3
    assert [len(group.player_ids) for group in groups] == [2, 1]


def test_match_players_returns_empty_for_no_players_and_rejects_zero_group():
    svc = _service({})

    assert svc.match_players([], 2) == []
    with pytest.raises(ValueError):
        svc.match_players(['A'], 0)


def test_aggregate_profile_unions_diagnoses_and_means_values():
    svc = _service({})
    group = [
        PlayerSnapshot(
            student_id='A',
            diagnoses=('working_memory', 'flexibility'),
            deltas={'working_memory': -1.0, 'reasoning': 0.1},
            priors={'KC-1': 0.2, 'KC-2': 0.4},
            content_gaps={'KC-3': 'Gap_Absence'},
        ),
        PlayerSnapshot(
            student_id='B',
            diagnoses=('attention_span', 'working_memory'),
            deltas={'working_memory': -2.0, 'attention': 3.0},
            priors={'KC-1': 0.4, 'KC-3': 0.6},
            content_gaps={'KC-3': 'Gap_Concept', 'KC-4': 'Gap_Absence'},
        ),
    ]

    profile = svc.aggregate_profile(group)

    assert profile.player_ids == ('A', 'B')
    assert profile.diagnoses == ('working_memory', 'flexibility', 'attention_span')
    assert profile.deltas == {
        'working_memory': -1.5, 'reasoning': 0.1, 'attention': 3.0}
    assert profile.priors == {'KC-1': 0.3, 'KC-2': 0.4, 'KC-3': 0.6}
    assert profile.content_gaps == {
        'KC-3': 'Gap_Absence', 'KC-4': 'Gap_Absence'}


def test_match_players_handles_missing_deltas_and_zero_variance():
    svc = _service({
        'A': {'deltas': {}},
        'B': {'deltas': {'reasoning': 0.0}},
        'C': {'deltas': {'reasoning': 0.0}},
    })

    groups = svc.match_players(['A', 'B', 'C'], 2)

    assert len(groups) == 2
    assert sum(len(group.player_ids) for group in groups) == 3
