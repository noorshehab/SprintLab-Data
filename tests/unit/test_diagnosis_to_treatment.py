"""Responses -> behavioral diagnosis -> treatment band, through the real
engine, Data_Service and Treatment_Service, so the diagnosis rule and the
severity bands can't drift apart again."""
import pytest

from services.Data_service import Data_Service
from services.Treatment_service import Treatment_Service
from services.behavioral_diagnosis.behavioral_diagnosis import DEFAULT_PARAMETERS
from services.behavioral_diagnosis.behavioral_diagnosis_engine import (
    behavioral_diagnosis_engine)
from services.storage.memory import InMemoryRepository
from services.treatment_bands import (
    BAND_MILD, TREATMENT_LEVELS, band_for, diagnostic_cutoff)


def _student_with_responses(errors):
    ds = Data_Service(repository=InMemoryRepository())
    ds.add_student('S1')
    for i in range(len(errors)):
        ds.add_question(q_id=f'q{i}', skill_cluster_id='KC-1', unit_id='U1',
                        difficulty_level=0.5, reasoning_level='Q2',
                        language_level='Q2', cognitive_load=1)
    ds.update_responses('S1', [
        (f'm{i // 10}', '', f'q{i}', 1, bool(err), False, 20.0, 0, 0, None)
        for i, err in enumerate(errors)])
    return ds


def test_short_attention_span_gets_a_stronger_than_mild_treatment():
    # the last three answers of every 10-question match wrong: the error
    # rate starts rising at question 8, well before chance would put it
    ds = _student_with_responses([1 if i % 10 >= 7 else 0 for i in range(100)])
    engine = behavioral_diagnosis_engine(ds)

    result = engine.diagnose_student('S1')

    assert 'attention_span' in result['diagnoses']
    span = result['attention']
    assert span < diagnostic_cutoff(DEFAULT_PARAMETERS['attention_span'])

    plan = Treatment_Service(ds).set_treatment_plan('S1')
    creep = next(row['value'] for row in plan
                 if row['diagnosis_id'] == 'attention_span')
    band = band_for('attention_span', span, DEFAULT_PARAMETERS['attention_span'])
    assert band != BAND_MILD
    assert creep == TREATMENT_LEVELS['attention_span'][band]
    assert creep < TREATMENT_LEVELS['attention_span'][BAND_MILD]


def test_working_memory_is_diagnosed_from_stored_cognitive_load():
    """The engine's frame must expose cognitive_load (from the stored
    cognitive_load_index) or the working-memory metric is always NaN."""
    ds = Data_Service(repository=InMemoryRepository())
    ds.add_student('S1')
    for i in range(100):
        load = 5 if i % 4 == 0 else 1 + i % 3
        ds.add_question(q_id=f'q{i}', skill_cluster_id='KC-1', unit_id='U1',
                        cognitive_load_index=load, reasoning_level='Q2',
                        language_level='Q2')
    ds.update_responses('S1', [
        ('m1', '', f'q{i}', 1, i % 4 == 0, False, 20.0, 0, 0, None)
        for i in range(100)])

    result = behavioral_diagnosis_engine(ds).diagnose_student('S1')

    assert result['working_memory'] == pytest.approx(-1.0)
    assert 'working_memory' in result['diagnoses']


@pytest.mark.parametrize('diagnosis_id', sorted(TREATMENT_LEVELS))
def test_every_diagnosed_delta_scores_some_severity(diagnosis_id):
    """A delta just inside the diagnosis rule must not land at zero severity
    unless it is right at the cutoff: diagnosis and bands agree on which
    side is worse."""
    row = DEFAULT_PARAMETERS[diagnosis_id]
    cutoff = diagnostic_cutoff(row)
    far_inside = cutoff - 3 * row['std']   # every CI rule diagnoses below the cutoff
    assert band_for(diagnosis_id, far_inside, row) == 'severe'
    assert band_for(diagnosis_id, cutoff + row['std'], row) == BAND_MILD
