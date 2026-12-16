"""Data_Service - thin facade over a DataRepository.

Owns the public surface every service already codes against; storage
mechanics live in the injected repository (default: InMemoryRepository,
or SqlAlchemyRepository when STORAGE_MODE=mysql).

Singleton pattern retained for the process-wide instance.
"""
from __future__ import annotations
import sys
import os
import pandas as pd
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from services.analytics_mode import active_diagnoses, active_treatments
from services.log_setup import get_logger
from services.Entities import Question, SkillCluster, Student, PreHint, PostHint, Unit, Lesson, LearningObjective
from services.Interfaces import SigletonMeta
from services.storage.base import DataRepository
from services.storage.memory import InMemoryRepository
from services.storage.mysql_repo import SqlAlchemyRepository
from services.question_processing.question_processing_service import question_processing_service
import os
from dotenv import load_dotenv

load_dotenv()

log = get_logger('Data_Service')


class Data_Service(metaclass=SigletonMeta):

    def __init__(self, repository: DataRepository | None = None) -> None:
        if repository:
            self.repository = repository
        else:
            mode = os.getenv('STORAGE_MODE', 'memory').lower()
            if mode == 'mysql':
                self.repository = SqlAlchemyRepository()
            else:
                self.repository = InMemoryRepository()
        
        from services.catalog.config import configured_store
        self.repository = configured_store(self.repository)

        log.info("constructed Data_Service (singleton, repo=%s) | students=%d questions=%d skills=%d",
                 type(self.repository).__name__,
                 len(self.repository.list_students()),
                 len(self.repository.list_questions()),
                 0)

    #--- students -------------------------------------------------------
    def add_student(self, student_id: str) -> None:
        self.repository.add_student(student_id)

    def get_student(self, student_id: str) -> Student | None:
        return self.repository.get_student(student_id)

    def list_students(self) -> list[Student]:
        return self.repository.list_students()

        
    #--- questions ------------------------------------------------------
    def add_question(self, **kwargs) -> None:
        q_id = kwargs.get('q_id')
        if q_id:
            existing = self.repository.get_question(q_id)
            if existing and existing[0] is not None:
                # Duplicate question: repository insertion is a no-op and we
                # must not overwrite the existing derived attributes.
                self.repository.add_question(**kwargs)
                return

        # 1. Add to repository
        self.repository.add_question(**kwargs)
        if not q_id:
            return

        # 2. Track which attributes were explicitly provided
        explicit_attrs = set(kwargs.keys())
        attrs = kwargs.get('attrs')
        if isinstance(attrs, dict):
            explicit_attrs |= set(attrs.keys())

        # 3. Immediately derive attributes and probabilities
        stored = self.repository.get_question(q_id)
        q = stored[0] if stored else None
        if q and q.question_text:
            try:
                # Build a minimal metadata frame for the single question.
                # DB-backed attributes are read from the hydrated entity; context
                # fields that are not stored on QuestionContent come from the
                # original request.
                metadata = {
                    'question_id': [q.id],
                    'question_text': [q.question_text],
                    'Question_Language': [getattr(q, 'language', None) or 'en'],
                    'variables_count': [getattr(q, 'variables_count', 0) or 0],
                    'logical_steps': [getattr(q, 'logical_steps', 0) or 0],
                    'theoretical_time': [getattr(q, 'theoretical_time', None)],
                    'bloom_taxonomy_level': [getattr(q, 'bloom_taxonomy_level', None)],
                    'subject': [kwargs.get('subject') or getattr(q, 'subject', None)],
                    'grade_band': [
                        kwargs.get('grade_band')
                        or kwargs.get('grade')
                        or getattr(q, 'grade_band', None)
                    ],
                    'curriculum': [kwargs.get('curriculum')],
                    'unit_id': [kwargs.get('unit_id') or getattr(q, 'unit_id', None)],
                    'skill_cluster_id': [
                        kwargs.get('skill_cluster_id')
                        or getattr(q, 'skill_cluster_id', None)
                    ],
                }

                df = pd.DataFrame(metadata)
                qp = question_processing_service()
                enriched = qp.derive_question_attributes(df)

                # Extract derived values for this question, but only overwrite
                # attributes that were NOT explicitly provided by the caller.
                row = enriched.iloc[0]
                defaults = {
                    'difficulty_level': 0.0,
                    'language_level': 'Q1',
                    'reasoning_level': 'Q1',
                    'cognitive_load': 0.0,
                    'cognitive_load_index': 0,
                    'theoretical_time': 0.0,
                    'time_pressure_index': 1,
                    'language_challenging': 0,
                    'language_challenge_type': None,
                    'p_g': 0.0,
                    'p_s': 0.0,
                    'p_t': 0.0,
                }
                derived_attrs = {}
                for key, default in defaults.items():
                    if key in explicit_attrs:
                        continue
                    if (key == 'theoretical_time'
                            and {'theoretical_solving_time', 'time_allowed'} & explicit_attrs):
                        continue
                    value = row.get(key)
                    if value is None or (isinstance(value, float) and pd.isna(value)):
                        value = default
                    derived_attrs[key] = value
                if derived_attrs:
                    self.repository.update_question_attributes(q.id, derived_attrs)
            except Exception as exc:
                log.warning("attribute derivation skipped for %s: %s", q_id, exc)

    def get_question(self, q_ids: list | str) -> list[Question | None]:
        return self.repository.get_question(q_ids)

    def list_questions(self) -> list[Question]:
        return self.repository.list_questions()

    def update_question_attributes(self, q_id: str, attributes: dict) -> None:
        self.repository.update_question_attributes(q_id, attributes)

    #--- curriculum ---------------------------------------------------------
    def add_unit(self, unit: Unit) -> None:
        self.repository.add_unit(unit)

    def add_lesson(self, lesson: Lesson) -> None:
        self.repository.add_lesson(lesson)

    def add_learning_objective(self, lo: LearningObjective) -> None:
        self.repository.add_learning_objective(lo)

    def add_skill(self, skill_id: str, similar_skills: list | None = None) -> None:
        self.repository.add_skill(skill_id, similar_skills)

    def get_skill(self, skill_id: str) -> SkillCluster | None:
        return self.repository.get_skill(skill_id)

    #--- student state ---------------------------------------------------
    def update_priors(self, student_id: str, skill_id: str, new_prior: float) -> None:
        self.repository.update_priors(student_id, skill_id, new_prior)

    def update_responses(self, student_id: str, responses: list[tuple]) -> None:
        self.repository.update_responses(student_id, responses)

    def add_diagnosis(self, student_id: str, diagnoses: list,
                      deltas: dict | None = None,
                      timestamp: str | None = None) -> None:
        self.repository.add_diagnosis(student_id, diagnoses, deltas, timestamp)

    def update_content_gaps(self, student_id: str, content_gap_types: dict) -> None:
        self.repository.update_content_gaps(student_id, content_gap_types)

    def add_priors_history(self, student_id: str, timestamp: str, priors: dict) -> None:
        self.repository.add_priors_history(student_id, timestamp, priors)

    def create_treatment(self, student_id: str, diagnosis_id: str,
                         question_attribute: str, query_operator: str,
                         value) -> None:
        self.repository.create_treatment(
            student_id, diagnosis_id, question_attribute, query_operator, value)

    def get_responses(self, student_id: str) -> list[tuple]:
        return self.repository.get_responses(student_id)

    def get_response_records(self, student_id: str) -> list[dict]:
        return self.repository.get_response_records(student_id)

    def count_responses(self, student_id: str) -> int:
        return self.repository.count_responses(student_id)

    def get_last_diagnosis_timestamp(self, student_id: str) -> str | None:
        return self.repository.get_last_diagnosis_timestamp(student_id)

    def count_responses_since(self, student_id: str, timestamp: str) -> int:
        return self.repository.count_responses_since(student_id, timestamp)

    def get_priors(self, student_id: str) -> dict[str, float]:
        return self.repository.get_priors(student_id)

    def get_priors_history(self, student_id: str, window: int = 2) -> dict:
        return self.repository.get_priors_history(student_id, window)

    def get_diagnoses(self, student_id: str) -> list[str]:
        # diagnoses switched off by ANALYTICS_MODE are ignored (still stored)
        return active_diagnoses(self.repository.get_diagnoses(student_id))

    def get_stored_diagnoses(self, student_id: str) -> list[str]:
        """Every stored diagnosis, whatever ANALYTICS_MODE enables."""
        return self.repository.get_diagnoses(student_id)

    def get_diagnoses_history(self, student_id: str, window: int = 2) -> list[dict]:
        return self.repository.get_diagnoses_history(student_id, window)

    def get_content_gaps(self, student_id: str) -> dict[str, str]:
        return self.repository.get_content_gaps(student_id)

    def get_treatments(self, student_id: str) -> list[dict]:
        # rows of a diagnosis switched off by ANALYTICS_MODE are ignored;
        # content-gap rows (diagnosis_id = skill id) always apply
        return active_treatments(self.repository.get_treatments(student_id))

    def replace_treatments(self, student_id: str, treatments: list[dict]) -> None:
        self.repository.replace_treatments(student_id, treatments)

    def clear_treatments(self, student_id: str) -> None:
        self.repository.clear_treatments(student_id)

    def create_match(self, match_id: str, match_type: str,
                     num_participants: int = 1) -> None:
        self.repository.create_match(match_id, match_type, num_participants)
    

    #--- Crystal text / hints --------------------------------------------
    def add_pre_hint(self, pre_hint: PreHint) -> None:
        self.repository.add_pre_hint(pre_hint)

    def get_pre_hint(self, hint_id: str) -> PreHint | None:
        return self.repository.get_pre_hint(hint_id)

    def get_pre_hints_by_diagnosis(self, diagnosis: str) -> list[PreHint]:
        return self.repository.get_pre_hints_by_diagnosis(diagnosis)

    def list_pre_hints(self) -> list[PreHint]:
        return self.repository.list_pre_hints()

    def get_diagnostic_thresholds(self) -> dict[str, dict]:
        return self.repository.get_diagnostic_thresholds()

    def get_bandit_stats(self) -> dict[str, dict]:
        return self.repository.get_bandit_stats()

    def upsert_bandit_stats(self, stats: dict[str, dict]) -> None:
        self.repository.upsert_bandit_stats(stats)

    def add_post_hint(self, post_hint: PostHint) -> None:
        self.repository.add_post_hint(post_hint)

    def get_post_hint(self, hint_id: str) -> PostHint | None:
        return self.repository.get_post_hint(hint_id)

    def get_post_hints_by_question(self, question_id: str) -> list[PostHint]:
        return self.repository.get_post_hints_by_question(question_id)

    def list_post_hints(self) -> list[PostHint]:
        return self.repository.list_post_hints()

    def get_post_feedback(self, cache_key: str) -> dict | None:
        return self.repository.get_post_feedback(cache_key)

    def upsert_post_feedback(
        self,
        cache_key: str,
        pipeline_type: str,
        template_version: str,
        model: str,
        question_id: str | None,
        answer_id: str | None,
        post_feedback: dict,
    ) -> None:
        self.repository.upsert_post_feedback(
            cache_key, pipeline_type, template_version, model,
            question_id, answer_id, post_feedback)

    #--- query ----------------------------------------------------------
    def query(self, parameters: list | dict) -> dict:
        """Query questions by AND-conjoined conditions.
        """
        return self.repository.query(parameters)
