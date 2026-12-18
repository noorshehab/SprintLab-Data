from __future__ import annotations
import json
import os
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from dotenv import load_dotenv

from services.Entities import (
    Question,
    SkillCluster,
    Student,
    PreHint,
    PostHint,
    Unit,
    Lesson,
    LearningObjective,
    Option,
    QuestionAttributes,
)
from services.answer_tagging import normalize_atags, resolve_option
from services.storage.base import DataRepository
from services.storage.queries import QueryBuilder

# diagnosis id -> the name the behavioral engine gives its delta
ENGINE_DELTA_KEYS = {
    'attention_span': 'attention',
    'stress': 'stress_ratio',
    'impulsiveness': 'impulse_error_rate',
}


def _json_number(value):
    """Engine deltas are numpy floats and may be NaN; JSON wants plain
    numbers or null."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number

load_dotenv()


class SqlAlchemyRepository(DataRepository):
    def __init__(self) -> None:
        user = os.getenv("DB_USER", "root")
        password = os.getenv("DB_PASSWORD", "password")
        host = os.getenv("DB_HOST", "localhost")
        port = os.getenv("DB_PORT", "3306")
        db_name = os.getenv("DB_NAME", "sprintlab_db")

        self.engine = create_engine(
            f"mysql+pymysql://{user}:{password}@{host}:{port}/{db_name}",
            pool_pre_ping=True,
            connect_args={
                "charset": "utf8mb4",
                "collation": "utf8mb4_0900_ai_ci",
            },
        )
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.query_builder = QueryBuilder()

    def _get_session(self) -> Session:
        return self.SessionLocal()

    # --- hydration helpers ---------------------------------------------
    @staticmethod
    def _student_from_row(row) -> Student:
        return Student(
            student_id=row["StudentID"],
            grade_band=row.get("GradeBand") or "",
            curriculum=row.get("Curriculum") or "",
        )

    @staticmethod
    def _option_from_row(row) -> Option:
        return Option(
            option_id=row["OptionID"],
            content=row["OptionText"],
            is_correct=bool(row["IsCorrect"]),
            display_order=row["DisplayOrder"] or 0,
            content_gap_type=row["ContentGapType"],
            misconception_tag=row["MisconceptionTag"],
            distractor_reading_trap=bool(row["DistractorReadingTrap"])
            if row["DistractorReadingTrap"] not in (None, "", "False", "false", "0", 0)
            else False,
            distractor_impulsive=bool(row["DistractorImpulsive"]),
        )

    def _question_from_row(self, row, options: list[Option], skill: SkillCluster | None,
                           prerequisites: list[str] | None = None) -> Question:
        attrs = QuestionAttributes(
            difficulty_level=float(row["DifficultyLevel"] or 0.0),
            bloom_taxonomy_level=row["BloomTax"],
            theoretical_solving_time=float(row["TheoreticalTime"] or 0.0),
            cognitive_load_index=row["CognitiveLoadIndex"],
            time_pressure_index=row["TimePressureIndex"],
            variables_count=int(row["VariablesCount"] or 0),
            logical_steps=int(row["LogicalSteps"] or 0),
            language_challenge_type=row["LanguageChallengeType"],
            language_challenging=(
                1 if row["LanguageChallenging"] else 0
            ) if row.get("LanguageChallenging") is not None else (
                1 if row["LanguageChallengeType"] else 0
            ),
            trick_question=bool(row["TrickQuestion"]),
            visual_dependency=bool(row["VisualDependancy"]),
            real_world_context=bool(row["RealWorldContext"]),
            multi_concept_flag=bool(row["MultiConceptFlag"]),
            cognitive_load=float(row["CognitiveLoadIndex"] or 0.0),
            language_level=row["LanguageLevel"],
            reasoning_level=row["ReasoningLevel"],
            p_g=float(row["p_g"] or 0.0),
            p_t=float(row["p_t"] or 0.0),
            p_s=float(row["p_s"] or 0.0),
        )
        attrs.prerequisite_concept_ids = list(prerequisites or [])
        return Question(
            q_id=row["QuestionID"],
            question_type=row["QuestionType"],
            question_text=row["QuestionText"],
            explanation=row["Explanation"],
            skill_cluster_id=row["SkillClusterID"],
            skill_ids=[row["SkillClusterID"]],
            unit_id=skill.unit_id if skill else None,
            lesson_id=skill.lesson_id if skill else None,
            options=options,
            attrs=attrs,
        )

    def _hydrate_questions(self, session: Session, rows: list[Any]) -> list[Question]:
        if not rows:
            return []
        q_ids = [row["QuestionID"] for row in rows]
        skill_ids = list({row["SkillClusterID"] for row in rows if row["SkillClusterID"]})

        options_by_q: dict[str, list[Option]] = {qid: [] for qid in q_ids}
        if q_ids:
            opt_sql, opt_params = self.query_builder.build_get_options(q_ids)
            for opt_row in session.execute(opt_sql, opt_params).mappings().all():
                options_by_q.setdefault(opt_row["QuestionID"], []).append(
                    self._option_from_row(opt_row)
                )

        prerequisites_by_q: dict[str, list[str]] = {qid: [] for qid in q_ids}
        if q_ids:
            prereq_sql, prereq_params = self.query_builder.build_get_prerequisites(q_ids)
            for prereq_row in session.execute(prereq_sql, prereq_params).mappings().all():
                prerequisites_by_q.setdefault(prereq_row["QuestionID"], []).append(
                    prereq_row["SkillClusterID"]
                )

        skills: dict[str, SkillCluster] = {}
        if skill_ids:
            skill_sql, skill_params = self.query_builder.build_get_skills_by_ids(skill_ids)
            for skill_row in session.execute(skill_sql, skill_params).mappings().all():
                sid = skill_row["SkillClusterID"]
                if sid in skills:
                    continue
                skills[sid] = SkillCluster(
                    skill_cluster_id=sid,
                    lesson_id=skill_row["LessonID"] or "",
                    unit_id=skill_row["UnitID"] or "",
                    learning_objective_id=skill_row["LearningObjectiveID"],
                    skill_cluster_content=skill_row["SkillClusterContent"] or "",
                )

        return [
            self._question_from_row(
                row,
                options_by_q.get(row["QuestionID"], []),
                skills.get(row["SkillClusterID"]),
                prerequisites_by_q.get(row["QuestionID"], []),
            )
            for row in rows
        ]

    @staticmethod
    def _decode_value(value: str) -> Any:
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value

    @staticmethod
    def _resolve_option_id(question: Question | None, response: Any) -> str | None:
        option = resolve_option(question, response)
        return option.option_id if option is not None else None

    # --- students -------------------------------------------------------
    def add_student(self, student_id: str, grade_band: str = "", curriculum: str = "") -> None:
        sql, params = self.query_builder.build_add_student(student_id, grade_band, curriculum)
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    def get_student(self, student_id: str) -> Student | None:
        sql, params = self.query_builder.build_get_student(student_id)
        with self._get_session() as session:
            row = session.execute(sql, params).mappings().first()
            return self._student_from_row(row) if row else None

    def list_students(self) -> list[Student]:
        sql, params = self.query_builder.build_list_students()
        with self._get_session() as session:
            return [self._student_from_row(r)
                    for r in session.execute(sql, params).mappings().all()]

    # --- curriculum (SCD Type 2 via Stored Procedures) ------------------
    def add_unit(self, unit: Unit) -> None:
        sql, params = self.query_builder.build_upsert_unit_scd2(unit)
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    def update_unit(self, unit: Unit) -> None:
        self.add_unit(unit)

    def get_unit(self, unit_id: str) -> Unit | None:
        sql, params = self.query_builder.build_get_unit(unit_id)
        with self._get_session() as session:
            row = session.execute(sql, params).mappings().first()
            if not row:
                return None
            return Unit(
                unit_id=row["UnitID"],
                language=row["Language"],
                curriculum=row["Curriculum"],
                grade=row["Grade"],
                unit_name=row["UnitName"],
                unit_content=row["UnitContent"] or "",
            )

    def add_lesson(self, lesson: Lesson) -> None:
        sql, params = self.query_builder.build_upsert_lesson_scd2(lesson)
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    def update_lesson(self, lesson: Lesson) -> None:
        self.add_lesson(lesson)

    def get_lesson(self, lesson_id: str) -> Lesson | None:
        sql, params = self.query_builder.build_get_lesson(lesson_id)
        with self._get_session() as session:
            row = session.execute(sql, params).mappings().first()
            if not row:
                return None
            return Lesson(
                lesson_id=row["LessonID"],
                unit_id=row["UnitID"],
                lesson_name=row["LessonName"],
                lesson_content=row["LessonContent"] or "",
            )

    def add_learning_objective(self, lo: LearningObjective) -> None:
        sql, params = self.query_builder.build_upsert_learning_objective_scd2(lo)
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    def update_learning_objective(self, lo: LearningObjective) -> None:
        self.add_learning_objective(lo)

    def get_learning_objective(self, lo_id: str) -> LearningObjective | None:
        sql, params = self.query_builder.build_get_learning_objective(lo_id)
        with self._get_session() as session:
            row = session.execute(sql, params).mappings().first()
            if not row:
                return None
            return LearningObjective(
                learning_objective_id=row["LearningObjectiveID"],
                lesson_id=row["LessonID"],
                learning_objective_content=row["LearningObjectiveContent"] or "",
            )

    # --- questions ------------------------------------------------------
    def add_question(self, **kwargs) -> None:
        q = Question(**kwargs)
        if not q.q_id:
            return
        if not q.skill_cluster_id:
            raise ValueError('skill_cluster_id is required to insert a question')
        options = q.options or []
        option_ids = [opt.option_id for opt in options]
        if any(not option_id for option_id in option_ids):
            raise ValueError('every option must have a non-empty option_id')
        if len(option_ids) != len(set(option_ids)):
            raise ValueError(f'option_id values must be unique for question {q.q_id!r}')
        attrs = q.attrs

        with self._get_session() as session:
            existing = session.execute(
                *self.query_builder.build_get_questions_by_ids([q.q_id])
            ).first()
            if existing:
                return

            for option_id in option_ids:
                owner = session.execute(
                    text('SELECT QuestionID FROM Options WHERE OptionID = :option_id'),
                    {'option_id': option_id},
                ).scalar()
                if owner is not None and owner != q.q_id:
                    raise ValueError(
                        f'option_id {option_id!r} already belongs to question {owner!r}'
                    )

            sql, params = self.query_builder.build_insert_question_content(q)
            session.execute(sql, params)

            for opt in options:
                opt_sql, opt_params = self.query_builder.build_insert_option(q.q_id, opt)
                session.execute(opt_sql, opt_params)

            for prereq_id in getattr(attrs, 'prerequisite_concept_ids', []) or []:
                prereq_sql, prereq_params = self.query_builder.build_insert_prerequisite(
                    q.q_id, prereq_id)
                session.execute(prereq_sql, prereq_params)

            attr_dict = {}
            if attrs is not None:
                if isinstance(attrs, dict):
                    attr_dict = dict(attrs)
                else:
                    attr_dict = {
                        "difficulty_level": attrs.difficulty_level,
                        "bloom_taxonomy_level": attrs.bloom_taxonomy_level,
                        "theoretical_solving_time": attrs.theoretical_time,
                        "variables_count": attrs.variables_count,
                        "logical_steps": attrs.logical_steps,
                        "trick_question": attrs.trick_question,
                        "visual_dependency": attrs.visual_dependency,
                        "real_world_context": attrs.real_world_context,
                        "multi_concept_flag": attrs.multi_concept_flag,
                        "cognitive_load_index": attrs.cognitive_load_index,
                        "time_pressure_index": attrs.time_pressure_index,
                        "language_challenging": attrs.language_challenging,
                        "language_challenge_type": attrs.language_challenge_type,
                        "language_level": attrs.language_level,
                        "reasoning_level": attrs.reasoning_level,
                        "p_g": attrs.p_g,
                        "p_t": attrs.p_t,
                        "p_s": attrs.p_s,
                    }
            for dsql, dparams in self.query_builder.build_update_question_diagnostics_scd2(
                q.q_id, attr_dict
            ):
                session.execute(dsql, dparams)
            session.commit()

    def get_question(self, q_ids: list[str] | str) -> list[Question | None]:
        if isinstance(q_ids, str):
            q_ids = [q_ids]
        if not q_ids:
            return []
        sql, params = self.query_builder.build_get_questions_by_ids(q_ids)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            hydrated = self._hydrate_questions(session, rows)
            q_map = {q.q_id: q for q in hydrated}
            return [q_map.get(qid) for qid in q_ids]

    def list_questions(self) -> list[Question]:
        sql, params = self.query_builder.build_list_questions()
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            return self._hydrate_questions(session, rows)

    def update_question_attributes(self, q_id: str, attributes: dict[str, Any]) -> None:
        stored = self.get_question(q_id)
        question = stored[0] if stored else None
        current = {}
        if question is not None:
            attrs = question.attrs
            current = {
                "bloom_taxonomy_level": attrs.bloom_taxonomy_level,
                "theoretical_solving_time": attrs.theoretical_time,
                "variables_count": attrs.variables_count,
                "logical_steps": attrs.logical_steps,
                "trick_question": attrs.trick_question,
                "visual_dependency": attrs.visual_dependency,
                "real_world_context": attrs.real_world_context,
                "multi_concept_flag": attrs.multi_concept_flag,
                "cognitive_load_index": attrs.cognitive_load_index,
                "time_pressure_index": attrs.time_pressure_index,
                "language_challenging": attrs.language_challenging,
                "language_challenge_type": attrs.language_challenge_type,
                "reasoning_level": attrs.reasoning_level,
                "language_level": attrs.language_level,
                "difficulty_level": attrs.difficulty_level,
                "p_g": attrs.p_g,
                "p_t": attrs.p_t,
                "p_s": attrs.p_s,
            }
        merged = {**current, **attributes}
        if 'theoretical_time' in attributes:
            merged['theoretical_solving_time'] = attributes['theoretical_time']
            merged.pop('theoretical_time', None)
        elif 'time_allowed' in attributes:
            merged['theoretical_solving_time'] = attributes['time_allowed']
            merged.pop('theoretical_time', None)
        elif 'theoretical_solving_time' in attributes:
            merged.pop('theoretical_time', None)
        queries = self.query_builder.build_update_question_diagnostics_scd2(q_id, merged)
        with self._get_session() as session:
            for sql, params in queries:
                session.execute(sql, params)
            session.commit()

    # --- skills (SCD Type 2 via Stored Procedure) -----------------------
    def add_skill(
        self,
        skill_id: str,
        similar_skills: list[str] | None = None,
        lesson_id: str = "",
        unit_id: str | None = None,
        learning_objective_id: str | None = None,
        skill_cluster_content: str = "",
    ) -> None:
        with self._get_session() as session:
            sql, params = self.query_builder.build_upsert_skill_scd2(
                skill_id=skill_id,
                lesson_id=lesson_id,
                unit_id=unit_id,
                learning_objective_id=learning_objective_id,
                skill_cluster_content=skill_cluster_content,
            )
            session.execute(sql, params)

            if similar_skills is not None:
                del_sql, del_params = self.query_builder.build_delete_skill_similarities(skill_id)
                session.execute(del_sql, del_params)
                for sim_id in similar_skills:
                    ins_sql, ins_params = self.query_builder.build_insert_skill_similarity(skill_id, sim_id)
                    session.execute(ins_sql, ins_params)
            session.commit()

    def get_skill(self, skill_id: str) -> SkillCluster | None:
        sql, params = self.query_builder.build_get_skill(skill_id)
        with self._get_session() as session:
            row = session.execute(sql, params).mappings().first()
            if not row:
                return None
            sim_sql, sim_params = self.query_builder.build_get_skill_similarities(skill_id)
            sim_ids = list(session.execute(sim_sql, sim_params).scalars().all())
            return SkillCluster(
                skill_cluster_id=row["SkillClusterID"],
                lesson_id=row["LessonID"] or "",
                unit_id=row["UnitID"] or "",
                learning_objective_id=row["LearningObjectiveID"],
                skill_cluster_content=row["SkillClusterContent"] or "",
                similar_skills=sim_ids,
                skill_cluster_version_id=row["SkillClusterVersionID"],
            )

    # --- student state (Stored Procedures & History) --------------------
    def update_priors(self, student_id: str, skill_id: str, new_prior: float) -> None:
        sql, params = self.query_builder.build_update_priors(student_id, skill_id, new_prior)
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    def add_priors_history(self, student_id: str, timestamp: str, priors: dict[str, float]) -> None:
        # StudentMasteryLevels is versioned by sp_record_student_mastery on
        # every update_priors call; writing the current snapshot again here
        # would create duplicate same-second versions.
        return None

    def get_priors(self, student_id: str) -> dict[str, float]:
        sql, params = self.query_builder.build_get_priors(student_id)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            return {row["SkillClusterID"]: float(row["Mastery"] or 0.0) for row in rows}

    def get_priors_history(self, student_id: str, window: int = 5) -> dict:
        sql, params = self.query_builder.build_get_priors_history(student_id, window)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
        snapshots: dict[str, dict[str, float]] = {}
        for row in rows:
            ts = str(row["Timestamp"])
            snapshots.setdefault(ts, {})[row["SkillClusterID"]] = float(row["Mastery"] or 0.0)
        return snapshots

    def update_responses(self, student_id: str, responses: list[tuple]) -> None:
        with self._get_session() as session:
            for resp in responses:
                question = self.get_question(resp[2])[0]
                option_id = self._resolve_option_id(question, resp[3])
                sql, params = self.query_builder.build_upsert_response(
                    match_id=resp[0],
                    student_id=student_id,
                    question_id=resp[2],
                    option_id=option_id,
                    error=bool(resp[4]),
                    time_out=None if resp[5] is None else bool(resp[5]),
                    response_time=float(resp[6]) if resp[6] is not None else 0.0,
                    stress_triggers=int(resp[7]) if resp[7] is not None else None,
                    hints_used=int(resp[8]) if resp[8] is not None else None,
                )
                session.execute(sql, params)

                delete_sql, delete_params = self.query_builder.build_delete_response_atags(
                    resp[0], student_id, resp[2])
                session.execute(delete_sql, delete_params)
                for answer_tag in normalize_atags(resp[9] if len(resp) > 9 else None):
                    tag_sql, tag_params = self.query_builder.build_insert_response_atag(
                        resp[0], student_id, resp[2], answer_tag)
                    session.execute(tag_sql, tag_params)
            session.commit()

    @staticmethod
    def _group_response_atags(rows) -> dict[tuple[str, str], list[str]]:
        grouped: dict[tuple[str, str], list[str]] = {}
        for row in rows:
            key = (row["MatchID"], row["QuestionID"])
            grouped.setdefault(key, []).append(row["AnswerTag"])
        return grouped

    def get_responses(self, student_id: str) -> list[tuple]:
        sql, params = self.query_builder.build_get_responses(student_id)
        tag_sql, tag_params = self.query_builder.build_get_response_atags(student_id)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            tag_rows = session.execute(tag_sql, tag_params).mappings().all()
        tags_by_response = self._group_response_atags(tag_rows)
        out = []
        for row in rows:
            error = bool(row["Error"])
            date = row["Date"]
            if hasattr(date, "isoformat"):
                date = date.isoformat()
            out.append((
                row["MatchID"],
                date or "",
                row["QuestionID"],
                0 if error else 1,
                error,
                bool(row["TimeOut"]),
                float(row["ResponseTime"] or 0.0),
                row["StressTriggers"] or 0,
                row["HintsUsed"] or 0,
                tags_by_response.get((row["MatchID"], row["QuestionID"]), []),
            ))
        return out

    def get_response_records(self, student_id: str) -> list[dict[str, Any]]:
        sql, params = self.query_builder.build_get_responses(student_id)
        tag_sql, tag_params = self.query_builder.build_get_response_atags(student_id)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            tag_rows = session.execute(tag_sql, tag_params).mappings().all()
        tags_by_response = self._group_response_atags(tag_rows)
        records = []
        for row in rows:
            error = bool(row["Error"])
            option_id = row["OptionID"]
            date = row["Date"]
            if hasattr(date, "isoformat"):
                date = date.isoformat()
            tags = tags_by_response.get((row["MatchID"], row["QuestionID"]), [])
            records.append({
                "matchId": row["MatchID"],
                "date": date or "",
                "questionId": row["QuestionID"],
                "optionId": option_id,
                "response": option_id,
                "error": error,
                "timeout": bool(row["TimeOut"]),
                "responseTimeSeconds": float(row["ResponseTime"] or 0.0),
                "stressTrigger": row["StressTriggers"] or 0,
                "hintsUsed": row["HintsUsed"] or 0,
                "answerTag": tags[0] if tags else None,
                "answerTags": tags,
            })
        return records

    def count_responses(self, student_id: str) -> int:
        sql, params = self.query_builder.build_count_responses(student_id)
        with self._get_session() as session:
            return int(session.execute(sql, params).scalar() or 0)

    def get_last_diagnosis_timestamp(self, student_id: str) -> str | None:
        sql, params = self.query_builder.build_get_last_diagnosis_run_timestamp(student_id)
        with self._get_session() as session:
            value = session.execute(sql, params).scalar()
            if value is None:  # students diagnosed before StudentDiagnosisRuns
                sql, params = self.query_builder.build_get_last_diagnosis_timestamp(student_id)
                value = session.execute(sql, params).scalar()
        if value is None:
            return None
        return value.isoformat() if hasattr(value, "isoformat") else str(value)

    def count_responses_since(self, student_id: str, timestamp: str) -> int:
        sql, params = self.query_builder.build_count_responses_since(student_id, timestamp)
        with self._get_session() as session:
            return int(session.execute(sql, params).scalar() or 0)

    def add_diagnosis(
        self,
        student_id: str,
        diagnoses: list[str],
        deltas: dict[str, float] | None = None,
        timestamp: str | None = None,
    ) -> None:
        """Record one diagnosis run: the run (all deltas, engine-named) goes to
        StudentDiagnosisRuns, and the run's diagnoses REPLACE the student's
        current set in StudentDiagnostics (earlier rows stay as history)."""
        deltas = {k: _json_number(v) for k, v in (deltas or {}).items()}
        diagnoses = list(dict.fromkeys(diagnoses))
        with self._get_session() as session:
            run_ts = session.execute(text("SELECT UTC_TIMESTAMP(6)")).scalar()
            sql, params = self.query_builder.build_add_diagnosis_run(
                student_id, run_ts, json.dumps(diagnoses), json.dumps(deltas))
            session.execute(sql, params)
            sql, params = self.query_builder.build_expire_current_diagnoses(student_id)
            session.execute(sql, params)
            for diagnosis_id in diagnoses:
                delta = deltas.get(diagnosis_id)
                if delta is None:
                    delta = deltas.get(ENGINE_DELTA_KEYS.get(diagnosis_id, ''))
                sql, params = self.query_builder.build_set_current_diagnosis(
                    student_id, diagnosis_id, float(delta or 0.0), run_ts)
                session.execute(sql, params)
            session.commit()

    def get_diagnoses(self, student_id: str) -> list[str]:
        sql, params = self.query_builder.build_get_diagnosis(student_id)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            return [row["DiagnosisID"] for row in rows]

    def get_diagnosis(self, student_id: str) -> dict[str, float]:
        sql, params = self.query_builder.build_get_diagnosis(student_id)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            return {row["DiagnosisID"]: float(row["Delta"] or 0.0) for row in rows}

    def get_diagnoses_history(self, student_id: str, window: int = 5) -> list[dict]:
        """The latest window diagnosis runs, oldest first, the current run
        included: [{timestamp, diagnoses, deltas}] with engine-named deltas."""
        sql, params = self.query_builder.build_get_diagnosis_runs(student_id, window)
        with self._get_session() as session:
            runs = session.execute(sql, params).mappings().all()
        if runs:
            return [{
                'timestamp': (row['RunTimestamp'].isoformat()
                              if hasattr(row['RunTimestamp'], 'isoformat')
                              else str(row['RunTimestamp'])),
                'diagnoses': json.loads(row['Diagnoses'] or '[]'),
                'deltas': json.loads(row['Deltas'] or '{}'),
            } for row in reversed(runs)]
        # students diagnosed before StudentDiagnosisRuns existed
        sql, params = self.query_builder.build_get_diagnoses_history(student_id, window)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
        grouped: dict[str, dict] = {}
        for row in rows:
            ts = str(row["Timestamp"])
            snap = grouped.setdefault(ts, {"timestamp": ts, "diagnoses": [], "deltas": {}})
            snap["diagnoses"].append(row["DiagnosisID"])
            snap["deltas"][row["DiagnosisID"]] = float(row["Delta"] or 0.0)
        return [grouped[k] for k in sorted(grouped)]

    def update_content_gaps(self, student_id: str, content_gap_types: dict[str, str]) -> None:
        with self._get_session() as session:
            # the map is the student's whole current gap set: skills that left
            # it (mastery recovered) must stop carrying their old gap
            session.execute(text("""
                UPDATE StudentMasteryLevels
                SET ContentGap = FALSE, ContentGapType = NULL
                WHERE StudentID = :student_id AND Current = TRUE AND ContentGap = TRUE;
            """), {"student_id": student_id})
            for skill_id, gap_type in content_gap_types.items():
                sql, params = self.query_builder.build_update_content_gaps(
                    student_id=student_id,
                    skill_id=skill_id,
                    content_gap=bool(gap_type),
                    content_gap_type=gap_type,
                )
                session.execute(sql, params)
            session.commit()

    def get_content_gaps(self, student_id: str) -> dict[str, str]:
        sql, params = self.query_builder.build_get_priors(student_id)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
            return {
                row["SkillClusterID"]: row["ContentGapType"]
                for row in rows
                if row["ContentGap"] and row["ContentGapType"]
            }

    def create_treatment(self, student_id: str, diagnosis_id: str,
                         question_attribute: str, query_operator: str,
                         value: Any) -> None:
        sql, params = self.query_builder.build_upsert_treatment(
            student_id=student_id,
            diagnosis_id=diagnosis_id,
            question_attribute=question_attribute,
            value=value,
            query_operator=query_operator,
        )
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    def get_treatments(self, student_id: str) -> list[dict[str, Any]]:
        sql, params = self.query_builder.build_get_treatments(student_id)
        with self._get_session() as session:
            rows = session.execute(sql, params).mappings().all()
        return [
            {
                'diagnosis_id': row['DiagnosisID'],
                'question_attribute': row['QuestionAttribute'],
                'query_operator': row['QueryOperator'],
                'value': self._decode_value(row['Value']),
            }
            for row in rows
        ]

    def replace_treatments(self, student_id: str,
                           treatments: list[dict[str, Any]]) -> None:
        with self._get_session() as session:
            del_sql, del_params = self.query_builder.build_clear_treatments(student_id)
            session.execute(del_sql, del_params)
            for row in treatments:
                sql, params = self.query_builder.build_upsert_treatment(
                    student_id=student_id,
                    diagnosis_id=row['diagnosis_id'],
                    question_attribute=row['question_attribute'],
                    value=row.get('value'),
                    query_operator=row.get('query_operator', '='),
                )
                session.execute(sql, params)
            session.commit()

    def clear_treatments(self, student_id: str) -> None:
        sql, params = self.query_builder.build_clear_treatments(student_id)
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    def create_match(self, match_id: str, match_type: str,
                     num_participants: int = 1) -> None:
        sql, params = self.query_builder.build_create_match(
            match_id, match_type, num_participants
        )
        with self._get_session() as session:
            session.execute(sql, params)
            session.commit()

    # --- query ----------------------------------------------------------
    def query(self, parameters: list[dict[str, Any]] | dict[str, Any]) -> dict[str, Question]:
        if isinstance(parameters, dict):
            parameters = [parameters]

        sql, bind_params = self.query_builder.build_dynamic_question_query(parameters)
        with self._get_session() as session:
            matching_q_ids = list(session.execute(sql, bind_params).scalars().all())
        if not matching_q_ids:
            return {}
        questions = [q for q in self.get_question(matching_q_ids) if q]
        return {q.q_id: q for q in questions}

    # --- hints ----------------------------------------------------------
    def add_pre_hint(self, pre_hint: PreHint) -> None:
        with self._get_session() as session:
            session.add(pre_hint)
            session.commit()

    def get_pre_hint(self, hint_id: str) -> PreHint | None:
        stmt = self.query_builder.build_get_pre_hint(hint_id)
        with self._get_session() as session:
            return session.execute(stmt).scalars().first()

    def get_pre_hints_by_diagnosis(self, diagnosis: str) -> list[PreHint]:
        stmt = self.query_builder.build_get_pre_hints_by_diagnosis(diagnosis)
        with self._get_session() as session:
            return list(session.execute(stmt).scalars().all())

    def list_pre_hints(self) -> list[PreHint]:
        stmt = self.query_builder.build_list_pre_hints()
        with self._get_session() as session:
            return list(session.execute(stmt).scalars().all())

    #--- diagnostic thresholds ------------------------------------------
    def get_diagnostic_thresholds(self) -> dict[str, dict[str, Any]]:
        sql = self.query_builder.build_get_diagnostic_thresholds()
        with self._get_session() as session:
            rows = session.execute(sql).mappings().all()
        return {
            row['DiagnosisID']: {
                'diagnosis_id': row['DiagnosisID'],
                'diagnosis_name': row['DiagnosisName'],
                'mean': row['Mean'],
                'std': row['Std'],
                'sample_size': row['SampleSize'],
                'threshold': row['Threshold'],
                'test_type': row['TestType'],
            }
            for row in rows
        }

    #--- bandit statistics ------------------------------------------------
    def get_bandit_stats(self) -> dict[str, dict[str, Any]]:
        sql = self.query_builder.build_get_bandit_stats()
        with self._get_session() as session:
            rows = session.execute(sql).mappings().all()
        return {
            str(row['ContextKey']): {
                'count': int(row['Count'] or 0),
                'mean': float(row['MeanReward'] or 0.0),
                'm2': float(row['M2'] or 0.0),
            }
            for row in rows
        }

    def upsert_bandit_stats(self, stats: dict[str, dict[str, Any]]) -> None:
        if not stats:
            return
        sql = self.query_builder.build_upsert_bandit_stat()
        with self._get_session() as session:
            for context_key, value in stats.items():
                session.execute(sql, {
                    'context_key': f"{float(context_key):.2f}",
                    'count': int(value.get('count', 0)),
                    'mean_reward': float(value.get('mean', 0.0)),
                    'm2': float(value.get('m2', 0.0)),
                })
            session.commit()

    def add_post_hint(self, post_hint: PostHint) -> None:
        with self._get_session() as session:
            session.add(post_hint)
            session.commit()

    def get_post_hint(self, hint_id: str) -> PostHint | None:
        stmt = self.query_builder.build_get_post_hint(hint_id)
        with self._get_session() as session:
            return session.execute(stmt).scalars().first()

    def get_post_hints_by_question(self, question_id: str) -> list[PostHint]:
        stmt = self.query_builder.build_get_post_hints_by_question(question_id)
        with self._get_session() as session:
            return list(session.execute(stmt).scalars().all())

    def list_post_hints(self) -> list[PostHint]:
        stmt = self.query_builder.build_list_post_hints()
        with self._get_session() as session:
            return list(session.execute(stmt).scalars().all())

    #--- post-feedback cache ----------------------------------------------
    def get_post_feedback(self, cache_key: str) -> dict[str, Any] | None:
        stmt = self.query_builder.build_get_post_feedback(cache_key)
        with self._get_session() as session:
            row = session.execute(stmt, {'cache_key': cache_key}).mappings().first()
        if row is None:
            return None
        payload = row['PostFeedback']
        if isinstance(payload, (str, bytes)):
            payload = json.loads(payload)
        return {
            'cache_key': row['CacheKey'],
            'pipeline_type': row['PipelineType'],
            'template_version': row['TemplateVersion'],
            'model': row['Model'],
            'question_id': row['QuestionID'],
            'answer_id': row['AnswerID'],
            'post_feedback': payload,
        }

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
        stmt = self.query_builder.build_upsert_post_feedback()
        with self._get_session() as session:
            session.execute(stmt, {
                'cache_key': cache_key,
                'pipeline_type': pipeline_type,
                'template_version': template_version,
                'model': model,
                'question_id': question_id,
                'answer_id': answer_id,
                'post_feedback': json.dumps(post_feedback, ensure_ascii=False),
            })
            session.commit()
