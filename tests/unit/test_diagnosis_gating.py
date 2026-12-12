from services.Data_service import Data_Service
from services.behavioral_diagnosis.behavioral_diagnosis_engine import (
    behavioral_diagnosis_engine,
)
from services.storage.memory import InMemoryRepository


def _response(i, date=''):
    return (f'm{i}', date, f'q{i}', 1, False, False, 10.0, 0, 0, 'Correct')


def _engine_with_responses(n):
    ds = Data_Service(repository=InMemoryRepository())
    ds.add_student('S1')
    ds.update_responses('S1', [_response(i) for i in range(n)])
    return ds, behavioral_diagnosis_engine(ds)


def test_no_diagnosis_before_100_responses():
    ds, engine = _engine_with_responses(99)
    assert engine.should_diagnose('S1') is False


def test_first_diagnosis_at_100_responses():
    ds, engine = _engine_with_responses(100)
    assert engine.should_diagnose('S1') is True


def test_force_bypasses_response_gates():
    ds, engine = _engine_with_responses(1)
    assert engine.should_diagnose('S1', force=True) is True


def test_rediagnosis_requires_ten_new_responses():
    ds, engine = _engine_with_responses(100)
    ds.add_diagnosis('S1', ['language'], deltas={'language': -0.1},
                     timestamp='2026-01-01T00:00:00')

    ds.update_responses('S1', [_response(100 + i, '2026-01-02T00:00:00')
                               for i in range(9)])
    assert engine.should_diagnose('S1') is False

    ds.update_responses('S1', [_response(109, '2026-01-02T00:00:01')])
    assert engine.should_diagnose('S1') is True
