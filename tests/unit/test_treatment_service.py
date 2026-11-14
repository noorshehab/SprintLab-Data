import pytest

from services.Treatment_service import Treatment_Service


class FakeDataService:
    """Narrow Data_Service stand-in; persists treatment rows on the student."""

    def __init__(self, student):
        self.student = student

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
        diagnoses=['working_memory', 'impulsiveness', 'flexibility'],  # impulsiveness has no mapping
        content_gaps={'KC-BIO-01': 'Gap_Absence'},
    )
    svc = Treatment_Service(FakeDataService(s))
    plan = svc.set_treatment_plan('S1')

    assert any(row['diagnosis_id'] == 'working_memory' for row in plan)
    # ordering-only treatments are stored as rows too
    assert _find(plan, 'flexibility', 'interleave')['value'] == 0
    assert not any(row['diagnosis_id'] == 'impulsiveness' for row in plan)
    assert _find(plan, 'KC-BIO-01', 'bloom_taxonomy_level')['value'] == [
        'Remember', 'Understand']
    assert s.get_treatments() == plan


def test_set_treatment_plan_empty_for_unknown_student(make_student):
    svc = Treatment_Service(FakeDataService(None))
    assert svc.set_treatment_plan('NOPE') == []


def test_update_processing_speed_escalates_time_and_steps(make_student):
    # processing_speed delta improved 50%: 3.0 -> 1.5 => raise both ceilings
    s = make_student(
        diagnoses=['processing_speed'],
        deltas={
            't1': {'processing_speed': 3.0},
            't2': {'processing_speed': 1.5},
        },
    )
    svc = Treatment_Service(FakeDataService(s))
    svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    assert _find(updated, 'processing_speed', 'theoretical_time')['value'] == 180 + 180
    assert _find(updated, 'processing_speed', 'logical_steps')['value'] == 2 + 6


def test_update_working_memory_escalates_cognitive_load(make_student):
    # working_memory delta -0.5 -> -0.25 is 50% improvement -> load ceiling raised
    s = make_student(
        diagnoses=['working_memory'],
        deltas={
            't1': {'working_memory': -0.5},
            't2': {'working_memory': -0.25},
        },
    )
    svc = Treatment_Service(FakeDataService(s))
    svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    assert _find(updated, 'working_memory', 'cognitive_load')['value'] == 4


def test_update_specific_gap_scaled_by_prior_improvement(make_student):
    # prior on KC-BIO-01 went 0.5 -> 1.0 => +100% improvement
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


def test_no_history_leaves_params_unscaled(make_student):
    s = make_student(diagnoses=['working_memory'])
    svc = Treatment_Service(FakeDataService(s))
    base = svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    assert updated == base


def test_update_flexibility_escalates_interleave_level(make_student):
    # flexibility delta -0.5 -> -0.25 is 50% improvement -> level 3
    s = make_student(
        diagnoses=['flexibility'],
        deltas={
            't1': {'flexibility': -0.50},
            't2': {'flexibility': -0.25},
        },
    )
    svc = Treatment_Service(FakeDataService(s))
    svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    assert _find(updated, 'flexibility', 'interleave')['value'] == 3


def test_update_attention_span_escalates_creep_level(make_student):
    # attention delta -0.5 -> -0.25 is 50% improvement -> level 3
    s = make_student(
        diagnoses=['attention_span'],
        deltas={
            't1': {'attention': -0.50},
            't2': {'attention': -0.25},
        },
    )
    svc = Treatment_Service(FakeDataService(s))
    svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    assert _find(updated, 'attention_span', 'interleave_difficult')['value'] == 3


def test_update_ordering_levels_do_not_go_down(make_student):
    # positive (worse) delta would scale numeric params up only if metrics improve;
    # levels must not fall even with a negative pct
    s = make_student(
        diagnoses=['flexibility', 'attention_span'],
        deltas={
            't1': {'flexibility': -0.50, 'attention': -0.50},
            't2': {'flexibility': -0.25, 'attention': -0.25},
        },
    )
    svc = Treatment_Service(FakeDataService(s))
    svc.set_treatment_plan('S1')
    updated = svc.update_treatment_plan('S1')

    assert _find(updated, 'flexibility', 'interleave')['value'] >= 3
    assert _find(updated, 'attention_span', 'interleave_difficult')['value'] >= 3
