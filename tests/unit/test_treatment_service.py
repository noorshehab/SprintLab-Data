import pytest

from services.Treatment_service import Treatment_Service

THRESHOLDS = {
    'working_memory': {'mean': 0.0, 'std': 1.0, 'sample_size': 1_000_000, 'test_type': 'ci'},
    'processing_speed': {'mean': 0.0, 'std': 1.0, 'sample_size': 1_000_000, 'test_type': 'ci'},
    'flexibility': {'mean': 0.0, 'std': 1.0, 'sample_size': 1_000_000, 'test_type': 'ci'},
    'attention_span': {'mean': 0.0, 'std': 1.0, 'sample_size': 1_000_000, 'test_type': 'ci'},
}


class FakeDataService:
    """Narrow Data_Service stand-in; persists treatment rows on the student."""

    def __init__(self, student, thresholds=None):
        self.student = student
        self.thresholds = thresholds or THRESHOLDS

    def get_student(self, student_id):
        return self.student

    def get_diagnoses(self, student_id):
        return self.student.get_diagnoses() if self.student else []

    def get_content_gaps(self, student_id):
        return self.student.get_content_gaps() if self.student else {}

    def get_treatments(self, student_id):
        return self.student.get_treatments() if self.student else []

    def clear_treatments(self, student_id):
        if self.student:
            self.student.clear_treatments()

    def create_treatment(self, student_id, diagnosis_id, question_attribute,
                         query_operator, value):
        if self.student:
            self.student.upsert_treatment(
                diagnosis_id, question_attribute, query_operator, value)

    def get_diagnostic_thresholds(self):
        return dict(self.thresholds)

    def get_diagnoses_history(self, student_id, window=2):
        if not self.student:
            return []
        deltas = self.student.get_deltas()
        history = self.student.get_diagnoses_history()
        keys = list(history.keys())[-window:]
        return [
            {'timestamp': k, 'diagnoses': list(history[k]),
             'deltas': dict(deltas.get(k, {}))}
            for k in keys
        ]

    def get_priors_history(self, student_id, window=2):
        if not self.student:
            return {}
        history = self.student.get_priors_history()
        keys = list(history.keys())[-window:]
        return {k: dict(history[k]) for k in keys}


@pytest.fixture
def make_student():
    from services.Entities import student

    def _make(diagnoses=None, content_gaps=None, deltas=None, priors_history=None):
        s = student('S1')
        for d in (diagnoses or []):
            s.add_diagnosis(d)
        if content_gaps:
            s.update_content_gaps(content_gaps)
        for ts, rec in (deltas or {}).items():
            s.add_diagnosis_record(ts, rec, diagnoses or [])
        for ts, rec in (priors_history or {}).items():
            s.add_priors_record(ts, rec)
        return s

    return _make


def _find(rows, diagnosis_id, attribute):
    return next(
        row for row in rows
        if row['diagnosis_id'] == diagnosis_id
        and row['question_attribute'] == attribute
    )


def test_set_treatment_plan_maps_diagnoses_and_gaps(make_student):
    s = make_student(
        diagnoses=['working_memory', 'impulsiveness', 'flexibility'],
        content_gaps={'KC-BIO-01': 'Gap_Absence'},
    )
    svc = Treatment_Service(FakeDataService(s))
    plan = svc.set_treatment_plan('S1')

    assert _find(plan, 'working_memory', 'cognitive_load')['value'] == 2
    assert _find(plan, 'flexibility', 'interleave')['value'] == 0
    assert not any(row['diagnosis_id'] == 'impulsiveness' for row in plan)
    assert _find(plan, 'KC-BIO-01', 'bloom_taxonomy_level')['value'] == [
        'Remember', 'Understand']
    assert s.get_treatments() == plan


def test_set_treatment_plan_empty_for_unknown_student(make_student):
    svc = Treatment_Service(FakeDataService(None))
    assert svc.set_treatment_plan('NOPE') == []


@pytest.mark.parametrize('delta,expected', [(-0.5, 4), (-1.5, 3), (-2.5, 2)])
def test_working_memory_band_sets_cognitive_load(make_student, delta, expected):
    s = make_student(
        diagnoses=['working_memory'],
        deltas={'t1': {'working_memory': delta}},
    )
    svc = Treatment_Service(FakeDataService(s))
    plan = svc.set_treatment_plan('S1')

    assert _find(plan, 'working_memory', 'cognitive_load')['value'] == expected


@pytest.mark.parametrize('delta,expected', [(-0.5, 4), (-1.5, 3), (-2.5, 2)])
def test_processing_speed_band_sets_time_pressure(make_student, delta, expected):
    s = make_student(
        diagnoses=['processing_speed'],
        deltas={'t1': {'processing_speed': delta}},
    )
    svc = Treatment_Service(FakeDataService(s))
    plan = svc.set_treatment_plan('S1')

    assert _find(plan, 'processing_speed', 'time_pressure_index')['value'] == expected
    assert not any(
        row['diagnosis_id'] == 'processing_speed'
        and row['question_attribute'] in ('theoretical_time', 'logical_steps')
        for row in plan)


@pytest.mark.parametrize('delta,expected', [(-0.5, 3), (-1.5, 2), (-2.5, 0)])
def test_flexibility_band_sets_interleave(make_student, delta, expected):
    s = make_student(
        diagnoses=['flexibility'],
        deltas={'t1': {'flexibility': delta}},
    )
    svc = Treatment_Service(FakeDataService(s))
    plan = svc.set_treatment_plan('S1')

    assert _find(plan, 'flexibility', 'interleave')['value'] == expected


@pytest.mark.parametrize('delta,expected', [(-0.5, 3), (-1.5, 2), (-2.5, 0)])
def test_attention_band_sets_creep(make_student, delta, expected):
    s = make_student(
        diagnoses=['attention_span'],
        deltas={'t1': {'attention': delta}},
    )
    svc = Treatment_Service(FakeDataService(s))
    plan = svc.set_treatment_plan('S1')

    assert _find(plan, 'attention_span', 'interleave_difficult')['value'] == expected


def test_update_recomputes_band_in_both_directions(make_student):
    s = make_student(
        diagnoses=['working_memory'],
        deltas={'t1': {'working_memory': -0.5}},
    )
    svc = Treatment_Service(FakeDataService(s))
    assert _find(svc.set_treatment_plan('S1'),
                 'working_memory', 'cognitive_load')['value'] == 4

    s.add_diagnosis_record('t2', {'working_memory': -2.5}, ['working_memory'])
    updated = svc.update_treatment_plan('S1')

    assert _find(updated, 'working_memory', 'cognitive_load')['value'] == 2


def test_update_removes_legacy_processing_speed_rows(make_student):
    s = make_student(
        diagnoses=['processing_speed'],
        deltas={'t1': {'processing_speed': -2.5}},
    )
    s.upsert_treatment('processing_speed', 'theoretical_time', '<=', 180)
    s.upsert_treatment('processing_speed', 'logical_steps', '<=', 2)
    svc = Treatment_Service(FakeDataService(s))
    updated = svc.update_treatment_plan('S1')

    assert _find(updated, 'processing_speed', 'time_pressure_index')['value'] == 2
    assert not any(
        row['question_attribute'] in ('theoretical_time', 'logical_steps')
        for row in updated)


def test_update_specific_gap_scaled_by_prior_improvement(make_student):
    s = make_student(
        content_gaps={'KC-BIO-01': 'Gap_Absence'},
        deltas={},
        priors_history={
            't1': {'KC-BIO-01': 0.5},
            't2': {'KC-BIO-01': 1.0},
        },
    )
    svc = Treatment_Service(FakeDataService(s))
    svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    gap = _find(updated, 'KC-BIO-01', 'bloom_taxonomy_level')
    assert gap['value'] == ['Remember', 'Understand']


def test_no_history_uses_severe_band_and_stays_stable(make_student):
    s = make_student(diagnoses=['working_memory'])
    svc = Treatment_Service(FakeDataService(s))
    base = svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    assert _find(base, 'working_memory', 'cognitive_load')['value'] == 2
    assert updated == base


def test_update_without_existing_treatments_is_empty(make_student):
    s = make_student(diagnoses=['working_memory'])
    svc = Treatment_Service(FakeDataService(s))

    assert svc.update_treatment_plan('S1') == []


def test_build_plan_for_profile_uses_collective_values(make_student):
    from services.MatchPlayersService import MatchProfile

    profile = MatchProfile(
        player_ids=('A', 'B'),
        diagnoses=('working_memory', 'flexibility'),
        deltas={'working_memory': -2.5, 'flexibility': -0.5},
        priors={'KC-1': 0.4, 'KC-2': 0.6},
        content_gaps={'KC-BIO-01': 'Gap_Absence'},
    )
    svc = Treatment_Service(FakeDataService(None))
    plan = svc.build_plan_for_profile(profile)

    assert _find(plan, 'working_memory', 'cognitive_load')['value'] == 2
    assert _find(plan, 'flexibility', 'interleave')['value'] == 3
    assert _find(plan, 'KC-BIO-01', 'bloom_taxonomy_level')['value'] == [
        'Remember', 'Understand']
