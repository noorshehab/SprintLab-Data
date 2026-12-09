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
        self._load_bandit_stats()
        log.info("constructed Question_Selection_Service | bandit=%s data=%s",
                 type(CB).__name__,type(data_service).__name__ if data_service else None)

    def _load_bandit_stats(self) -> None:
        loader = getattr(self.data_service, 'get_bandit_stats', None)
        if not callable(loader):
            return
        try:
            self.Bandit.load_stats(loader())
        except Exception as exc:
            log.warning("failed to load bandit statistics | error=%s", exc)

    def _persist_bandit_stats(self) -> None:
        saver = getattr(self.data_service, 'upsert_bandit_stats', None)
        if not callable(saver):
            return
        try:
            saver(self.Bandit.export_stats())
        except Exception as exc:
            log.warning("failed to persist bandit statistics | error=%s", exc)

    def _get_treatments(self, student_id: str) -> list[dict]:
        return self.data_service.get_treatments(student_id) or []

    def _get_diagnoses(self, student_id: str) -> list[str]:
        return self.data_service.get_diagnoses(student_id) or []

    def _get_priors(self, student_id: str) -> dict:
        return self.data_service.get_priors(student_id) or {}

    def get_candidate_questions(self,student_id:str)->dict:
        return self._candidate_questions(
            self._get_treatments(student_id),
            self._get_diagnoses(student_id),
            student_id,
        )

    def get_candidate_questions_for_profile(self, profile, treatments: list[dict]) -> dict:
        return self._candidate_questions(
            treatments, list(profile.diagnoses), self._profile_key(profile))

    def _candidate_questions(self, treatments, diagnoses, context_id: str) -> dict:
        parameters=self._unwrap_treatments(treatments, diagnoses)
        candidates=self.data_service.query(parameters) or {}
        log.info("get_candidate_questions | context=%s conditions=%d matches=%d",
                 context_id,len(parameters),len(candidates))
        if not candidates:
            log.warning("no candidate questions matched | context=%s conditions=%s",
                        context_id,parameters)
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
        return self._rank_candidates(
            self.get_candidate_questions(student_id),
            self._get_priors(student_id),
            student_id,
        )

    def get_optimal_set_for_profile(self, profile, treatments: list[dict]) -> pd.DataFrame:
        candidates = self.get_candidate_questions_for_profile(profile, treatments)
        return self._rank_candidates(
            candidates,
            dict(profile.priors),
            self._profile_key(profile),
        )

    @staticmethod
    def _profile_key(profile) -> str:
        return 'group:' + ','.join(sorted(profile.player_ids))

    def _rank_candidates(self, candidates: dict, priors: dict, context_id: str) -> pd.DataFrame:
        if not candidates:
            return pd.DataFrame({'q_id':[],'score':[]})
        student_context={'id':context_id,'priors':priors}
        question_contexts=build_question_context(candidates.values())
        selected=self.Bandit.select(student_context,question_contexts)
        log.info("get_optimal_set | context=%s scored=%d selected=%d",
                 context_id,len(question_contexts),len(selected))
        return selected

    def update(self,student_context:dict,question_contexts:pd.DataFrame,rewards:list)->None:
        self.Bandit.update(student_context,question_contexts,rewards)
        self._persist_bandit_stats()
