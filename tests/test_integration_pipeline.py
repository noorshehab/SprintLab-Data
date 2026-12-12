from unittest.mock import MagicMock

import pytest

from services.Data_service import Data_Service
from services.LearningAnalytics import LearningAnalytics
from services.Match_Service import Match_Service
from services.Treatment_service import Treatment_Service
from services.question_bandit.MAB import ContextualBandit
from services.question_bandit.Question_Selection_service import Question_Selection_Service
from services.storage.memory import InMemoryRepository

SKILL_CLUSTERS = ['KC-BIO-01', 'KC-BIO-02', 'KC-PHYS-01', 'KC-PHYS-02']
BLOOM_LEVELS = ["Remember", "Understand", "Apply", "Analyze"]


def _seed_questions(ds):
    for i in range(40):
        ds.add_question(
            q_id=f'q{i}',
            difficulty_level=0.1 + (i % 9) / 10,
            p_t=0.1 + (i % 7) / 10,
            skill_cluster_id=SKILL_CLUSTERS[i % len(SKILL_CLUSTERS)],
            bloom_taxonomy_level=BLOOM_LEVELS[i % len(BLOOM_LEVELS)],
            cognitive_load_index=0.5 + (i % 3),
            cognitive_load=1 + (i % 4),
            options=_options(f'q{i}'),
        )


@pytest.fixture
def pipeline():
    data_service = Data_Service(repository=InMemoryRepository())
    treatment_service = Treatment_Service(data_service)
    selection_service = Question_Selection_Service(ContextualBandit(), data_service)
    match_service = Match_Service(selection_service, data_service)
    analytics = LearningAnalytics(
        data_service,
        kt_engine=MagicMock(),
        bd_engine=MagicMock(),
        treatment_service=treatment_service,
        selection_service=selection_service,
        match_service=match_service,
    )
    return data_service, treatment_service, match_service, analytics


def test_treatment_and_match_pipeline(pipeline):
    ds, treatment_service, match_service, _ = pipeline
    _seed_questions(ds)
    ds.add_student('S101')
    student = ds.get_student('S101')
    student.update_prior('KC-BIO-01', 0.25)
    student.update_content_gaps({'KC-BIO-01': 'Gap_Absence'})
    student.add_diagnosis('working_memory')

    treatment_service.set_treatment_plan('S101')
    treatment_service.update_treatment_plan('S101')
    assert student.get_treatments()

    questions, pre_hints, post_hints = match_service.set_match('S101')
    assert questions, 'the treated query must still serve questions'
    assert isinstance(pre_hints, list)
    assert post_hints == []

    #severe working-memory band (no history) caps cognitive load at 2
    plan = {(r['diagnosis_id'], r['question_attribute']): r['value']
            for r in student.get_treatments()}
    assert plan[('working_memory', 'cognitive_load')] == 2
    served = [item['q'] for item in questions]
    assert all(q.cognitive_load <= 2 for q in served)
    #the seeded pool has load 3-4 questions, so the cap really filtered
    assert any(q.cognitive_load > 2 for q in ds.list_questions())

    #Gap_Absence on KC-BIO-01 limits that skill to recall-level questions
    bio = [q for q in served if q.skill_cluster_id == 'KC-BIO-01']
    assert all(q.bloom_taxonomy_level in ('Remember', 'Understand') for q in bio)


def test_priors_update_reaches_bandit(pipeline):
    ds, _, match_service, _ = pipeline
    _seed_questions(ds)
    ds.add_student('S1')
    match_service.update('priors_updated', {
        'student_id': 'S1', 'questions': ['q0', 'q1'],
        'priors_before': {'KC-BIO-01': 0.5}, 'priors_after': {'KC-BIO-01': 0.75}})

    assert any(v['count'] > 0 for v in
               match_service.Q_S.Bandit.stats_by_context.values())


def test_full_response_loop_through_learning_analytics(pipeline):
    ds, _, _, analytics = pipeline
    _seed_questions(ds)
    ds.add_student('S_loop')
    student = ds.get_student('S_loop')

    class StubKT:
        def __init__(self):
            self.calibrated = []
            self.updated = []

        def calibrate_priors(self, sid):
            self.calibrated.append(sid)

        def update_student_priors(self, sid, q_ids, responses):
            self.updated.append(sid)
            prior = student.get_priors().get('KC-BIO-01', 0.5)
            student.update_prior('KC-BIO-01', min(0.99, prior + 0.05))

        def update_content_gaps(self, sid):
            pass

    kt = StubKT()
    analytics.kt_engine = kt
    analytics.bd_engine.diagnose_student.return_value = None

    for i in range(12):
        response = (None, '', f'q{i}', 1, None, False, 30.0, None, 0, None)
        analytics.add_student_response('S_loop', [response])

    assert kt.calibrated == ['S_loop']
    assert len(kt.updated) == 2
    history = student.get_priors_history()
    assert len(history) >= 1


def test_group_match_pipeline_builds_collective_profile(pipeline):
    ds, _, _, analytics = pipeline
    _seed_questions(ds)
    for i, student_id in enumerate(('S_G1', 'S_G2', 'S_G3')):
        ds.add_student(student_id)
        student = ds.get_student(student_id)
        student.update_prior('KC-BIO-01', 0.2 + i * 0.1)
        student.add_diagnosis('working_memory')
        student.add_diagnosis_record(
            f't{i}', {'working_memory': -2.5 + i * 0.1}, ['working_memory'])

    groups = analytics.create_group_match(['S_G1', 'S_G2', 'S_G3'], 2)

    assert len(groups) == 2
    assert sum(len(group['profile'].player_ids) for group in groups) == 3
    assert all(group['questions'] for group in groups)
    assert all(group['profile'].diagnoses == ('working_memory',)
               for group in groups)


def _options(q_id):
    """Two answer options, one correct: the selection serves only questions
    it can grade."""
    return [{'option_id': f'{q_id}-A', 'content': 'A', 'is_correct': True},
            {'option_id': f'{q_id}-B', 'content': 'B', 'is_correct': False}]
