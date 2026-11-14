from __future__ import annotations
#mediator for the question bandit has an instance of the data service
import numpy as np
from datetime import datetime
from services.log_setup import get_logger
from services.Data_service import Data_Service
from services.question_bandit.Question_Selection_service import Question_Selection_Service
from services.question_bandit.context import build_question_context
from services.Interfaces import Subscriber
from services.treatment_schema import INTERLEAVE_ATTRIBUTE, ATTENTION_CREEP_ATTRIBUTE

log=get_logger('Match_Service')

class Match_Service(Subscriber):
    def __init__(self,Q_S:Question_Selection_Service,D_S:Data_Service)->None:
        self.Q_S=Q_S
        self.D_S=D_S
        log.info("constructed Match_Service | selection=%s data=%s",
                 type(Q_S).__name__,type(D_S).__name__)

    def update(self, event:str, event_data:dict)->None:
        # event_data: {'student_id': sid, 'questions': [qid1, qid2, ...]}
        sid = event_data.get('student_id')
        q_ids = event_data.get('questions', [])
        student = self.D_S.get_student(sid)
        if not student: return

        # 1. Collect Student Context
        student_context = {'id': sid, 'priors': self.D_S.get_priors(sid)}

        # 2. Collect Question Contexts
        q_objs = self.D_S.get_question(q_ids)
        q_contexts = build_question_context(q_objs)

        # 3. Compute Rewards from Priors History
        # Reward = mean percentage change in priors for skills in the question
        history = self.D_S.get_priors_history(sid, window=2)
        timestamps = sorted(history.keys())
        if len(timestamps) < 2: return
        
        # Last two snapshots to compute delta
        old_p, new_p = history[timestamps[-2]], history[timestamps[-1]]
        rewards = []
        for q in q_objs:
            if not q: 
                rewards.append(0.0)
                continue
            skills = q.get_skills()
            deltas = []
            for s in skills:
                o, n = old_p.get(s, 0.0), new_p.get(s, 0.0)
                deltas.append((n - o) / o if o != 0 else 0.0)
            rewards.append(np.mean(deltas) if deltas else 0.0)

        self.Q_S.update(student_context, q_contexts, rewards)
        log.info("bandit update | student_id=%s questions=%d rewards_absorbed=%d",
                 sid,len(q_contexts),len(rewards))

    def set_match(self,student_id:str)->tuple[list, list, list]:
        ideal_set=self.Q_S.get_optimal_set(student_id)
        student=self.D_S.get_student(student_id)
        if not student:
            return [], [], []
        diagnoses=self.D_S.get_diagnoses(student_id)

        pre_hints=[]
        seen_hints=set()
        for diagnosis_id in diagnoses:
            for hint in self.D_S.get_pre_hints_by_diagnosis(diagnosis_id):
                if hint.hint_id not in seen_hints:
                    seen_hints.add(hint.hint_id)
                    pre_hints.append(hint)

        #fetch all selected questions at once
        q_objs=self.D_S.get_question(ideal_set['q_id'].tolist())
        questions=[]
        for q in q_objs:
            if q:
                questions.append({'q':q,'difficulty':q.get_atts()['difficulty_level'],
                                  'unit':q.get_unit(),
                                  'skill_cluster_id':getattr(q,'skill_cluster_id',None),
                                  'lesson_id':getattr(q,'lesson_id',None)})


        #diagnosis-driven serving order, one helper per treatment:
        #flexibility blocks/interleaves the pool, then attention_span
        #re-orders within blocks (flexibility stays second-to-last) or the full pool
        treatments=self.D_S.get_treatments(student_id)
        
        order_applied:str='none'
        if self._get_treatment_value(treatments, 'flexibility', INTERLEAVE_ATTRIBUTE) is not None:
            questions, blocks = self._treat_flexibility(questions, treatments)
            order_applied=f'flexibility:level_{self._get_treatment_value(treatments, "flexibility", INTERLEAVE_ATTRIBUTE, 0)}'
            if self._get_treatment_value(treatments, 'attention_span', ATTENTION_CREEP_ATTRIBUTE) is not None:
                questions = self._treat_attention_span(questions, treatments, blocks)
                order_applied += f' + attention_span:creep_{self._get_treatment_value(treatments, "attention_span", ATTENTION_CREEP_ATTRIBUTE, 0)}'
        elif self._get_treatment_value(treatments, 'attention_span', ATTENTION_CREEP_ATTRIBUTE) is not None:
            questions = self._treat_attention_span(questions, treatments)
            order_applied=f'attention_span:creep_{self._get_treatment_value(treatments, "attention_span", ATTENTION_CREEP_ATTRIBUTE, 0)}'

        log.info("set_match | student_id=%s candidates=%d returned=%d diagnoses=%s order=%s",
                 student_id,len(ideal_set),len(questions),diagnoses,order_applied)
        return questions, pre_hints, []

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

        if blocks:
            blocked = {id(item) for block in blocks for item in block}
            out = [item for block in blocks for item in hard_first(block)]
            #questions in no block (random pool) keep their serving order
            out.extend(item for item in questions if id(item) not in blocked)
            return out
        ordered = hard_first(questions)
        if level <= 0 or len(ordered) <= level:
            return ordered
        head = ordered[:level]
        rest = ordered[level:]
        insert_at = min(len(rest), level)
        return rest[:insert_at] + head + rest[insert_at:]
