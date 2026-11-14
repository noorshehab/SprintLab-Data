import pandas as pd
import pytest

from services.question_bandit.MAB import ContextualBandit
from services.question_bandit.Question_Selection_service import Question_Selection_Service


class FakeDataService:
    """Narrow Data_Service stand-in for selection tests."""

    def __init__(self, student, candidates):
        self.student = student
        self.candidates = candidates
        self.requests = []

    def get_student(self, student_id):
        self.requests.append(('get_student', student_id))
        return self.student

    def get_treatments(self, student_id):
        self.requests.append(('get_treatments', student_id))
        return self.student.get_treatments() if self.student else []

    def get_diagnoses(self, student_id):
        self.requests.append(('get_diagnoses', student_id))
        return self.student.get_diagnoses() if self.student else []

    def get_priors(self, student_id):
        self.requests.append(('get_priors', student_id))
        return self.student.get_priors() if self.student else {}

    def query(self, parameters):
        self.requests.append(('query', parameters))
        return self.candidates


@pytest.fixture
def bandit():
    return ContextualBandit()


def _make_question(q_id, skill_cluster_id, difficulty=0.5):
    from services.Entities import Question
    return Question(q_id=q_id, skill_cluster_id=skill_cluster_id,
                    difficulty_level=difficulty, p_g=0.1)


def test_unwrap_treatments_produces_conditions():
    treatments = [
        {'diagnosis_id': 'language', 'question_attribute': 'language_level',
         'query_operator': '==', 'value': 'Q1'},
        {'diagnosis_id': 'working_memory', 'question_attribute': 'cognitive_load',
         'query_operator': '<=', 'value': 1},
        {'diagnosis_id': 'KC-BIO-01', 'question_attribute': 'bloom_taxonomy_level',
         'query_operator': 'in', 'value': ['Remember']},
        {'diagnosis_id': 'flexibility', 'question_attribute': 'interleave',
         'query_operator': '==', 'value': 2},
        {'diagnosis_id': 'attention_span', 'question_attribute': 'interleave_difficult',
         'query_operator': '==', 'value': 1},
    ]
    svc = Question_Selection_Service(ContextualBandit(), FakeDataService(None, {}))
    conditions = svc._unwrap_treatments(
        treatments, ['language', 'working_memory'])

    assert {'Topic': 'general', 'Attribute': 'language_level',
            'Operator': '==', 'Threshold': 'Q1'} in conditions
    assert {'Topic': 'general', 'Attribute': 'cognitive_load',
            'Operator': '<=', 'Threshold': 1} in conditions
    assert {'Topic': 'KC-BIO-01', 'Attribute': 'bloom_taxonomy_level',
            'Operator': 'in', 'Threshold': ['Remember']} in conditions
    #ordering-only treatments never reach the query builder
    assert all(c['Attribute'] not in ('interleave', 'interleave_difficult') for c in conditions)
    assert len(conditions) == 3


def test_get_candidate_questions_queries_data_service():
    from services.Entities import student

    s = student('S1')
    data_service = FakeDataService(s, {})
    svc = Question_Selection_Service(ContextualBandit(), data_service)
    svc.get_candidate_questions('S1')

    assert any(item[0] == 'query' for item in data_service.requests)


def test_get_optimal_set_empty_candidates_returns_empty_frame():
    from services.Entities import student

    s = student('S1')
    svc = Question_Selection_Service(ContextualBandit(), FakeDataService(s, None))

    result = svc.get_optimal_set('S1')
    assert isinstance(result, pd.DataFrame)
    assert result.empty


def test_bandit_select_ranks_by_expected_reward(bandit):
    contexts = pd.DataFrame([
        {'q_id': 'q_low', 'skill_ids': ['KC-1'], 'difficulty': 0.9, 'learning': 0.9},
        {'q_id': 'q_high', 'skill_ids': ['KC-2'], 'difficulty': 0.1, 'learning': 0.1},
    ])
    student_context = {'id': 'S1', 'priors': {'KC-1': 0.1, 'KC-2': 0.9}}

    scores = bandit.select(student_context, contexts)

    # q_low: low prior on its skill + high difficulty/learning => highest reward
    assert scores.iloc[0]['q_id'] == 'q_low'


def test_bandit_select_handles_empty_contexts(bandit):
    empty = pd.DataFrame({'q_id': [], 'skill_ids': [], 'difficulty': [], 'learning': []})
    result = bandit.select({'id': 'S1', 'priors': {}}, empty)
    assert result.empty


def test_bandit_update_accumulates_rewards_per_context(bandit):
    contexts = pd.DataFrame([
        {'q_id': 'q1', 'skill_ids': ['KC-1'], 'difficulty': 0.5, 'learning': 0.5},
        {'q_id': 'q2', 'skill_ids': ['KC-1'], 'difficulty': 0.5, 'learning': 0.5},
    ])
    rewards = [0.2, 0.6]
    bandit.update({'id': 'S1', 'priors': {'KC-1': 0.5}}, contexts, rewards)

    key = round((1 - 0.5) * 0.5 * 0.5, 2)
    assert sorted(bandit.rewards_by_context[key]) == [0.2, 0.6]
