"""Repository contract for the data layer.

Data_Service delegates storage to an implementation of this interface.
InMemoryRepository is the test/dev reference; SqlAlchemyRepository provides
the MySQL implementation. Each implementation hydrates/converts rows <->
entities internally so nothing above the seam changes.

Entities (services.Entities.student/question/skill) remain the currency
of the interface, not raw row dicts.
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any

from services.Entities import Question, SkillCluster, Student, PreHint, PostHint, Unit, Lesson, LearningObjective


class DataRepository(ABC):
    #--- students -------------------------------------------------------
    @abstractmethod
    def add_student(self, student_id: str) -> None: ...

    @abstractmethod
    def get_student(self, student_id: str) -> Student | None: ...

    @abstractmethod
    def list_students(self) -> list[Student]: ...

    #--- questions ------------------------------------------------------
    @abstractmethod
    def add_question(self, **kwargs) -> None: ...

    @abstractmethod
    def get_question(self, q_ids: list | str) -> list[Question | None]: ...

    @abstractmethod
    def list_questions(self) -> list[Question]: ...

    @abstractmethod
    def update_question_attributes(self, q_id: str, attributes: dict) -> None:
        """Set derived/processed fields on a stored question.

        Attributes are applied to the QuestionAttributes sub-object.
        """

    #--- curriculum ---------------------------------------------------------
    @abstractmethod
    def add_unit(self, unit: Unit) -> None: ...
    @abstractmethod
    def get_unit(self, unit_id: str) -> Unit | None: ...

    @abstractmethod
    def add_lesson(self, lesson: Lesson) -> None: ...
    @abstractmethod
    def get_lesson(self, lesson_id: str) -> Lesson | None: ...

    @abstractmethod
    def add_learning_objective(self, lo: LearningObjective) -> None: ...
    @abstractmethod
    def get_learning_objective(self, lo_id: str) -> LearningObjective | None: ...

    #--- skills ---------------------------------------------------------
    @abstractmethod
    def add_skill(self, skill_id: str, similar_skills: list | None = None) -> None: ...

    @abstractmethod
    def get_skill(self, skill_id: str) -> SkillCluster | None: ...

    #--- student state ---------------------------------------------------
    @abstractmethod
    def update_priors(self, student_id: str, skill_id: str, new_prior: float) -> None: ...

    @abstractmethod
    def update_responses(self, student_id: str, responses: list[tuple]) -> None: ...

    @abstractmethod
    def add_diagnosis(self, student_id: str, diagnoses: list,
                      deltas: dict | None = None,
                      timestamp: str | None = None) -> None: ...

    @abstractmethod
    def update_content_gaps(self, student_id: str, content_gap_types: dict) -> None: ...

    @abstractmethod
    def add_priors_history(self, student_id: str, timestamp: str, priors: dict) -> None: ...

    @abstractmethod
    def get_responses(self, student_id: str) -> list[tuple]:
        """Return response tuples in chronological order."""

    @abstractmethod
    def get_response_records(self, student_id: str) -> list[dict[str, Any]]:
        """Return response rows with the persisted schema fields."""

    @abstractmethod
    def count_responses(self, student_id: str) -> int: ...

    @abstractmethod
    def get_last_diagnosis_timestamp(self, student_id: str) -> str | None:
        """Timestamp of the student's most recent diagnosis run."""

    @abstractmethod
    def count_responses_since(self, student_id: str, timestamp: str) -> int:
        """Count responses recorded after a diagnosis timestamp."""

    @abstractmethod
    def get_priors(self, student_id: str) -> dict[str, float]: ...

    @abstractmethod
    def get_priors_history(self, student_id: str, window: int = 2) -> dict: ...

    @abstractmethod
    def get_diagnoses(self, student_id: str) -> list[str]: ...

    @abstractmethod
    def get_diagnoses_history(self, student_id: str, window: int = 2) -> list[dict]: ...

    @abstractmethod
    def get_content_gaps(self, student_id: str) -> dict[str, str]: ...

    @abstractmethod
    def create_treatment(self, student_id: str, diagnosis_id: str,
                         question_attribute: str, query_operator: str,
                         value: Any) -> None: ...

    @abstractmethod
    def get_treatments(self, student_id: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def replace_treatments(self, student_id: str,
                           treatments: list[dict[str, Any]]) -> None: ...

    @abstractmethod
    def clear_treatments(self, student_id: str) -> None: ...

    @abstractmethod
    def create_match(self, match_id: str, match_type: str,
                     num_participants: int = 1) -> None: ...

    #--- query ----------------------------------------------------------
    @abstractmethod
    def query(self, parameters: list | dict) -> dict:
        """AND-conjoined condition query over questions.

        See services/question_schema.py for the attribute registry.
        Returns {question_id: question}.
        """

    #--- pre-hints --------------------------------------------------------
    @abstractmethod
    def add_pre_hint(self, pre_hint: PreHint) -> None: ...

    @abstractmethod
    def get_pre_hint(self, hint_id: str) -> PreHint | None: ...

    @abstractmethod
    def get_pre_hints_by_diagnosis(self, diagnosis: str) -> list[PreHint]: ...

    @abstractmethod
    def list_pre_hints(self) -> list[PreHint]: ...

    #--- bandit statistics ------------------------------------------------
    @abstractmethod
    def get_bandit_stats(self) -> dict[str, dict[str, Any]]:
        """Return global MAB context statistics keyed by canonical context key.

        Each value has ``count``, ``mean`` and ``m2`` (sum of squared
        deviations), the online sufficient statistics for the reward model.
        """

    @abstractmethod
    def upsert_bandit_stats(self, stats: dict[str, dict[str, Any]]) -> None:
        """Persist one or more global MAB context statistic rows."""

    #--- diagnostic thresholds -------------------------------------------
    @abstractmethod
    def get_diagnostic_thresholds(self) -> dict[str, dict[str, Any]]:
        """Return the current threshold row for each diagnosis, keyed by id."""

    #--- post-hints -------------------------------------------------------
    @abstractmethod
    def add_post_hint(self, post_hint: PostHint) -> None: ...

    @abstractmethod
    def get_post_hint(self, hint_id: str) -> PostHint | None: ...

    @abstractmethod
    def get_post_hints_by_question(self, question_id: str) -> list[PostHint]: ...

    @abstractmethod
    def list_post_hints(self) -> list[PostHint]: ...

    #--- post-feedback cache ----------------------------------------------
    @abstractmethod
    def get_post_feedback(self, cache_key: str) -> dict[str, Any] | None:
        """Return a cached generated post-feedback payload."""

    @abstractmethod
    def upsert_post_feedback(
        self,
        cache_key: str,
        pipeline_type: str,
        template_version: str,
        model: str,
        question_id: str | None,
        answer_id: str | None,
        post_feedback: dict[str, Any],
    ) -> None:
        """Persist a generated post-feedback payload under its cache key."""
