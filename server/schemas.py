"""Pydantic request/response schemas - mirrors the API spec bodies."""
from __future__ import annotations
from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator


class StudentIn(BaseModel):
    studentId: str


class StudentCreated(BaseModel):
    studentId: str


class QuestionsQuery(BaseModel):
    allQs: str = "False"
    ids: list[str] = Field(default_factory=list)


class OptionIn(BaseModel):
    option_id: str = Field(min_length=1)
    content: str = ""
    is_correct: bool = False
    display_order: int = 0
    content_gap_type: Optional[str] = None
    misconception_tag: Optional[str] = None
    distractor_reading_trap: bool = False
    distractor_impulsive: bool = False
    prior_skill_reference: list[str] = Field(default_factory=list)


class QuestionAttributesIn(BaseModel):
    difficulty_level: float = 0.0
    bloom_taxonomy_level: Optional[str] = None
    theoretical_time: Optional[float] = None
    theoretical_solving_time: Optional[float] = None
    variables_count: int = 0
    logical_steps: int = 0
    cognitive_load_index: Optional[int] = None
    time_pressure_index: Optional[int] = None
    trick_question: bool = False
    visual_dependency: bool = False
    real_world_context: bool = False
    multi_concept_flag: bool = False
    prerequisite_concept_ids: list[str] = Field(default_factory=list)
    time_allowed: Optional[float] = None
    # supplied language tags are kept; untagged questions get the pipeline's
    # detection (server/reprocessing.py)
    language_challenging: bool = False
    language_challenge_type: Optional[str] = None


class QuestionIn(BaseModel):
    """One question in a batch. Supports nested structure from JSON."""
    model_config = {'extra': 'allow'}
    q_id: str = Field(min_length=1)
    question_type: str = Field(default="mcq", min_length=1)
    question_text: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    grade: Optional[int] = None
    grade_band: Optional[str] = None
    subject: Optional[str] = None
    curriculum: Optional[str] = None
    unit_id: Optional[str] = None
    lesson_id: Optional[str] = None
    skill_cluster_id: str = Field(min_length=1)
    skill_ids: list[str] = Field(default_factory=list)
    tag_source: Optional[str] = None
    tag_confidence_score: Optional[float] = None
    question_status: Optional[str] = None
    options: list[OptionIn] = Field(default_factory=list)
    attrs: Optional[QuestionAttributesIn] = None

    @model_validator(mode='after')
    def _validate_option_ids(self):
        option_ids = [opt.option_id for opt in self.options]
        if len(option_ids) != len(set(option_ids)):
            raise ValueError('option_id values must be unique within a question')
        return self


class QuestionBatch(BaseModel):
    Questions: list[QuestionIn]

    @model_validator(mode='after')
    def _validate_batch_option_ids(self):
        seen = {}
        for question in self.Questions:
            for opt in question.options:
                owner = seen.get(opt.option_id)
                if owner is not None and owner != question.q_id:
                    raise ValueError(
                        f'option_id {opt.option_id!r} is reused by questions '
                        f'{owner!r} and {question.q_id!r}'
                    )
                seen[opt.option_id] = question.q_id
        return self


class QuestionQueryIn(BaseModel):
    conditions: list[dict[str, Any]] | dict[str, Any]


class BatchResult(BaseModel):
    NumInserted: int


class QuestionsOut(BaseModel):
    Questions: list[dict[str, Any]]


#--- diagnostics --------------------------------------------------------

class Answer(BaseModel):
    questionId: str
    response: Any = None
    optionId: Optional[str] = None
    responseTimeSeconds: float = 0.0
    stressTrigger: int = 0
    timeout: bool = False
    hintsUsed: int = 0
    date: Optional[str] = None
    answerTag: Optional[str] = None


class DiagnosticsRun(BaseModel):
    studentId: str
    matchId: Optional[str] = None
    Answers: list[Answer]


class DiagnosticsAccepted(BaseModel):
    jobId: str
    status: str


class DiagnosticsStatus(BaseModel):
    status: str
    result: Optional[dict[str, Any]] = None


#--- matches ------------------------------------------------------------

class MatchCreate(BaseModel):
    studentId: Optional[str] = None
    playerIds: Optional[list[str]] = None
    groupSize: Optional[int] = None

    @model_validator(mode='after')
    def validate_players(self):
        if self.playerIds:
            if self.studentId:
                raise ValueError('provide studentId or playerIds, not both')
            if len(self.playerIds) < 2:
                raise ValueError('playerIds must contain at least two players')
            if self.groupSize is None or self.groupSize < 2:
                raise ValueError('groupSize must be at least 2 for grouped matches')
        elif not self.studentId:
            raise ValueError('studentId or playerIds is required')
        return self


class MatchCreated(BaseModel):
    matchId: str
    questions: list[dict[str, Any]]
    pre_hints: Optional[Any] = None
    post_hints: Optional[Any] = None
    playerIds: Optional[list[str]] = None


class GroupMatchCreated(BaseModel):
    groups: list[MatchCreated]


class MatchAnswer(BaseModel):
    studentId: Optional[str] = None
    questionId: str
    response: Any = None
    optionId: Optional[str] = None
    responseTimeSeconds: float = 0.0
    stressTrigger: int = 0
    timeout: bool = False
    hintsUsed: int = 0
    date: Optional[str] = None
    answerTag: Optional[str] = None


class AnswerAccepted(BaseModel):
    accepted: bool


class MatchCompleteResult(BaseModel):
    deltaMastery: dict[str, float]
    updatedPriors: dict[str, float]
    behavioralScores: list[dict[str, Any]]
    updatedTreatmentPlan: list[dict[str, Any]]


#--- student state ------------------------------------------------------

class ResponseOut(BaseModel):
    matchId: str
    date: Optional[str] = None
    questionId: str
    optionId: Optional[str] = None
    response: Any = None
    error: bool
    timeout: bool
    responseTimeSeconds: float
    stressTrigger: int
    hintsUsed: int
    answerTag: Optional[str] = None
    answerTags: list[str] = Field(default_factory=list)


class ResponsesOut(BaseModel):
    responses: list[ResponseOut]


class ResponseCountOut(BaseModel):
    count: int


class PriorsOut(BaseModel):
    priors: dict[str, float]


class PriorsSnapshot(BaseModel):
    timestamp: str
    priors: dict[str, float]


class PriorsHistoryOut(BaseModel):
    history: list[PriorsSnapshot]


class DiagnosesOut(BaseModel):
    diagnoses: list[str]


class DiagnosisSnapshot(BaseModel):
    timestamp: str
    diagnoses: list[str]
    # a metric the run could not compute (NaN, e.g. no errors yet) is null
    deltas: dict[str, Optional[float]]


class DiagnosesHistoryOut(BaseModel):
    history: list[DiagnosisSnapshot]


class ContentGapsOut(BaseModel):
    contentGaps: dict[str, str]


class TreatmentRow(BaseModel):
    diagnosisId: str
    questionAttribute: str
    queryOperator: str = "="
    value: Any


class TreatmentsOut(BaseModel):
    treatments: list[TreatmentRow]


class TreatmentsIn(BaseModel):
    treatments: list[TreatmentRow]


class HintsOut(BaseModel):
    hints: list[dict[str, Any]]


#--- curriculum ---------------------------------------------------------

class UnitIn(BaseModel):
    unit_id: str
    language: str = "en"
    curriculum: str = ""
    grade: str = ""
    unit_name: str = ""
    unit_content: str = ""


class LessonIn(BaseModel):
    lesson_id: str
    unit_id: str
    lesson_name: str = ""
    lesson_content: str = ""


class LearningObjectiveIn(BaseModel):
    learning_objective_id: str
    lesson_id: str
    learning_objective_content: str = ""


class SkillIn(BaseModel):
    skill_cluster_id: str
    lesson_id: str
    unit_id: str
    learning_objective_id: Optional[str] = None
    skill_cluster_content: str = ""
    similar_skills: list[str] = Field(default_factory=list)


class CurriculumCreated(BaseModel):
    id: str
