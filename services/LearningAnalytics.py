from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from services.Data_service import Data_Service
from services.Match_Service import Match_Service
from services.MatchPlayersService import MatchPlayersService
from services.Treatment_service import Treatment_Service
from services.answer_tagging import derive_atags, resolve_option
from services.behavioral_diagnosis.behavioral_diagnosis_engine import (
    behavioral_diagnosis_engine,
)
from services.data_ingestion.data_ingestion_service import data_ingestion_service
from services.knowledge_tracing.knowledge_tracing_engine import (
    knowledge_tracing_engine,
)
from services.log_setup import get_logger
from services.question_bandit.MAB import ContextualBandit
from services.question_bandit.Question_Selection_service import (
    Question_Selection_Service,
)

log = get_logger('LearningAnalytics')

_DIAG_KEYS = {
    'processing_speed': 'processing_speed_diag',
    'reasoning': 'reasoning_diag',
    'language': 'language_diag',
    'flexibility': 'flexibility_diag',
    'attention': 'attention_diag',
    'frustration': 'frustration_diag',
    'working_memory': 'working_memory_diag',
    'time_management_ratio': 'time_management_diag',
    'stress_ratio': 'stress_diag',
    'impulse_error_rate': 'impulsiveness_diag',
}


class LearningAnalytics:
    """Application service that owns and coordinates the analytics workflow.

    Components receive their dependencies directly. This class is the only
    orchestration boundary: API and background jobs call it instead of
    routing requests through a mediator.
    """

    def __init__(
        self,
        data_service: Data_Service,
        ingestion_service: data_ingestion_service | None = None,
        kt_engine: knowledge_tracing_engine | None = None,
        bd_engine: behavioral_diagnosis_engine | None = None,
        treatment_service: Treatment_Service | None = None,
        selection_service: Question_Selection_Service | None = None,
        match_service: Match_Service | None = None,
        match_players_service: MatchPlayersService | None = None,
        calibration_window: int = 10,
    ) -> None:
        self.data_service = data_service
        self.ingestion_service = ingestion_service or data_ingestion_service(data_service)
        self.kt_engine = kt_engine or knowledge_tracing_engine(data_service)
        self.bd_engine = bd_engine or behavioral_diagnosis_engine(data_service)
        self.treatment_service = treatment_service or Treatment_Service(data_service)
        self.selection_service = selection_service or Question_Selection_Service(
            ContextualBandit(), data_service)
        self.match_players_service = match_players_service or MatchPlayersService(data_service)
        self.match_service = match_service or Match_Service(
            self.selection_service, data_service,
            match_players=self.match_players_service)
        self.calibration_window = calibration_window

    #--- ingestion ------------------------------------------------------
    def add_question(self, **kwargs) -> None:
        self.data_service.add_question(**kwargs)

    def add_skill(self, skill_id: str, similar_skills: list | None = None) -> None:
        self.data_service.add_skill(skill_id, similar_skills)

    def reprocess_corpus(self) -> dict:
        from server.reprocessing import reprocess_corpus
        return reprocess_corpus(self.data_service)

    def populate_students(self, records, id_field: str = 'uid'):
        return self.ingestion_service.populate_students(records, id_field)

    def populate_questions_from_json(self, path):
        return self.ingestion_service.populate_questions_from_json(path)

    def populate_questions(self, records, field_map=None):
        return self.ingestion_service.populate_questions(records, field_map)

    #--- student responses ---------------------------------------------
    def add_student_response(self, student_id: str, responses: list[tuple]) -> str:
        priors_before = dict(self.data_service.get_priors(student_id))
        new_responses = self.process_responses(student_id, responses)

        n_responses = self.data_service.count_responses(student_id)
        q_ids = [r[2] for r in new_responses]
        had_diagnoses = bool(self.data_service.get_diagnoses(student_id))

        log.info("add_student_response | student_id=%s +%d responses (total=%d)",
                 student_id, len(new_responses), n_responses)

        if n_responses == self.calibration_window:
            log.info("calibration window reached (%d) | calibrating priors for %s",
                     self.calibration_window, student_id)
            self.kt_engine.calibrate_priors(student_id)
        elif n_responses > self.calibration_window:
            binary_responses = [0 if bool(r[4]) else 1 for r in new_responses]
            self.kt_engine.update_student_priors(student_id, q_ids, binary_responses)
            self.kt_engine.update_content_gaps(student_id)
            self.data_service.add_priors_history(
                student_id,
                datetime.now().isoformat(),
                self.data_service.get_priors(student_id),
            )
            self._reward_bandit(student_id, q_ids, priors_before)

        bd_result = self.bd_engine.diagnose_student(student_id)
        if bd_result is not None:
            self._refresh_treatment_plan(student_id, had_diagnoses)

        return f"Added {len(new_responses)} responses to {student_id}"

    def process_responses(self, student_id: str, responses: list[tuple]) -> list[tuple]:
        processed = [self._process_response(response) for response in responses]
        self.data_service.update_responses(student_id, processed)
        return processed

    #--- orchestration --------------------------------------------------
    def run_diagnostics(self, student_id: str, responses: list[tuple],
                        match_id: str | None = None) -> dict[str, Any]:
        match_id = match_id or f"diagnostics-{uuid4()}"
        self.data_service.create_match(match_id, 'diagnostics', 1)

        old_prior_count = len(self.data_service.get_priors(student_id))
        processed = self.process_responses(student_id, responses)

        self.kt_engine.calibrate_priors(student_id)
        self.kt_engine.update_student_priors(
            student_id,
            [r[2] for r in processed],
            [0 if r[4] else 1 for r in processed],
        )
        self.kt_engine.update_content_gaps(student_id)

        # admin path: POST /diagnostics/run diagnoses on demand, whatever the
        # number of answers (matches wait for 100, see _complete_player)
        bd_result = self.bd_engine.diagnose_student(student_id, force=True)
        had_plan = bool(self.data_service.get_treatments(student_id))
        self._refresh_treatment_plan(student_id, had_plan)

        result = {
            'priorsWritten': max(len(self.data_service.get_priors(student_id)),
                                 old_prior_count),
            'treatmentPlanWritten': True,
        }
        log.info("diagnostics | student_id=%s diagnoses=%s -> %s",
                 student_id,
                 list(bd_result.get('diagnoses', [])) if bd_result is not None else None,
                 result)
        return result

    def complete_match(self, match: dict, *, response_match_ids=None) -> dict[str, Any]:
        player_ids = match.get('playerIds') or [match['studentId']]
        if len(player_ids) == 1:
            if response_match_ids is not None:
                return self._complete_player(player_ids[0], match['matchId'], match['answers'],
                                             response_match_ids=response_match_ids)
            return self._complete_player(
                player_ids[0], match['matchId'], match['answers'])

        results = {}
        for player_id in player_ids:
            answers = [
                answer for answer in match['answers']
                if (answer.get('studentId') or player_ids[0]) == player_id
            ]
            if answers:
                results[player_id] = self._complete_player(
                    player_id, match['matchId'], answers)
        return self._aggregate_completion(results)

    def _complete_player(self, student_id: str, match_id: str,
                         answers: list[dict], *, response_match_ids=None) -> dict[str, Any]:
        ids = response_match_ids if response_match_ids is not None else [match_id] * len(answers)
        responses = [self._dict_answer_tuple(a, mid) for a, mid in zip(answers, ids, strict=True)]

        priors_before = dict(self.data_service.get_priors(student_id))
        processed = self.process_responses(student_id, responses)

        self.kt_engine.update_student_priors(
            student_id,
            [r[2] for r in processed],
            [0 if r[4] else 1 for r in processed],
        )
        self.kt_engine.update_content_gaps(student_id)
        # the bandit learns from every completed match: reward = change in
        # mastery on each question's skills, before vs after this match
        self._reward_bandit(student_id, [r[2] for r in processed], priors_before)

        # BKT (above) runs after every match; the behavioral diagnosis waits
        # for 100 answers and then re-runs every 10 (should_diagnose)
        bd_result = self.bd_engine.diagnose_student(student_id)
        had_plan = bool(self.data_service.get_treatments(student_id))
        plan = self._refresh_treatment_plan(student_id, had_plan)

        priors_after = self.data_service.get_priors(student_id)
        delta_mastery = {
            skill: round(priors_after.get(skill, 0.0) - priors_before.get(skill, 0.0), 4)
            for skill in set(priors_before) | set(priors_after)
        }

        behavioral_scores = []
        if bd_result is not None:
            for key, value in bd_result.items():
                diag_key = _DIAG_KEYS.get(key)
                if diag_key is None or diag_key not in bd_result:
                    continue
                behavioral_scores.append({
                    'metric': key,
                    'value': None if self._is_nan(value) else round(float(value), 4),
                    'diagnosed': bool(bd_result[diag_key]),
                })

        constraints = self.selection_service._unwrap_treatments(
            plan or [], self.data_service.get_diagnoses(student_id))

        return {
            'deltaMastery': delta_mastery,
            'updatedPriors': {k: float(v) for k, v in priors_after.items()},
            'behavioralScores': behavioral_scores,
            'updatedTreatmentPlan': constraints,
        }

    def _reward_bandit(self, student_id: str, q_ids: list,
                       priors_before: dict) -> dict:
        try:
            return self.match_service.reward_match(
                student_id, q_ids, priors_before,
                dict(self.data_service.get_priors(student_id)))
        except Exception:
            # selection learning must never fail a match completion
            log.exception("bandit update failed | student_id=%s", student_id)
            return {}

    def _aggregate_completion(self, results: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if not results:
            return {
                'deltaMastery': {},
                'updatedPriors': {},
                'behavioralScores': [],
                'updatedTreatmentPlan': [],
            }
        behavioral_scores = []
        constraints = []
        seen_constraints = set()
        for player_id, result in results.items():
            for score in result['behavioralScores']:
                behavioral_scores.append({**score, 'studentId': player_id})
            for row in result['updatedTreatmentPlan']:
                key = repr(sorted(row.items()))
                if key not in seen_constraints:
                    seen_constraints.add(key)
                    constraints.append(row)
        return {
            'deltaMastery': self._mean_dict(result['deltaMastery'] for result in results.values()),
            'updatedPriors': self._mean_dict(result['updatedPriors'] for result in results.values()),
            'behavioralScores': behavioral_scores,
            'updatedTreatmentPlan': constraints,
        }

    @staticmethod
    def _mean_dict(dicts) -> dict[str, float]:
        buckets: dict[str, list[float]] = {}
        for values in dicts:
            for key, value in values.items():
                try:
                    buckets.setdefault(key, []).append(float(value))
                except (TypeError, ValueError):
                    continue
        return {key: round(sum(values) / len(values), 4)
                for key, values in buckets.items() if values}

    def create_match(self, student_id: str) -> tuple[list, list, list]:
        return self.match_service.set_match(student_id)

    def create_group_match(self, player_ids: list[str], group_size: int) -> list[dict]:
        return self.match_service.set_group_matches(player_ids, group_size)

    def _refresh_treatment_plan(self, student_id: str, had_plan: bool) -> list[dict]:
        if had_plan:
            return self.treatment_service.update_treatment_plan(student_id)
        return self.treatment_service.set_treatment_plan(student_id)

    #--- answer processing ---------------------------------------------
    def _process_response(self, response_data: tuple) -> tuple:
        (match_id, date, q_id, response, error, timeout, time,
         stress_triggers, hints_used, atag) = response_data

        result = self.data_service.get_question(q_id)
        question = result[0] if isinstance(result, list) and result else result
        if question is None:
            log.warning("_process_response: question %s not found", q_id)
            return response_data

        if error is None:
            error = self._calculate_error(question, response)
        atags = derive_atags(question, response, error)

        return (match_id, date, q_id, response, error, timeout, time,
                stress_triggers, hints_used, atags)

    @staticmethod
    def _dict_answer_tuple(answer: dict, match_id: str) -> tuple:
        response = answer.get('optionId')
        if response is None:
            response = answer.get('response')
        return (match_id,
                answer.get('date') or '',
                answer['questionId'],
                response,
                None,
                answer.get('timeOut', False),
                answer.get('responseTimeSeconds', 0.0),
                answer.get('stressTrigger', 0),
                answer.get('hintsUsed', 0),
                answer.get('answerTag'))

    @staticmethod
    def _is_nan(value) -> bool:
        try:
            import math
            return isinstance(value, float) and math.isnan(value)
        except (TypeError, ValueError):
            return False

    def _calculate_error(self, question, response) -> bool:
        source = getattr(question, 'atlas_source', None)
        if source is not None:
            from services.catalog.source import grade_source
            return not grade_source(source, response)
        question_type = getattr(question, 'question_type', 'mcq')
        normalized = str(question_type or 'mcq').strip().lower()

        if normalized in ('mcq', 'true_false'):
            option = resolve_option(question, response)
            return bool(option is not None and not option.is_correct)
        if normalized == 'ordering':
            return not self._check_ordering_correct(question, response)
        if normalized == 'matching':
            return not self._check_matching_correct(question, response)
        if normalized == 'fill_blank':
            return not self._check_fillblank_correct(question, response)
        if normalized == 'drag_drop':
            return not self._check_drag_drop_correct(question, response)
        return False

    def _check_ordering_correct(self, question, response) -> bool:
        if not isinstance(response, list):
            return False
        correct_order = [opt.content for opt in sorted(
            question.options, key=lambda x: getattr(x, 'display_order', 0))]
        return response == correct_order

    def _check_matching_correct(self, question, response) -> bool:
        if not isinstance(response, dict):
            return False
        left_items = response.get('left_items', [])
        right_items = response.get('right_items', [])
        for opt in question.options:
            if opt.is_correct:
                parts = str(opt.content).split(' - ')
                if len(parts) == 2:
                    correct_left, correct_right = parts[0].strip(), parts[1].strip()
                    for left, right in zip(left_items, right_items):
                        if left == correct_left and right != correct_right:
                            return False
        return True

    def _check_fillblank_correct(self, question, response) -> bool:
        if not isinstance(response, str):
            return False
        response_lower = response.lower().strip()
        for opt in question.options:
            if opt.is_correct:
                correct_answers = [a.strip().lower() for a in str(opt.content).split(',')]
                if response_lower in correct_answers:
                    return True
        return False

    def _check_drag_drop_correct(self, question, response) -> bool:
        if not isinstance(response, list):
            return False
        for opt in question.options:
            if opt.is_correct:
                correct_answers = [a.strip().lower() for a in str(opt.content).split(',')]
                response_lower = [str(r).lower().strip() for r in response]
                return response_lower == correct_answers
        return False
