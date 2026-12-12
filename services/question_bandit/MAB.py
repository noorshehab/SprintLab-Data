#reward = (1 - mean(priors_for_skills)) * q_difficulty * q_learning
from __future__ import annotations
import math
import numpy as np
import pandas as pd
from services.log_setup import get_logger

log=get_logger('MAB')


def _context_key(predicted_reward: float) -> float:
    return round(float(predicted_reward), 2)


def _key_string(context_key: float) -> str:
    return f"{float(context_key):.2f}"


class ContextualBandit():
    """Global UCB-style contextual bandit.

    State is kept as online sufficient statistics per predicted-reward
    bucket: ``count``, ``mean`` and ``m2`` (sum of squared deviations).
    The bandit itself stays storage-agnostic; ``export_stats``/``load_stats``
    are the persistence boundary used by Question_Selection_Service.
    """

    def __init__(self, stats: dict[str, dict] | None = None) -> None:
        self.top_n:int=10
        self.stats_by_context: dict[float, dict[str, float | int]] = {}
        if stats:
            self.load_stats(stats)
        log.info("constructed ContextualBandit | top_n=%d known_contexts=%d",
                 self.top_n, len(self.stats_by_context))

    def load_stats(self, stats: dict[str, dict]) -> None:
        self.stats_by_context = {}
        for key, value in (stats or {}).items():
            context_key = _context_key(key)
            self.stats_by_context[context_key] = {
                'count': int(value.get('count', 0)),
                'mean': float(value.get('mean', 0.0)),
                'm2': float(value.get('m2', 0.0)),
            }

    def export_stats(self) -> dict[str, dict[str, float | int]]:
        return {
            _key_string(key): {
                'count': int(value.get('count', 0)),
                'mean': float(value.get('mean', 0.0)),
                'm2': float(value.get('m2', 0.0)),
            }
            for key, value in self.stats_by_context.items()
        }

    def _record(self, context_key: float, reward: float) -> None:
        reward = float(reward)
        if not math.isfinite(reward):
            return
        stats = self.stats_by_context.get(context_key)
        if stats is None:
            stats = {'count': 0, 'mean': 0.0, 'm2': 0.0}
            self.stats_by_context[context_key] = stats

        stats['count'] = int(stats['count']) + 1
        delta = reward - float(stats['mean'])
        stats['mean'] = float(stats['mean']) + delta / int(stats['count'])
        delta2 = reward - float(stats['mean'])
        stats['m2'] = float(stats['m2']) + delta * delta2

    def reward(self,priors:list,difficulty:float,learning:float)->float:
        return (1-np.mean(priors))*difficulty*learning

    def select(self,student_context:dict,question_contexts:pd.DataFrame)->pd.DataFrame:
        """
        student_context:{id:id,priors:{'skill1':prior1,'skill2':prior2}}
        question_contexts: DataFrame with columns q_id,difficulty,learning,skill_ids
        """
        if question_contexts is None or len(question_contexts)==0:
            log.info("select | student_id=%s no candidates -> empty selection",
                     student_context.get('id'))
            return pd.DataFrame({'q_id':[],'score':[]})

        scores=pd.DataFrame({
            'q_id':question_contexts['q_id'],
            'score':[-np.inf]*len(question_contexts)
        })

        for question in question_contexts.itertuples():
            skills=question.skill_ids
            student_skills=[student_context['priors'].get(skill,0.0) for skill in skills]
            predicted_reward=self.reward(student_skills,question.difficulty,question.learning)

            context_key=_context_key(predicted_reward)
            stats=self.stats_by_context.get(context_key)

            if stats and int(stats['count']) > 0:
                count=int(stats['count'])
                mean_actual=float(stats['mean'])
                std_actual=float(np.sqrt(max(0.0, float(stats['m2']) / count)))
            else:
                count=0
                mean_actual=predicted_reward
                std_actual=0.045

            sample_reward=np.random.normal(mean_actual,std_actual)

            confidence_bonus=1.96*std_actual/np.sqrt(max(1,count))
            upper_bound=sample_reward+confidence_bonus

            scores.loc[scores['q_id']==question.q_id,'score']=upper_bound

        selected=scores.sort_values('score',ascending=False)[['q_id']].head(self.top_n)
        best=scores['score'].max()
        log.info("select | student_id=%s scored=%d selected=%d best_score=%.3f "
                 "(known contexts=%d)",
                 student_context.get('id'),len(scores),len(selected),
                 best if np.isfinite(best) else float('-inf'),len(self.stats_by_context))
        return selected


    def update(self,student_context:dict,question_contexts:pd.DataFrame,rewards:list)->None:
        if question_contexts is None or len(question_contexts)==0:
            log.debug("update | nothing to absorb")
            return
        absorbed=0
        for question,reward in zip(question_contexts.itertuples(),rewards):
            skills=question.skill_ids
            student_skills=[student_context['priors'].get(skill,0.0) for skill in skills]
            predicted_reward=self.reward(student_skills,question.difficulty,question.learning)

            context_key=_context_key(predicted_reward)
            self._record(context_key, reward)
            absorbed+=1

        log.info("update | student_id=%s absorbed=%d reward(s) across %d context bucket(s) "
                 "| total observations=%d",
                 student_context.get('id'),absorbed,len(self.stats_by_context),
                 sum(int(v['count']) for v in self.stats_by_context.values()))
        return
