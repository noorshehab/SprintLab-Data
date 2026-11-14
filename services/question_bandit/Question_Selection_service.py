#mediated by the match service
#takes the treatment plan and generates query that gets the candidate set of questions from the data service
#runs the mab on the candidate questions to find the optimal set for the match
#arranges the optimal set of questions according to the treatment plan
from __future__ import annotations
from services.log_setup import get_logger
from services.question_bandit.MAB import ContextualBandit
from services.question_bandit.context import build_question_context
import pandas as pd

from services.treatment_schema import NON_QUERY_TREATMENT_ATTRIBUTES

log=get_logger('Question_Selection_Service')

class Question_Selection_Service:
    def __init__(self,CB:ContextualBandit,data_service=None)->None:
        self.data_service=data_service
        self.Bandit=CB
        log.info("constructed Question_Selection_Service | bandit=%s data=%s",
                 type(CB).__name__,type(data_service).__name__ if data_service else None)

    def _get_treatments(self, student_id: str) -> list[dict]:
        return self.data_service.get_treatments(student_id) or []

    def _get_diagnoses(self, student_id: str) -> list[str]:
        return self.data_service.get_diagnoses(student_id) or []

    def _get_priors(self, student_id: str) -> dict:
        return self.data_service.get_priors(student_id) or {}

    def get_candidate_questions(self,student_id:str)->dict:
        treatments = self._get_treatments(student_id)
        #unwrap flat treatment rows into query parameters
        parameters=self._unwrap_treatments(treatments, self._get_diagnoses(student_id))
        #send a query request to the match service
        candidates=self.data_service.query(parameters) or {}
        log.info("get_candidate_questions | student_id=%s conditions=%d matches=%d",
                 student_id,len(parameters),len(candidates))
        if not candidates:
            log.warning("no candidate questions matched | student_id=%s conditions=%s",
                        student_id,parameters)
        return candidates

    def _unwrap_treatments(self, treatments: list[dict], diagnoses: list[str]) -> list[dict]:
        diagnosis_set = set(diagnoses)
        conditions = []
        for row in treatments:
            attribute = row.get('question_attribute')
            #ordering-only treatments (interleave, interleave_difficult) are
            #consumed by Match_Service, never sent to the database
            if attribute in NON_QUERY_TREATMENT_ATTRIBUTES:
                continue
            builder = self._query_treatments().get(attribute)
            if builder is None:
                log.warning("no query treatment builder for attribute '%s'; row skipped",
                            attribute)
                continue
            conditions.append(builder(row, diagnosis_set))
        return conditions

    #--- per-diagnosis query treatments ---------------------------------
    def _topic_for(self, row: dict, diagnosis_set: set) -> str:
        diagnosis_id = str(row['diagnosis_id'])
        return 'general' if diagnosis_id in diagnosis_set else diagnosis_id

    def _query_condition(self, row: dict, diagnosis_set: set) -> dict:
        return {
            'Topic': self._topic_for(row, diagnosis_set),
            'Attribute': row['question_attribute'],
            'Operator': row.get('query_operator', '='),
            'Threshold': row.get('value'),
        }

    def _treat_language(self, row: dict, diagnosis_set: set) -> dict:
        return self._query_condition(row, diagnosis_set)

    def _treat_working_memory(self, row: dict, diagnosis_set: set) -> dict:
        return self._query_condition(row, diagnosis_set)

    def _treat_processing_speed(self, row: dict, diagnosis_set: set) -> dict:
        return self._query_condition(row, diagnosis_set)

    def _treat_time_management(self, row: dict, diagnosis_set: set) -> dict:
        return self._query_condition(row, diagnosis_set)

    def _treat_gap_absence(self, row: dict, diagnosis_set: set) -> dict:
        return self._query_condition(row, diagnosis_set)

    def _treat_gap_concept(self, row: dict, diagnosis_set: set) -> dict:
        return self._query_condition(row, diagnosis_set)

    def _treat_difficulty(self, row: dict, diagnosis_set: set) -> dict:
        return self._query_condition(row, diagnosis_set)

    def _query_treatments(self) -> dict:
        return {
            'difficulty_level': self._treat_difficulty,
            'language_level': self._treat_language,
            'cognitive_load': self._treat_working_memory,
            'theoretical_time': self._treat_processing_speed,
            'time_allowed': self._treat_processing_speed,
            'logical_steps': self._treat_processing_speed,
            'time_pressure_flag': self._treat_time_management,
            'bloom_taxonomy_level': self._treat_gap_absence,
            'visual_dependency': self._treat_gap_concept,
        }

    def get_optimal_set(self,student_id:str)->pd.DataFrame:
        candidates=self.get_candidate_questions(student_id)
        if not candidates:
            return pd.DataFrame({'q_id':[],'score':[]})
        student_context={'id':student_id,'priors':self._get_priors(student_id)}
        question_contexts=build_question_context(candidates.values())
        selected=self.Bandit.select(student_context,question_contexts)
        log.info("get_optimal_set | student_id=%s scored=%d selected=%d",
                 student_id,len(question_contexts),len(selected))
        return selected

    def update(self,student_context:dict,question_contexts:pd.DataFrame,rewards:list)->None:
        self.Bandit.update(student_context,question_contexts,rewards)
