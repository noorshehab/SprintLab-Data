from __future__ import annotations
#mediator for the question bandit has an instance of the data service
import numpy as np
from datetime import datetime
from services.question_defaults import fill_difficulties
from services.log_setup import get_logger
from services.Data_service import Data_Service
from services.question_bandit.Question_Selection_service import Question_Selection_Service
from services.question_bandit.context import build_question_context
from services.Interfaces import Subscriber
from services.post_feedback.Post_Feedback import Post_Feedback
from services.MatchPlayersService import MatchPlayersService
from services.Treatment_service import Treatment_Service
from services.treatment_schema import INTERLEAVE_ATTRIBUTE, ATTENTION_CREEP_ATTRIBUTE

log=get_logger('Match_Service')

STRESS_POST_HINT_ID = 'post_stress'
STRESS_POST_HINT_TYPE = 'post_stress'
STRESS_POST_HINT_TEXT = "Keep going, You're still in this"
POST_HINT_TYPES = frozenset({STRESS_POST_HINT_TYPE})
WM_HINT_MIN_COGNITIVE_LOAD = 3


def _truthy(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {'true', '1', 'yes', 'y'}
    try:
        return bool(value)
    except (TypeError, ValueError):
        return False


def _number(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0

class Match_Service(Subscriber):
    def __init__(self,Q_S:Question_Selection_Service,D_S:Data_Service,
                 post_feedback:Post_Feedback|None=None,
                 match_players:MatchPlayersService|None=None)->None:
        self.Q_S=Q_S
        self.D_S=D_S
        self.post_feedback=post_feedback or Post_Feedback(D_S)
        self.match_players=match_players or MatchPlayersService(D_S)
        log.info("constructed Match_Service | selection=%s data=%s post_feedback=%s match_players=%s",
                 type(Q_S).__name__,type(D_S).__name__,
                 self.post_feedback.enabled,type(self.match_players).__name__)

    def update(self, event:str, event_data:dict)->None:
        # event_data: {'student_id', 'questions', 'priors_before', 'priors_after'}
        if event != 'priors_updated':
            return
        self.reward_match(event_data.get('student_id'),
                          event_data.get('questions', []),
                          event_data.get('priors_before') or {},
                          event_data.get('priors_after') or {})

    @staticmethod
    def question_reward(skills, priors_before:dict, priors_after:dict) -> float | None:
        """Mean change in mastery over the question's skills, from before the
        match to after it (same 0-1 scale as the bandit's predicted reward).
        A skill without a value on both sides is left out instead of being
        read as 0; a question with no such skill gives no reward."""
        changes = [float(priors_after[s]) - float(priors_before[s])
                   for s in skills if s in priors_before and s in priors_after]
        return float(np.mean(changes)) if changes else None

    def reward_match(self, student_id:str, q_ids:list,
                     priors_before:dict, priors_after:dict) -> dict:
        """Feed the bandit one reward per question the student answered in a
        match. The context is the student's mastery when the questions were
        chosen (before the match). Returns {q_id: reward}."""
        if not student_id or not q_ids or not self.D_S.get_student(student_id):
            return {}
        q_objs = self.D_S.get_question(list(dict.fromkeys(q_ids)))
        if not isinstance(q_objs, list):
            q_objs = [q_objs]
        kept, rewards = [], []
        for q in q_objs:
            if not q:
                continue
            reward = self.question_reward(q.get_skills(), priors_before, priors_after)
            if reward is None:
                continue
            kept.append(q)
            rewards.append(reward)
        if not kept:
            log.info("bandit update skipped | student_id=%s no question with a before/after mastery",
                     student_id)
            return {}
        self.Q_S.update({'id': student_id, 'priors': dict(priors_before)},
                        build_question_context(kept), rewards)
        log.info("bandit update | student_id=%s questions=%d mean_reward=%.4f",
                 student_id, len(kept), float(np.mean(rewards)))
        return {q.id: r for q, r in zip(kept, rewards)}

    def set_match(self,student_id:str)->tuple[list, list, list]:
        ideal_set=self.Q_S.get_optimal_set(student_id)
        student=self.D_S.get_student(student_id)
        if not student:
            return [], [], []
        diagnoses=self.D_S.get_diagnoses(student_id)
        pre_hints=self._pre_hints(diagnoses)
        questions=self._build_questions(ideal_set)
        treatments=self.D_S.get_treatments(student_id)
        questions, order_applied, blocks=self._apply_order_with_blocks(questions, treatments)
        self._place_pre_hints(questions, diagnoses, pre_hints, blocks)

        post_hints = self.post_feedback.generate(
            student_id, [item['q'] for item in questions], diagnoses)
        post_hints = post_hints + self._static_post_hints(diagnoses)

        log.info("set_match | student_id=%s candidates=%d returned=%d diagnoses=%s order=%s post_hints=%d",
                 student_id,len(ideal_set),len(questions),diagnoses,order_applied,
                 len(post_hints))
        return questions, pre_hints, post_hints

    def set_match_for_profile(self, profile)->tuple[list, list, list]:
        treatments = Treatment_Service(self.D_S).build_plan_for_profile(profile)
        ideal_set = self.Q_S.get_optimal_set_for_profile(profile, treatments)
        diagnoses = list(profile.diagnoses)
        pre_hints = self._pre_hints(diagnoses)
        questions = self._build_questions(ideal_set)
        questions, order_applied, blocks = self._apply_order_with_blocks(questions, treatments)
        self._place_pre_hints(questions, diagnoses, pre_hints, blocks)
        context_id = self._profile_key(profile)
        post_hints = self.post_feedback.generate(
            context_id, [item['q'] for item in questions], diagnoses)
        post_hints = post_hints + self._static_post_hints(diagnoses)

        log.info("set_match_for_profile | players=%s candidates=%d returned=%d diagnoses=%s order=%s post_hints=%d",
                 list(profile.player_ids),len(ideal_set),len(questions),diagnoses,
                 order_applied,len(post_hints))
        return questions, pre_hints, post_hints

    def set_group_matches(self, player_ids: list[str], group_size: int) -> list[dict]:
        results = []
        for profile in self.match_players.match_players(player_ids, group_size):
            questions, pre_hints, post_hints = self.set_match_for_profile(profile)
            results.append({
                'profile': profile,
                'questions': questions,
                'pre_hints': pre_hints,
                'post_hints': post_hints,
            })
        log.info("set_group_matches | players=%d groups=%d group_size=%d",
                 len(player_ids), len(results), group_size)
        return results

    def _pre_hints(self, diagnoses) -> list:
        pre_hints=[]
        seen_hints=set()
        for diagnosis_id in diagnoses:
            for hint in self.D_S.get_pre_hints_by_diagnosis(diagnosis_id):
                if getattr(hint, 'hint_type', None) in POST_HINT_TYPES:
                    continue  # static post-feedback rows share the table
                if hint.hint_id not in seen_hints:
                    seen_hints.add(hint.hint_id)
                    pre_hints.append(hint)
        return pre_hints

    def _build_questions(self, ideal_set) -> list:
        q_objs=[q for q in self.D_S.get_question(ideal_set['q_id'].tolist()) if q]
        # unenriched questions (None difficulty) order as the match's median
        difficulties=fill_difficulties(q.get_atts().get('difficulty_level') for q in q_objs)
        questions=[]
        for q, difficulty in zip(q_objs, difficulties):
            if q:
                questions.append({'q':q,'difficulty':difficulty,
                                  'unit':q.get_unit(),
                                  'skill_cluster_id':getattr(q,'skill_cluster_id',None),
                                  'lesson_id':getattr(q,'lesson_id',None)})
        return questions

    #--- pre-hint placement -------------------------------------------------
    def _place_pre_hints(self, questions, diagnoses, pre_hints, blocks=None) -> None:
        """Attach pre-hint ids to the questions they should appear before.

        - flexibility: first question of each new block once a block ends
        - language: questions flagged language_challenging
        - working_memory: questions with cognitive_load >= WM_HINT_MIN_COGNITIVE_LOAD
        - impulsiveness: questions with a distractor_impulsive option
        The match-level pre_hints list is left untouched for older clients.
        """
        diagnosis_set = set(diagnoses or [])
        hint_ids: dict[str, list[str]] = {}
        for hint in pre_hints or []:
            diagnosis = getattr(hint, 'diagnosis', None)
            if diagnosis in diagnosis_set:
                hint_ids.setdefault(diagnosis, []).append(hint.hint_id)

        block_of = {}
        for index, block in enumerate(blocks or []):
            for item in block:
                block_of[id(item)] = index

        seen_groups = set()
        prev_group = None
        for position, item in enumerate(questions):
            q = item.get('q')
            ids: list[str] = []
            if 'flexibility' in hint_ids and block_of:
                group = block_of.get(id(item), 'pool')
                if position > 0 and group != prev_group and group not in seen_groups:
                    ids.extend(hint_ids['flexibility'])
                seen_groups.add(group)
                prev_group = group
            if 'language' in hint_ids and _truthy(getattr(q, 'language_challenging', False)):
                ids.extend(hint_ids['language'])
            if 'working_memory' in hint_ids and _number(
                    getattr(q, 'cognitive_load', 0)) >= WM_HINT_MIN_COGNITIVE_LOAD:
                ids.extend(hint_ids['working_memory'])
            if 'impulsiveness' in hint_ids and any(
                    _truthy(getattr(opt, 'distractor_impulsive', False))
                    for opt in (getattr(q, 'options', None) or [])):
                ids.extend(hint_ids['impulsiveness'])
            item['pre_hint_ids'] = list(dict.fromkeys(ids))

    #--- static post-feedback -------------------------------------------------
    def _static_post_hints(self, diagnoses) -> list[dict]:
        """Non-LLM post-feedback shown after any incorrect answer."""
        if 'stress' not in set(diagnoses or []):
            return []
        text = STRESS_POST_HINT_TEXT
        hint_id = STRESS_POST_HINT_ID
        for hint in self.D_S.get_pre_hints_by_diagnosis('stress') or []:
            if getattr(hint, 'hint_type', None) == STRESS_POST_HINT_TYPE:
                text, hint_id = hint.get_text(), hint.hint_id
                break
        return [{
            'hintId': hint_id,
            'questionId': None,
            'pipelineType': STRESS_POST_HINT_TYPE,
            'diagnosis': 'stress',
            'trigger': 'incorrect',
            'optionId': None,
            'callout': '',
            'editedExplanation': '',
            'text': text,
            'response': {},
        }]

    def _apply_order(self, questions, treatments):
        questions, order_applied, _ = self._apply_order_with_blocks(questions, treatments)
        return questions, order_applied

    def _apply_order_with_blocks(self, questions, treatments):
        order_applied:str='none'
        blocks = []
        if self._get_treatment_value(treatments, 'flexibility', INTERLEAVE_ATTRIBUTE) is not None:
            questions, blocks = self._treat_flexibility(questions, treatments)
            order_applied=f'flexibility:level_{self._get_treatment_value(treatments, "flexibility", INTERLEAVE_ATTRIBUTE, 0)}'
            if self._get_treatment_value(treatments, 'attention_span', ATTENTION_CREEP_ATTRIBUTE) is not None:
                questions = self._treat_attention_span(questions, treatments, blocks)
                order_applied += f' + attention_span:creep_{self._get_treatment_value(treatments, "attention_span", ATTENTION_CREEP_ATTRIBUTE, 0)}'
        elif self._get_treatment_value(treatments, 'attention_span', ATTENTION_CREEP_ATTRIBUTE) is not None:
            questions = self._treat_attention_span(questions, treatments)
            order_applied=f'attention_span:creep_{self._get_treatment_value(treatments, "attention_span", ATTENTION_CREEP_ATTRIBUTE, 0)}'
        return questions, order_applied, blocks

    @staticmethod
    def _profile_key(profile) -> str:
        return 'group:' + ','.join(sorted(profile.player_ids))

    #--- per-treatment implementation helpers ------------------------------
    def _get_treatment_value(self, treatments, diagnosis_id, attribute, default=None):
        for row in treatments or []:
            if str(row.get('diagnosis_id')) == diagnosis_id and row.get('question_attribute') == attribute:
                return row.get('value')
        return default

    #--- order treatments ------------------------------
    #add the prehint 
    def _treat_flexibility(self, questions, treatments):
        """Block practice: group questions into same-skill (or same-lesson)
        blocks, then interleave as the interleave level escalates."""
        level = self._get_treatment_value(treatments, 'flexibility', INTERLEAVE_ATTRIBUTE, 0)
        try:
            level = int(level or 0)
        except (TypeError, ValueError):
            level = 0
        blocks, random_pool = self._build_flexibility_blocks(questions)
        if not blocks:
            return list(questions), []
        return self._interleave_blocks(blocks, random_pool, level), blocks

    def _build_flexibility_blocks(self, questions):
        """Skill cluster blocks of 3-10, lesson fallback for small clusters.

        Returns (blocks, random_pool); blocks are ordered by first
        appearance in the input order, questions within a block keep input order.
        """
        def key(item, field):
            return getattr(item.get('q'), field, None) if item.get('q') else item.get(field)

        order = {id(item): i for i, item in enumerate(questions)}
        remaining = list(questions)
        blocks = []

        def harvest(field):
            nonlocal remaining
            groups = {}
            for item in remaining:
                value = key(item, field)
                if value is None:
                    continue
                groups.setdefault(str(value), []).append(item)
            taken = []
            for value, items in groups.items():
                if len(items) >= 3:
                    blocks.append(items)
                    taken.extend(items)
            taken_ids = {id(item) for item in taken}
            remaining = [item for item in remaining if id(item) not in taken_ids]

        harvest('skill_cluster_id')
        harvest('lesson_id')
        blocks.sort(key=lambda block: min(order[id(item)] for item in block))
        return blocks, remaining

    def _interleave_blocks(self, blocks, random_pool, level):
        """level 0: blocks in order, random pool last.
        level 1/2: 1/2 random questions between blocks.
        level 3+: round-robin across blocks (full interleaving)."""
        random_pool = list(random_pool)
        blocks = [list(block) for block in blocks]
        if level <= 0:
            out = [item for block in blocks for item in block]
            out.extend(random_pool)
            return out
        if level < 3:
            separators = level * (len(blocks) - 1)
            take = []
            while len(take) < separators and random_pool:
                take.append(random_pool.pop(0))
            while len(take) < separators:
                biggest = max(blocks, key=len, default=None)
                if biggest is None or len(biggest) <= 3:
                    break
                take.append(biggest.pop())
            out = []
            sep = 0
            for i, block in enumerate(blocks):
                out.extend(block)
                if i < len(blocks) - 1:
                    out.extend(take[sep:sep + level])
                    sep += level
            out.extend(random_pool)
            return out
        #level 3: round-robin across blocks, then random pool round-robin too
        groups = list(blocks) + ([random_pool] if random_pool else [])
        out = []
        while any(groups):
            for group in groups:
                if group:
                    out.append(group.pop(0))
        return out

    def _treat_attention_span(self, questions, treatments, blocks=None):
        """Difficulty (1-5) hardest first. Creep level lets the N hardest
        questions drift N positions later in the pool. With flexibility
        active, each block is ordered hardest first and block order is kept."""
        level = self._get_treatment_value(treatments, 'attention_span', ATTENTION_CREEP_ATTRIBUTE, 0)
        try:
            level = int(level or 0)
        except (TypeError, ValueError):
            level = 0

        def hard_first(items):
            return sorted(items, key=lambda item: item.get('difficulty') or 0, reverse=True)

        def creep(ordered):
            if level <= 0 or len(ordered) <= level:
                return ordered
            head = ordered[:level]
            rest = ordered[level:]
            insert_at = min(len(rest), level)
            return rest[:insert_at] + head + rest[insert_at:]

        if blocks:
            blocked = {id(item) for block in blocks for item in block}
            out = []
            for block in blocks:
                out.extend(creep(hard_first(block)))
            #questions in no block (random pool) keep their serving order
            out.extend(item for item in questions if id(item) not in blocked)
            return out
        return creep(hard_first(questions))
