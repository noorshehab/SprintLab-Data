from __future__ import annotations
#the function that takes the first n responses and outputs priors for the skills and all their similar counterparts
#the call to predict

import pandas as pd
import numpy as np
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from services.question_defaults import bkt_params
from services.log_setup import get_logger
from services.answer_tagging import normalize_atags
from services.knowledge_tracing.BKT import next_response,update_prior
from collections import Counter, defaultdict
from math import ceil

log=get_logger('knowledge_tracing_engine')


class knowledge_tracing_engine:
    def __init__(self,data_service=None,calibration_window:int=10)->None:
        self.calibration_window:int = calibration_window
        self.data_service = data_service
        log.info("constructed knowledge_tracing_engine | calibration_window=%d data=%s",
                 calibration_window,type(data_service).__name__ if data_service else None)

    
    
    def _state(self, request_type: str, student_id: str, default=None):
        if self.data_service is None:
            return default
        getters = {
            'get_responses': self.data_service.get_responses,
            'get_priors': self.data_service.get_priors,
            'get_content_gaps': self.data_service.get_content_gaps,
        }
        getter = getters.get(request_type)
        value = getter(student_id) if getter else None
        return default if value is None else value

    def _get_question(self, q_id: str):
        if self.data_service is None:
            return None
        result = self.data_service.get_question(q_id)
        if isinstance(result, list):
            return result[0] if result else None
        return result

    def _get_responses(self, student_id: str) -> list:
        return self._state('get_responses', student_id, [])

    def _get_priors(self, student_id: str) -> dict:
        return self._state('get_priors', student_id, {})

    def _get_content_gaps(self, student_id: str) -> dict:
        return self._state('get_content_gaps', student_id, {})

    def calibrate_priors(self, student_id:str)->None:
        direct_correct_multiplier = 1.1
        direct_incorrect_multiplier = 0.90
        similar_correct_multiplier = 1.05
        similar_incorrect_multiplier = 0.95

        responses = self._get_responses(student_id)[: self.calibration_window]
        priors = self._get_priors(student_id)

        log.info("calibrate_priors | student_id=%s responses=%d",student_id,len(responses))
        for _, _, q_id, _, error, *_ in responses:
            question = self._get_question(q_id)
            if not question:
                continue
            correct = not bool(error)
            for kc_id in question.get_skills():
                prior = priors.get(kc_id, 0.5)
                if correct:
                    new_prior = prior * direct_correct_multiplier
                else:
                    new_prior = prior * direct_incorrect_multiplier

                new_prior = max(0.01, min(0.99, new_prior))
                log.debug("calibrate_priors | student_id=%s skill=%s prior %.3f -> %.3f (q_id=%s)",
                          student_id,kc_id,prior,new_prior,q_id)
                self.data_service.update_priors(student_id, kc_id, new_prior)
                priors[kc_id] = new_prior

                # apply proportional change to similar skills (with smaller multiplier)
                skill = self.data_service.get_skill(kc_id)
                if skill:
                    for sk in skill.get_similar():
                        if correct:
                            adjusted = prior * similar_correct_multiplier
                        else:
                            adjusted = prior * similar_incorrect_multiplier
                        adjusted = max(0.01, min(0.99, adjusted))
                        # update similar skill `sk` (not kc_id) via mediator
                        self.data_service.update_priors(student_id, sk, adjusted)
                        priors[sk] = adjusted
        log.info("calibrate_priors complete | student_id=%s skills=%d",
                 student_id,len(self._get_priors(student_id)))

    
    def update_student_priors(self,student_id:str,q_ids:list,responses:list)->None:
        #how do we update similar skills
        #take the %change in the prior for a kc for example +1% or -5% and apply to similar skills
        priors = self._get_priors(student_id)
        response_index=0
        improvements=defaultdict(list)
        for q_id in q_ids:
            question = self._get_question(q_id)
            
            if not question:
                response_index += 1
                continue
            response=responses[response_index]
            for kc_id in question.get_skills():
                prior = priors.get(kc_id, 0.5)
                # missing parameters (unenriched questions) -> neutral defaults
                new_prior = update_prior(prior, *bkt_params(question), response)
                new_prior = max(0.01, min(0.99, new_prior))
                log.debug("update_student_priors | student_id=%s skill=%s prior %.3f -> %.3f",
                          student_id,kc_id,prior,new_prior)
                self.data_service.update_priors(student_id, kc_id, new_prior)
                priors[kc_id] = new_prior
                perc_change = (new_prior - prior) / prior 
                self.update_similar_skills(student_id, kc_id, perc_change)

            response_index+=1
    
    def update_similar_skills(self, student_id:str, skill_id:str, percentage_change:float)->None:
        skill = self.data_service.get_skill(skill_id)
        if not skill:
            return
        priors = self._get_priors(student_id)
        
        for sk in skill.get_similar():
            old_prior=priors.get(sk, 0.5)
            updated = old_prior*(1+percentage_change)
            new_prior = max(0.01, min(0.99, updated))
            #write via mediator only - keeps repository persistence guaranteed
            self.data_service.update_priors(student_id, sk, new_prior)
    
    def predict_response(self, student_id:str, q_id:str)->tuple:
        question = self._get_question(q_id)
        if not question:
            raise KeyError(f"Question {q_id} not found")
        priors = self._get_priors(student_id)
        
        # Average priors across all KCs in the question
        avg_prior = np.mean([priors.get(kc_id, 0.5) for kc_id in question.get_skills()])
        
        guess, slip, _ = bkt_params(question)
        p_C, pred = next_response(avg_prior, guess, slip)
        log.debug("predict_response | student_id=%s q_id=%s avg_prior=%.3f p_C=%.3f",
                  student_id,q_id,avg_prior,p_C)
        return p_C, pred

    def update_content_gaps(self,student_id:str)->dict:
        """Gap_Absence	: mastery level below 0.25
            Gap_Prior : at the level of responses for the lesson a majority of questions with any prerequisite are answered incorrectly
            Gap_Concept: at the level of responses for the skill cluster questions with bloom_tax understand, apply, analyze,evaluate,create have higher error than remember
            then get the atags on responses for each skill cluster
            get the number of questions total for the skill cluster solved/total
            if an atag is in the errors more than  2*(1+solved/total) rounded up and the diagnosis conditions above are true
            insert a record into content gaps with skill cluster id and content_gap_type

        """
        priors = self._get_priors(student_id)
        responses = self._get_responses(student_id)
        if not priors and not responses:
            return {}

        higher_order_bloom = {
            "understand", "apply", "analyze", "analyse", "evaluate", "create",
        }
        question_cache = {}
        skill_stats = defaultdict(lambda: {
            "questions": {},
            "error_atags": [],
            "bloom_totals": Counter(),
            "bloom_errors": Counter(),
            "lesson_ids": set(),
        })
        lesson_prereq = defaultdict(lambda: {"total": 0, "errors": 0})

        for response in responses:
            _, _, q_id, _, error, _, _, _, _, atag = response
            if q_id not in question_cache:
                question_cache[q_id] = self._get_question(q_id)
            question = question_cache[q_id]
            if not question:
                continue

            skills = question.get_skills()
            if not skills:
                continue

            bloom = (getattr(question, "bloom_taxonomy_level", None) or "").strip().lower()
            lesson_id = getattr(question, "lesson_id", None)
            prereqs = list(getattr(
                getattr(question, "attrs", None), "prerequisite_concept_ids", []) or [])
            correct = not error

            if prereqs and lesson_id:
                lesson_prereq[lesson_id]["total"] += 1
                if not correct:
                    lesson_prereq[lesson_id]["errors"] += 1

            for skill_id in skills:
                stats = skill_stats[skill_id]
                stats["questions"][q_id] = correct
                stats["bloom_totals"][bloom] += 1
                if not correct:
                    stats["bloom_errors"][bloom] += 1
                    stats["error_atags"].extend(normalize_atags(atag))
                if lesson_id:
                    stats["lesson_ids"].add(lesson_id)

        content_gap_types = dict(self._get_content_gaps(student_id) or {})
        weak_skills = set()

        for skill_id, prior in priors.items():
            if prior >= 0.5:
                content_gap_types.pop(skill_id, None)
                continue

            weak_skills.add(skill_id)
            stats = skill_stats.get(skill_id)
            if not stats:
                continue

            total = len(stats["questions"])
            solved = sum(1 for correct in stats["questions"].values() if correct)
            threshold = ceil(2 * (1 + (solved / total if total else 0)))

            prior_gap = any(
                lesson_prereq[lesson_id]["total"] > 0
                and lesson_prereq[lesson_id]["errors"]
                > lesson_prereq[lesson_id]["total"] / 2
                for lesson_id in stats["lesson_ids"]
            )

            higher_total = sum(stats["bloom_totals"][b] for b in higher_order_bloom)
            higher_errors = sum(stats["bloom_errors"][b] for b in higher_order_bloom)
            remember_total = stats["bloom_totals"]["remember"]
            remember_errors = stats["bloom_errors"]["remember"]
            concept_gap = (
                higher_total > 0
                and remember_total > 0
                and higher_errors / higher_total > remember_errors / remember_total
            )

            condition_by_gap = {
                "Gap_Absence": prior < 0.25,
                "Gap_Prior": prior_gap,
                "Gap_Concept": concept_gap,
                "Gap_Misconception": True,
            }
            candidates = [
                (count, gap_type)
                for gap_type, count in Counter(stats["error_atags"]).items()
                if count > threshold and condition_by_gap.get(gap_type, False)
            ]
            if candidates:
                _, gap_type = max(candidates)
                content_gap_types[skill_id] = gap_type

        self.data_service.update_content_gaps(student_id, content_gap_types)
        log.info("update_content_gaps | student_id=%s weak_skills=%d gaps=%s",
                 student_id,len(weak_skills),content_gap_types)
        return content_gap_types
