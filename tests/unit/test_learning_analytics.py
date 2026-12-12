from unittest.mock import MagicMock

import pytest

from services.Data_service import Data_Service
from services.LearningAnalytics import LearningAnalytics
from services.storage.memory import InMemoryRepository


def _make_analytics():
    ds = Data_Service(repository=InMemoryRepository())
    ds.add_student('S1')
    kt = MagicMock()
    bd = MagicMock()
    bd.diagnose_student.return_value = None
    treatment = MagicMock()
    match = MagicMock()
    analytics = LearningAnalytics(
        ds, kt_engine=kt, bd_engine=bd,
        treatment_service=treatment, match_service=match)
    return analytics, ds, kt, bd, treatment


def _respond(analytics, n=1):
    for i in range(n):
        response = (None, '', f'q{i}', 1, None, False, 30.0, None, 0, None)
        analytics.add_student_response('S1', [response])


def test_calibration_fires_at_window():
    analytics, ds, kt, bd, treatment = _make_analytics()
    _respond(analytics, 10)

    kt.calibrate_priors.assert_called_once_with('S1')


def test_priors_update_after_calibration():
    analytics, ds, kt, bd, treatment = _make_analytics()
    _respond(analytics, 11)

    kt.update_student_priors.assert_called_once()
    assert len(ds.get_student('S1').get_priors_history()) == 1


def test_diagnosis_outcome_drives_treatment_plan():
    analytics, ds, kt, bd, treatment = _make_analytics()
    bd.diagnose_student.side_effect = [None] * 99 + [{'diagnoses': ['language']}]
    _respond(analytics, 100)

    bd.diagnose_student.assert_called_with('S1')
    treatment.set_treatment_plan.assert_called_once_with('S1')


def test_periodic_diagnosis_updates_existing_plan():
    analytics, ds, kt, bd, treatment = _make_analytics()
    student = ds.get_student('S1')
    student.add_diagnosis('language')
    student.add_diagnosis_record('t0', {'language': -0.5}, ['language'])
    bd.diagnose_student.side_effect = [None] * 19 + [{'diagnoses': ['language']}]
    _respond(analytics, 20)

    bd.diagnose_student.assert_called_with('S1')
    treatment.update_treatment_plan.assert_called_once_with('S1')
