from __future__ import annotations
from typing import Any, List, Optional
from sqlalchemy import String, Float, Integer, BigInteger, Boolean, ForeignKey, Table, Column
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, reconstructor
from services.Interfaces import CrystalText 

class Base(DeclarativeBase):
    pass

class Unit(Base):
    __tablename__ = "Unit"
    unit_version_id: Mapped[str] = mapped_column("UnitVersionID", String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column("UnitID", String(64))
    language: Mapped[str] = mapped_column("Language", String(16), default="en")
    curriculum: Mapped[str] = mapped_column("Curriculum", String(64), default="")
    grade: Mapped[str] = mapped_column("Grade", String(32), default="")
    unit_name: Mapped[str] = mapped_column("UnitName", String(255), default="")
    unit_content: Mapped[Optional[str]] = mapped_column("UnitContent", String)
    valid_from: Mapped[Optional[str]] = mapped_column("ValidFrom", String(50))
    valid_to: Mapped[Optional[str]] = mapped_column("ValidTo", String(50))
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)

    def __init__(
        self,
        unit_id: str = "",
        language: str = "en",
        curriculum: str = "",
        grade: str = "",
        unit_name: str = "",
        unit_content: str = "",
        unit_version_id: str = "",
        valid_from: str | None = None,
        valid_to: str | None = None,
        current: bool = True,
    ) -> None:
        self.unit_id = unit_id
        self.language = language
        self.curriculum = curriculum
        self.grade = grade
        self.unit_name = unit_name
        self.unit_content = unit_content
        self.unit_version_id = unit_version_id
        self.valid_from = valid_from
        self.valid_to = valid_to
        self.current = current

    def __repr__(self) -> str:
        return f"Unit({self.unit_id!r}, name={self.unit_name!r})"


class Lesson(Base):
    __tablename__ = "Lesson"
    lesson_version_id: Mapped[str] = mapped_column("LessonVersionID", String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column("UnitID", String(64))
    lesson_id: Mapped[str] = mapped_column("LessonID", String(64))
    lesson_name: Mapped[str] = mapped_column("LessonName", String(255), default="")
    lesson_content: Mapped[Optional[str]] = mapped_column("LessonContent", String)
    valid_from: Mapped[Optional[str]] = mapped_column("ValidFrom", String(50))
    valid_to: Mapped[Optional[str]] = mapped_column("ValidTo", String(50))
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)

    def __init__(
        self,
        lesson_id: str = "",
        unit_id: str = "",
        lesson_name: str = "",
        lesson_content: str = "",
        lesson_version_id: str = "",
        valid_from: str | None = None,
        valid_to: str | None = None,
        current: bool = True,
    ) -> None:
        self.lesson_id = lesson_id
        self.unit_id = unit_id
        self.lesson_name = lesson_name
        self.lesson_content = lesson_content
        self.lesson_version_id = lesson_version_id
        self.valid_from = valid_from
        self.valid_to = valid_to
        self.current = current

    def __repr__(self) -> str:
        return f"Lesson({self.lesson_id!r}, name={self.lesson_name!r})"


class LearningObjective(Base):
    __tablename__ = "LearningObjective"
    learning_objective_version_id: Mapped[str] = mapped_column(
        "LearningObjectiveVersionID", String(64), primary_key=True)
    lesson_id: Mapped[str] = mapped_column("LessonID", String(64))
    learning_objective_id: Mapped[str] = mapped_column(
        "LearningObjectiveID", String(64))
    learning_objective_content: Mapped[Optional[str]] = mapped_column(
        "LearningObjectiveContent", String)
    valid_from: Mapped[Optional[str]] = mapped_column("ValidFrom", String(50))
    valid_to: Mapped[Optional[str]] = mapped_column("ValidTo", String(50))
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)

    def __init__(
        self,
        learning_objective_id: str = "",
        lesson_id: str = "",
        learning_objective_content: str = "",
        learning_objective_version_id: str = "",
        valid_from: str | None = None,
        valid_to: str | None = None,
        current: bool = True,
    ) -> None:
        self.learning_objective_id = learning_objective_id
        self.lesson_id = lesson_id
        self.learning_objective_content = learning_objective_content
        self.learning_objective_version_id = learning_objective_version_id
        self.valid_from = valid_from
        self.valid_to = valid_to
        self.current = current

    def __repr__(self) -> str:
        return f"LearningObjective({self.learning_objective_id!r})"


class SkillCluster(Base):
    __tablename__ = "SkillCluster"
    skill_cluster_version_id: Mapped[str] = mapped_column(
        "SkillClusterVersionID", String(64), primary_key=True)
    skill_cluster_id: Mapped[str] = mapped_column("SkillClusterID", String(64))
    lesson_id: Mapped[str] = mapped_column("LessonID", String(64))
    unit_id: Mapped[Optional[str]] = mapped_column("UnitID", String(64))
    learning_objective_id: Mapped[Optional[str]] = mapped_column(
        "LearningObjectiveID", String(64))
    skill_cluster_content: Mapped[Optional[str]] = mapped_column(
        "SkillClusterContent", String)
    valid_from: Mapped[Optional[str]] = mapped_column("ValidFrom", String(50))
    valid_to: Mapped[Optional[str]] = mapped_column("ValidTo", String(50))
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)
    
    def __init__(
        self,
        skill_cluster_id: str = "",
        lesson_id: str = "",
        unit_id: str = "",
        learning_objective_id: str | None = None,
        skill_cluster_content: str = "",
        similar_skills: list[str] | None = None,
        skill_cluster_version_id: str = "",
        valid_from: str | None = None,
        valid_to: str | None = None,
        current: bool = True,
    ) -> None:
        self.skill_cluster_id = skill_cluster_id
        self.skill_cluster_version_id = skill_cluster_version_id
        self.id = skill_cluster_id
        self.lesson_id = lesson_id
        self.unit_id = unit_id
        self.learning_objective_id = learning_objective_id
        self.skill_cluster_content = skill_cluster_content
        self.valid_from = valid_from
        self.valid_to = valid_to
        self.current = current
        self.similar = similar_skills or []

    def get_similar(self) -> list[str]:
        return self.similar

    def __repr__(self) -> str:
        return f"SkillCluster({self.skill_cluster_id!r})"

# Association table for SkillCluster similarities
skill_similarities = Table(
    "skill_similarities",
    Base.metadata,
    Column("skill_id", String(64), primary_key=True),
    Column("similar_skill_id", String(64), primary_key=True),
)

class Option(Base):
    __tablename__ = "Options"
    option_id: Mapped[str] = mapped_column("OptionID", String(64), primary_key=True)
    question_id: Mapped[str] = mapped_column(
        "QuestionID", String(64), ForeignKey("QuestionContent.QuestionID"))
    content: Mapped[str] = mapped_column("OptionText", String)
    is_correct: Mapped[bool] = mapped_column("IsCorrect", Boolean, default=False)
    display_order: Mapped[int] = mapped_column("DisplayOrder", Integer, default=0)
    content_gap_type: Mapped[Optional[str]] = mapped_column("ContentGapType", String(128))
    misconception_tag: Mapped[Optional[str]] = mapped_column(
        "MisconceptionTag", String(255))
    distractor_reading_trap: Mapped[Optional[str]] = mapped_column(
        "DistractorReadingTrap", String(128))
    distractor_impulsive: Mapped[bool] = mapped_column(
        "DistractorImpulsive", Boolean, default=False)
    
    def __init__(
        self,
        option_id: str = "",
        content: str = "",
        is_correct: bool = False,
        display_order: int = 0,
        content_gap_type: str | None = None,
        misconception_tag: str | None = None,
        distractor_reading_trap: bool = False,
        distractor_impulsive: bool = False,
        prior_skill_reference: list[str] | None = None,
    ) -> None:
        self.option_id = option_id
        self.content = content
        self.is_correct = is_correct
        self.display_order = display_order
        self.content_gap_type = content_gap_type
        self.misconception_tag = misconception_tag
        self.distractor_reading_trap = distractor_reading_trap
        self.distractor_impulsive = distractor_impulsive
        self.prior_skill_reference = prior_skill_reference or []

    def __repr__(self) -> str:
        return f"Option({self.option_id!r}, correct={self.is_correct})"


class QuestionAttributes(Base):
    __tablename__ = "QuestionDiagnostics"
    diagnostics_version_id: Mapped[str] = mapped_column(
        "DiagnosticsVersion", String(64), primary_key=True, default="")
    q_id: Mapped[str] = mapped_column(
        "QuestionID", String(64), ForeignKey("QuestionContent.QuestionID"), index=True)
    skill_cluster_id: Mapped[Optional[str]] = mapped_column("SkillClusterID", String(64))
    difficulty_level: Mapped[float] = mapped_column("DifficultyLevel", Float, default=0.0)
    bloom_taxonomy_level: Mapped[Optional[str]] = mapped_column("BloomTax", String(64))
    theoretical_solving_time: Mapped[Optional[float]] = mapped_column(
        "TheoreticalTime", Float)
    cognitive_load_index: Mapped[Optional[int]] = mapped_column(
        "CognitiveLoadIndex", Integer)
    time_pressure_index: Mapped[Optional[int]] = mapped_column(
        "TimePressureIndex", Integer)
    variables_count: Mapped[int] = mapped_column("VariablesCount", Integer, default=0)
    logical_steps: Mapped[int] = mapped_column("LogicalSteps", Integer, default=0)
    language_challenging: Mapped[bool] = mapped_column(
        "LanguageChallenging", Boolean, default=False)
    language_challenge_type: Mapped[Optional[str]] = mapped_column(
        "LanguageChallengeType", String(128))
    trick_question: Mapped[bool] = mapped_column("TrickQuestion", Boolean, default=False)
    visual_dependency: Mapped[bool] = mapped_column(
        "VisualDependancy", Boolean, default=False)
    real_world_context: Mapped[bool] = mapped_column(
        "RealWorldContext", Boolean, default=False)
    multi_concept_flag: Mapped[bool] = mapped_column(
        "MultiConceptFlag", Boolean, default=False)
    language_level: Mapped[Optional[str]] = mapped_column("LanguageLevel", String(64))
    reasoning_level: Mapped[Optional[str]] = mapped_column("ReasoningLevel", String(64))
    p_t: Mapped[float] = mapped_column("p_t", Float, default=0.0)
    p_s: Mapped[float] = mapped_column("p_s", Float, default=0.0)
    p_g: Mapped[float] = mapped_column("p_g", Float, default=0.0)
    valid_from: Mapped[Optional[str]] = mapped_column("ValidFrom", String(50))
    valid_to: Mapped[Optional[str]] = mapped_column("ValidTo", String(50))
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)

    def __init__(
        self,
        difficulty_level: float = 0.0,
        bloom_taxonomy_level: str | None = None,
        population_difficulty: float | None = None,
        discrimination_index: float | None = None,
        time_allowed: float | None = None,
        theoretical_solving_time: float | None = None,
        dynamic_avg_time: float | None = None,
        cognitive_load_index: int | None = None,
        time_pressure_index: int | None = None,
        variables_count: int = 0,
        logical_steps: int = 0,
        language_challenging: int = 0,
        language_challenge_type: str | None = None,
        trick_question: bool = False,
        visual_dependency: bool = False,
        real_world_context: bool = False,
        multi_concept_flag: bool = False,
        prerequisite_concept_ids: list[str] | None = None,
        cognitive_load: float = 0.0,
        language_level: str | None = None,
        reasoning_level: str | None = None,
        p_t: float = 0.0,
        p_s: float = 0.0,
        p_g: float = 0.0,
        theoretical_time: float | None = None,
    ) -> None:
        # theoretical_time is the API's name (QuestionAttributesIn); it used
        # to crash batch inserts with an unexpected-keyword TypeError
        if theoretical_time is not None and theoretical_solving_time is None:
            theoretical_solving_time = theoretical_time
        self.difficulty_level = difficulty_level
        self.bloom_taxonomy_level = bloom_taxonomy_level
        self.population_difficulty = population_difficulty
        self.discrimination_index = discrimination_index
        self.time_allowed = time_allowed
        self.theoretical_solving_time = theoretical_solving_time
        self.dynamic_avg_time = dynamic_avg_time
        self.cognitive_load_index = cognitive_load_index
        self.time_pressure_index = time_pressure_index
        self.variables_count = variables_count
        self.logical_steps = logical_steps
        self.language_challenging = language_challenging
        self.language_challenge_type = language_challenge_type
        self.trick_question = trick_question
        self.visual_dependency = visual_dependency
        self.real_world_context = real_world_context
        self.multi_concept_flag = multi_concept_flag
        self.prerequisite_concept_ids = list(prerequisite_concept_ids or [])
        self.cognitive_load = cognitive_load
        self.language_level = language_level
        self.reasoning_level = reasoning_level
        self.p_t = p_t
        self.p_s = p_s
        self.p_g = p_g

    @property
    def theoretical_time(self) -> float | None:
        """Canonical time field; aliases the legacy storage columns."""
        if self.theoretical_solving_time is not None:
            return self.theoretical_solving_time
        return self.time_allowed

    @theoretical_time.setter
    def theoretical_time(self, value: float | None) -> None:
        self.theoretical_solving_time = value
        self.time_allowed = value

    def get_atts(self) -> dict[str, Any]:
            return {
                "difficulty_level": self.difficulty_level,
                "bloom_tax": self.bloom_taxonomy_level,
                "theoretical_time": self.theoretical_time,
                "variables_count": self.variables_count,
                "logical_steps": self.logical_steps,
                "cognitive_load_index": self.cognitive_load_index,
                "time_pressure_index": self.time_pressure_index,
                "reasoning_level": self.reasoning_level,
                "language_level": self.language_level,
                "language_challenging": bool(self.language_challenging),
                "language_challenge_type": self.language_challenge_type,
                "p_g": self.p_g,
                "p_t": self.p_t,
                "p_s": self.p_s,
            }
    def __repr__(self) -> str:
        return f"QuestionAttributes(diff={self.difficulty_level}, load={self.cognitive_load_index})"


class Question(Base):
    __tablename__ = "QuestionContent"
    q_id: Mapped[str] = mapped_column("QuestionID", String(64), primary_key=True)
    skill_cluster_id: Mapped[Optional[str]] = mapped_column(
        "SkillClusterID", String(64))
    question_text: Mapped[str] = mapped_column("QuestionText", String)
    explanation: Mapped[str] = mapped_column("Explanation", String)
    question_type: Mapped[str] = mapped_column("QuestionType", String(64), default="")
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)

    def __init__(
        self,
        q_id: str = "",
        question_type: str = "",
        question_text: str = "",
        explanation: str = "",
        question_media_url: str | None = None,
        question_language: str | None = None,
        language: str = "en",
        grade: int | None = None,
        grade_band: str | None = None,
        subject: str | None = None,
        unit_id: str | None = None,
        lesson_id: str | None = None,
        skill_cluster_id: str | None = None,
        skill_ids: list[str] | None = None,
        tag_source: str | None = None,
        tag_confidence_score: float | None = None,
        question_status: str | None = None,
        usage_count: int = 0,
        date_created: str | None = None,
        last_updated: str | None = None,
        options: list[Option] | None = None,
        attrs: QuestionAttributes | None = None,
        **kwargs,
    ) -> None:
        self.q_id = q_id
        self.id = q_id
        self.time_pressure_flag = kwargs.get('time_pressure_flag', False)
        self.question_type = question_type
        self.question_text = question_text
        self.explanation = explanation
        self.question_media_url = question_media_url
        self.question_language = question_language or language
        self.language = self.question_language
        self.grade = grade
        self.grade_band = grade_band
        self.subject = subject
        self.unit_id = unit_id
        self.lesson_id = lesson_id
        self.skill_cluster_id = skill_cluster_id
        self.skill_ids = skill_ids or ([skill_cluster_id] if skill_cluster_id is not None else [])
        self.tag_source = tag_source
        self.tag_confidence_score = tag_confidence_score
        self.question_status = question_status
        self.usage_count = usage_count
        self.date_created = date_created
        self.last_updated = last_updated
        self.options = []
        if options:
            for opt in options:
                if isinstance(opt, dict):
                    self.options.append(Option(**opt))
                elif isinstance(opt, Option):
                    self.options.append(opt)
                else:
                    self.options.append(Option(**vars(opt)))
        if isinstance(attrs, dict):
            self.attrs = QuestionAttributes(**attrs)
        else:
            self.attrs = attrs or QuestionAttributes()
        for key, val in kwargs.items():
            if hasattr(self.attrs, key):
                setattr(self.attrs, key, val)

    def __getattr__(self, name: str):
        attr_fields = {
            "difficulty_level", "bloom_taxonomy_level", "population_difficulty",
            "discrimination_index", "time_allowed", "theoretical_solving_time",
            "dynamic_avg_time", "cognitive_load_index", "time_pressure_index",
            "variables_count", "logical_steps", "language_challenging", "language_challenge_type",
            "trick_question", "visual_dependency", "real_world_context",
            "multi_concept_flag", "cognitive_load", "language_level",
            "reasoning_level", "theoretical_time", "p_t", "p_s", "p_g",
        }
        if name in attr_fields and self.attrs:
            return getattr(self.attrs, name)
        raise AttributeError(f"'{type(self).__name__}' object has no attribute {name!r}")
    
    def get_atts(self) -> dict:
        atts = self.attrs.get_atts()
        if getattr(self, 'atlas_source', None) is not None:
            # The legacy attrs serializer coerces missing flags to false.
            # Imported source has no derived language diagnosis yet.
            atts['language_challenging'] = self.attrs.language_challenging
        atts["question_text"] = self.question_text
        return atts

    def get_unit(self) -> str | None:
        return self.unit_id

    def get_skills(self) -> list[str]:
        return self.skill_ids

    @property
    def correct_answer_content(self) -> str | None:
        for opt in self.options:
            if opt.is_correct:
                return opt.content
        return None

    @property
    def correct_answer_id(self) -> str | None:
        for opt in self.options:
            if opt.is_correct:
                return opt.option_id
        return None

    def add_option(self, option: Option) -> None:
        self.options.append(option)

    def __repr__(self) -> str:
        return f"Question({self.q_id!r}, type={self.question_type!r}, options={len(self.options)})"


class PreHint(Base, CrystalText):
    __tablename__ = "pre_hints"
    hint_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    hint_text: Mapped[str] = mapped_column(String(2000))
    diagnosis: Mapped[Optional[str]] = mapped_column(String(64))
    hint_type: Mapped[str] = mapped_column(String(50), default="diagnosis")

    def __init__(
        self,
        hint_id: str,
        hint_text: str,
        diagnosis: str | None = None,
        hint_type: str = "diagnosis",
    ) -> None:
        CrystalText.__init__(self, hint_text, hint_id)
        self.hint_id = hint_id
        self.hint_text = hint_text
        self.diagnosis = diagnosis
        self.hint_type = hint_type

    @reconstructor
    def _init_on_load(self) -> None:
        # rows loaded from MySQL skip __init__; without this get_text() raised
        # AttributeError and GET /hints/pre returned 500 on staging
        CrystalText.__init__(self, self.hint_text, self.hint_id)

    def get_diagnosis(self) -> str | None:
        return self.diagnosis

    def get_hint_type(self) -> str:
        return self.hint_type


class PostHint(Base, CrystalText):
    __tablename__ = "post_hints"
    hint_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    hint_text: Mapped[str] = mapped_column(String(2000))
    question_id: Mapped[str] = mapped_column(
        ForeignKey("QuestionContent.QuestionID"))
    hint_order: Mapped[int] = mapped_column(Integer, default=0)

    def __init__(
        self,
        hint_id: str,
        hint_text: str,
        question_id: str,
        hint_order: int = 0,
    ) -> None:
        CrystalText.__init__(self, hint_text, hint_id)
        self.hint_id = hint_id
        self.hint_text = hint_text
        self.question_id = question_id
        self.hint_order = hint_order

    @reconstructor
    def _init_on_load(self) -> None:
        CrystalText.__init__(self, self.hint_text, self.hint_id)

    def get_question_id(self) -> str:
        return self.question_id

    def get_hint_order(self) -> int:
        return self.hint_order


class Match(Base):
    __tablename__ = "Match"
    match_id: Mapped[str] = mapped_column("MatchID", String(64), primary_key=True)
    created_timestamp: Mapped[str] = mapped_column(
        "CreatedTimeStamp", String(50), default="")
    match_type: Mapped[str] = mapped_column("MatchType", String(64), default="")
    num_participants: Mapped[int] = mapped_column(
        "NumParticipants", Integer, default=1)

    def __init__(
        self,
        match_id: str = "",
        created_timestamp: str = "",
        match_type: str = "",
        num_participants: int = 1,
    ) -> None:
        self.match_id = match_id
        self.created_timestamp = created_timestamp
        self.match_type = match_type
        self.num_participants = num_participants

    def __repr__(self) -> str:
        return f"Match({self.match_id!r}, type={self.match_type!r})"


class Response(Base):
    __tablename__ = "Response"
    match_id: Mapped[str] = mapped_column(
        "MatchID", String(64), ForeignKey("Match.MatchID"), primary_key=True)
    student_id: Mapped[str] = mapped_column(
        "StudentID", String(64), ForeignKey("Student.StudentID"), primary_key=True)
    question_id: Mapped[str] = mapped_column(
        "QuestionID", String(64), ForeignKey("QuestionContent.QuestionID"),
        primary_key=True)
    stress_triggers: Mapped[int] = mapped_column("StressTriggers", Integer, default=0)
    option_id: Mapped[Optional[str]] = mapped_column(
        "OptionID", String(64), ForeignKey("Options.OptionID"))
    error: Mapped[bool] = mapped_column("Error", Boolean, default=False)
    hints_used: Mapped[int] = mapped_column("HintsUsed", Integer, default=0)
    time_out: Mapped[bool] = mapped_column("TimeOut", Boolean, default=False)
    response_time: Mapped[float] = mapped_column("ResponseTime", Float, default=0.0)
    # order answers were stored in (AUTO_INCREMENT); get_responses sorts by it
    seq: Mapped[int] = mapped_column("Seq", BigInteger, autoincrement=True, unique=True)

    def __init__(
        self,
        match_id: str = "",
        student_id: str = "",
        question_id: str = "",
        stress_triggers: int = 0,
        option_id: str | None = None,
        error: bool = False,
        hints_used: int = 0,
        time_out: bool = False,
        response_time: float = 0.0,
    ) -> None:
        self.match_id = match_id
        self.student_id = student_id
        self.question_id = question_id
        self.stress_triggers = stress_triggers
        self.option_id = option_id
        self.error = error
        self.hints_used = hints_used
        self.time_out = time_out
        self.response_time = response_time

    def __repr__(self) -> str:
        return f"Response(m={self.match_id!r}, s={self.student_id!r}, q={self.question_id!r})"


class StudentClass(Base):
    __tablename__ = "StudentClass"
    student_id: Mapped[str] = mapped_column(
        "StudentID", String(64), ForeignKey("Student.StudentID"), primary_key=True)
    class_id: Mapped[str] = mapped_column("ClassID", String(64), primary_key=True)

    def __init__(self, student_id: str = "", class_id: str = "") -> None:
        self.student_id = student_id
        self.class_id = class_id

    def __repr__(self) -> str:
        return f"StudentClass(s={self.student_id!r}, c={self.class_id!r})"


class StudentMasteryLevel(Base):
    __tablename__ = "StudentMasteryLevels"
    student_id: Mapped[str] = mapped_column(
        "StudentID", String(64), ForeignKey("Student.StudentID"), primary_key=True)
    skill_cluster_id: Mapped[str] = mapped_column(
        "SkillClusterID", String(64), primary_key=True)
    timestamp: Mapped[str] = mapped_column("Timestamp", String(50), primary_key=True)
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)
    mastery: Mapped[float] = mapped_column("Mastery", Float, default=0.0)
    content_gap: Mapped[bool] = mapped_column("ContentGap", Boolean, default=False)
    content_gap_type: Mapped[Optional[str]] = mapped_column(
        "ContentGapType", String(128))

    def __init__(
        self, 
        timestamp: str="",
        current:bool =True,
        student_id: str = "",
        skill_cluster_id: str = "",
        mastery: float = 0.0,
        content_gap: bool = False,
        content_gap_type: str | None = None,
    ) -> None:
        self.student_id = student_id
        self.skill_cluster_id = skill_cluster_id
        self.mastery = mastery
        self.content_gap = content_gap
        self.content_gap_type = content_gap_type
        self.timestamp=timestamp
        self.current=current

    def __repr__(self) -> str:
        return f"StudentMasteryLevel(s={self.student_id!r}, skill={self.skill_cluster_id!r}, m={self.mastery})"

class Treatment(Base):
    __tablename__ = "Treatment"

    student_id = Column("StudentID", String(64), ForeignKey("Student.StudentID"), primary_key=True)
    diagnosis_id = Column("DiagnosisID", String(64), primary_key=True)
    question_attribute = Column("QuestionAttribute", String(64), primary_key=True)
    value = Column("Value", String(128), nullable=False)
    query_operator = Column("QueryOperator", String(16), nullable=False, default="=")


class DiagnosticThreshold(Base):
    __tablename__ = "DiagnosticThresholds"

    diagnosis_version_id: Mapped[str] = mapped_column(
        "DiagnosisVersionID", String(64), primary_key=True)
    diagnosis_id: Mapped[str] = mapped_column("DiagnosisID", String(64), index=True)
    diagnosis_name: Mapped[str] = mapped_column(
        "DiagnosisName", String(128), default="")
    mean: Mapped[Optional[float]] = mapped_column("Mean", Float)
    std: Mapped[Optional[float]] = mapped_column("Std", Float)
    sample_size: Mapped[Optional[int]] = mapped_column("SampleSize", Integer)
    threshold: Mapped[Optional[float]] = mapped_column("Threshold", Float)
    test_type: Mapped[str] = mapped_column(
        "TestType", String(16), default="ci")
    valid_from: Mapped[Optional[str]] = mapped_column("ValidFrom", String(50))
    valid_to: Mapped[Optional[str]] = mapped_column("ValidTo", String(50))
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)

    def __init__(
        self,
        diagnosis_version_id: str = "",
        diagnosis_id: str = "",
        diagnosis_name: str = "",
        mean: float | None = None,
        std: float | None = None,
        sample_size: int | None = None,
        threshold: float | None = None,
        test_type: str = "ci",
        valid_from: str | None = None,
        valid_to: str | None = None,
        current: bool = True,
    ) -> None:
        self.diagnosis_version_id = diagnosis_version_id
        self.diagnosis_id = diagnosis_id
        self.diagnosis_name = diagnosis_name
        self.mean = mean
        self.std = std
        self.sample_size = sample_size
        self.threshold = threshold
        self.test_type = test_type
        self.valid_from = valid_from
        self.valid_to = valid_to
        self.current = current

    def __repr__(self) -> str:
        return f"DiagnosticThreshold({self.diagnosis_id!r}, test={self.test_type!r})"


class StudentDiagnostic(Base):
    __tablename__ = "StudentDiagnostics"
    student_id: Mapped[str] = mapped_column(
        "StudentID", String(64), ForeignKey("Student.StudentID"), primary_key=True)
    diagnosis_id: Mapped[str] = mapped_column(
        "DiagnosisID", String(64), primary_key=True)
    timestamp: Mapped[str] = mapped_column(
        "Timestamp", String(50), primary_key=True, default="")
    delta: Mapped[float] = mapped_column("Delta", Float, default=0.0)
    current: Mapped[bool] = mapped_column("Current", Boolean, default=True)

    def __init__(
        self,
        student_id: str = "",
        diagnosis_id: str = "",
        delta: float = 0.0,
        timestamp: str = "",
        current: bool = True,
    ) -> None:
        self.student_id = student_id
        self.diagnosis_id = diagnosis_id
        self.delta = delta
        self.timestamp = timestamp
        self.current = current

    def __repr__(self) -> str:
        return f"StudentDiagnostic(s={self.student_id!r}, d={self.diagnosis_id!r}, delta={self.delta})"


class BanditContextStat(Base):
    """Global MAB reward statistics for one predicted-reward context bucket.

    The bandit is global (not per student), so this table has no StudentID.
    Count/MeanReward/M2 are the online mean/variance accumulators.
    """
    __tablename__ = "BanditContextStats"
    context_key: Mapped[str] = mapped_column("ContextKey", String(32), primary_key=True)
    count: Mapped[int] = mapped_column("Count", Integer, default=0)
    mean_reward: Mapped[float] = mapped_column("MeanReward", Float, default=0.0)
    m2: Mapped[float] = mapped_column("M2", Float, default=0.0)
    updated_at: Mapped[Optional[str]] = mapped_column("UpdatedAt", String(50))

    def __init__(
        self,
        context_key: str = "",
        count: int = 0,
        mean_reward: float = 0.0,
        m2: float = 0.0,
        updated_at: str | None = None,
    ) -> None:
        self.context_key = context_key
        self.count = count
        self.mean_reward = mean_reward
        self.m2 = m2
        self.updated_at = updated_at

    def __repr__(self) -> str:
        return (f"BanditContextStat(key={self.context_key!r}, "
                f"count={self.count}, mean={self.mean_reward})")


class Student(Base):
    __tablename__ = "Student"
    student_id: Mapped[str] = mapped_column("StudentID", String(64), primary_key=True)
    grade_band: Mapped[str] = mapped_column("GradeBand", String(32), default="")
    curriculum: Mapped[str] = mapped_column("Curriculum", String(64), default="")

    def __init__(
        self,
        student_id: str = "",
        grade_band: str = "",
        curriculum: str = "",
    ) -> None:
        self.student_id = student_id
        self.id = student_id
        self.grade_band = grade_band
        self.curriculum = curriculum
        
        # In-memory tracking structures for runtime algorithms
        # These will now be backed by queries to related tables
        self.priors: dict[str, float] = {}
        self.responses: list[Any] = []
        self.diagnoses: list[str] = []
        self.deltas_history: dict[str, dict] = {}
        self.diagnoses_history: dict[str, list] = {}
        self.priors_history: dict[str, dict] = {}
        self.treatments: dict[tuple[str, str], dict[str, Any]] = {}
        self.content_gap_types: dict[str, str] = {}

    def update_prior(self, kc_id: str, new_prior: float) -> None:
        self.priors[kc_id] = new_prior

    def add_response(
        self,
        match_id: str,
        date: str,
        q_id: str,
        response: int | str,
        error: bool,
        timeout: bool,
        time: float | None,
        stress_triggers: list | int | None,
        hints_used: int,
        atag: list[str] | str | None,
    ) -> None:
        self.responses.append((match_id, date, q_id, response, error, timeout, time, stress_triggers, hints_used, atag))

    def add_diagnosis(self, diagnosis: str) -> None:
        if diagnosis not in self.diagnoses:
            self.diagnoses.append(diagnosis)

    def set_diagnoses(self, diagnoses: list) -> None:
        # each diagnosis run replaces the current set; the history keeps runs
        self.diagnoses = list(dict.fromkeys(diagnoses))

    def add_diagnosis_record(self, timestamp: str, deltas: dict, diagnoses: list) -> None:
        self.deltas_history[timestamp] = deltas
        self.diagnoses_history[timestamp] = diagnoses

    def add_priors_record(self, timestamp: str, priors: dict) -> None:
        self.priors_history[timestamp] = dict(priors)

    def get_priors_history(self) -> dict:
        return self.priors_history

    def upsert_treatment(self, diagnosis_id: str, question_attribute: str,
                         query_operator: str, value: Any) -> None:
        self.treatments[(diagnosis_id, question_attribute)] = {
            'diagnosis_id': diagnosis_id,
            'question_attribute': question_attribute,
            'query_operator': query_operator,
            'value': value,
        }

    def clear_treatments(self) -> None:
        self.treatments.clear()

    def get_treatments(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self.treatments.values()]

    def update_content_gaps(self, content_gap_types: dict) -> None:
        self.content_gap_types = dict(content_gap_types)

    def get_content_gaps(self) -> dict:
        return self.content_gap_types

    def get_responses(self) -> list:
        return self.responses

    def get_priors(self) -> dict:
        return self.priors

    def get_diagnoses(self) -> list:
        return self.diagnoses

    def get_deltas(self) -> dict:
        return self.deltas_history

    def get_diagnoses_history(self) -> dict:
        return self.diagnoses_history

    def __repr__(self) -> str:
        return f"Student({self.student_id!r}, grade={self.grade_band!r})"


# Legacy aliases used by older callers/tests.
student = Student
