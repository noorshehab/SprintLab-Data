"""Shared question-context construction for the bandit.

Single definition of the DataFrame schema the ContextualBandit expects;
Match_Service and Question_Selection_Service must not build their own.
"""
from __future__ import annotations
import pandas as pd

from services.question_defaults import fill_difficulties, p_g


def build_question_context(questions) -> pd.DataFrame:
    """Build the bandit context frame from question entities.

    Columns (the contract with MAB.select/update):
        q_id       - question id
        skill_ids  - list of skill-cluster ids the question tests
        difficulty - difficulty_level
        learning   - p_g (learning rate parameter)

    Questions not yet enriched (None difficulty / p_g) get neutral values:
    the median known difficulty of this set and the pipeline's default p_g
    (services/question_defaults.py), so the bandit can still rank them.
    """
    questions = [q for q in questions if q]
    difficulties = fill_difficulties(getattr(q, 'difficulty_level', None) for q in questions)
    rows = [{'q_id': q.id,
             'skill_ids': q.get_skills(),
             'difficulty': difficulty,
             'learning': p_g(q)}
            for q, difficulty in zip(questions, difficulties)]
    return pd.DataFrame(rows, columns=['q_id', 'skill_ids', 'difficulty', 'learning'])
