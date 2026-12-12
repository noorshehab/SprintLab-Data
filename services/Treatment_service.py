#is mediated by the Diagnosis service takes the diagnoses and priors and constructs the treatment plan and appends it to the student
#every diagnosis window it updates the treatment parameters according to the new deltas
from __future__ import annotations
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from typing import Any
from services.log_setup import get_logger
from services.behavioral_diagnosis.behavioral_diagnosis import DEFAULT_PARAMETERS
from services.treatment_schema import (
    INTERLEAVE_ATTRIBUTE, ATTENTION_CREEP_ATTRIBUTE, NON_QUERY_TREATMENT_ATTRIBUTES)
from services.treatment_bands import (
    BANDED_DIAGNOSES, BAND_SEVERE, TREATMENT_ATTRIBUTES, band_for, treatment_value)

log=get_logger('Treatment_Service')

class Treatment_Service:
    def __init__(self, data_service=None)->None:
       self.data_service = data_service
       self.initial_treatment_map: dict[str, list[tuple[str, str, Any]]] = {
            #'language': [('language_level', '==', 'Q1')],
            'working_memory': [('cognitive_load', '<=', 2)],
            #'processing_speed': [('time_pressure_flag', '==', False)],
            'Gap_Absence': [('bloom_taxonomy_level', 'in', ['Remember', 'Understand'])],
            #'Gap_Concept': [('visual_dependency', '==', True)],
            'attention_span': [(ATTENTION_CREEP_ATTRIBUTE, '==', 0)],
            'flexibility': [(INTERLEAVE_ATTRIBUTE, '==', 0)],
            'processing_speed': [('time_pressure_index', '<=', 2)],
        }

    def _request(self, request_type: str, student_id: str, default=None, **extra):
        if self.data_service is None:
            return default
        thresholds = getattr(self.data_service, 'get_diagnostic_thresholds', None)
        getters = {
            'get_student': self.data_service.get_student,
            'get_diagnoses': self.data_service.get_diagnoses,
            'get_content_gaps': self.data_service.get_content_gaps,
            'get_treatments': self.data_service.get_treatments,
            'get_diagnostic_thresholds': lambda sid: thresholds() if thresholds else {},
            'get_diagnoses_history': lambda sid: self.data_service.get_diagnoses_history(
                sid, extra.get('window', 2)),
            'get_priors_history': lambda sid: self.data_service.get_priors_history(
                sid, extra.get('window', 2)),
        }
        getter = getters.get(request_type)
        value = getter(student_id) if getter else None
        return default if value is None else value

    def create_treatment(self, student_id: str, diagnosis_id: str,
                         question_attribute: str, query_operator: str,
                         value: Any) -> None:
        self.data_service.create_treatment(
            student_id, diagnosis_id, question_attribute, query_operator, value)

    def _persist_rows(self, student_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.data_service.clear_treatments(student_id)
        for row in rows:
            self.create_treatment(
                student_id,
                row['diagnosis_id'],
                row['question_attribute'],
                row['query_operator'],
                row['value'],
            )
        return rows

    def _latest_deltas(self, student_id: str) -> dict[str, Any]:
        history = self._request(
            'get_diagnoses_history', student_id, default=[], window=1) or []
        if not history:
            return {}
        latest = history[-1] if isinstance(history, list) else {}
        return latest.get('deltas') or {}

    def _thresholds(self) -> dict[str, dict[str, Any]]:
        loaded = self._request(
            'get_diagnostic_thresholds', '', default={}) or {}
        return {**DEFAULT_PARAMETERS, **loaded}

    def _build_plan(self, student_id: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
        diagnoses = self._request('get_diagnoses', student_id, default=[]) or []
        content_gaps = self._request(
            'get_content_gaps', student_id, default={}) or {}
        deltas = self._latest_deltas(student_id)
        return self._plan_rows(diagnoses, content_gaps, deltas, self._thresholds())

    def build_plan_for_profile(self, profile) -> list[dict[str, Any]]:
        rows, bands = self._plan_rows(
            list(profile.diagnoses),
            dict(profile.content_gaps),
            dict(profile.deltas),
            self._thresholds(),
        )
        log.info("build_plan_for_profile | players=%s rows=%d bands=%s",
                 list(profile.player_ids), len(rows), bands)
        return rows

    def _plan_rows(self, diagnoses, content_gaps, deltas,
                   thresholds) -> tuple[list[dict[str, Any]], dict[str, str]]:
        rows_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        bands: dict[str, str] = {}

        for diagnosis in diagnoses:
            if diagnosis in BANDED_DIAGNOSES:
                threshold = thresholds.get(diagnosis)
                band = band_for(diagnosis, deltas.get(self._delta_key(diagnosis)), threshold)
                band = band or BAND_SEVERE
                bands[diagnosis] = band
                level = treatment_value(diagnosis, band)
                attribute = TREATMENT_ATTRIBUTES[diagnosis]
                operator = '==' if attribute in NON_QUERY_TREATMENT_ATTRIBUTES else '<='
                rows_by_key[(diagnosis, attribute)] = {
                    'diagnosis_id': diagnosis,
                    'question_attribute': attribute,
                    'query_operator': operator,
                    'value': level,
                }
                continue

            for attr, op, value in self.initial_treatment_map.get(diagnosis, []):
                rows_by_key[(diagnosis, attr)] = {
                    'diagnosis_id': diagnosis,
                    'question_attribute': attr,
                    'query_operator': op,
                    'value': value,
                }

        for skill_id, gap_type in content_gaps.items():
            diagnosis_id = str(skill_id)
            for attr, op, value in self.initial_treatment_map.get(gap_type, []):
                rows_by_key[(diagnosis_id, attr)] = {
                    'diagnosis_id': diagnosis_id,
                    'question_attribute': attr,
                    'query_operator': op,
                    'value': value,
                }

        return list(rows_by_key.values()), bands

    @staticmethod
    def _delta_key(diagnosis_id: str) -> str:
        return 'attention' if diagnosis_id == 'attention_span' else diagnosis_id

    def set_treatment_plan(self,student_id:str)->list[dict[str, Any]]:
        student=self._request('get_student', student_id)
        if not student:
            return []
        rows, bands = self._build_plan(student_id)
        self._persist_rows(student_id, rows)
        log.info("set_treatment_plan | student_id=%s rows=%d bands=%s",
                 student_id, len(rows), bands)
        return rows

    def update_treatment_plan(self,student_id:str)->list[dict[str, Any]]:
        student=self._request('get_student', student_id)
        if not student:
            return []

        existing = self._request('get_treatments', student_id, default=[]) or []
        if not existing:
            return []

        rows, bands = self._build_plan(student_id)
        self._persist_rows(student_id, rows)
        log.info("update_treatment_plan | student_id=%s rows=%d bands=%s",
                 student_id, len(rows), bands)
        return rows
