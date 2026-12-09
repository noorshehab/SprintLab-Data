import json

import pandas as pd

from services.Entities import Option, Question
from services.LearningAnalytics import LearningAnalytics
from services.Data_service import Data_Service
from services.answer_tagging import (
    DISTRACTOR_IMPULSIVE,
    GAP_MISCONCEPTION,
    derive_atag,
    derive_atags,
    normalize_atags,
    option_atag,
    option_atags,
)
from services.behavioral_diagnosis.behavioral_diagnosis import impulsiveness_ratio
from services.data_ingestion.file_loader import load_questions_from_json
from services.storage.memory import InMemoryRepository
from services.storage.queries import QueryBuilder


def _question(question_type='mcq', options=None):
    return Question(
        q_id='q1',
        question_type=question_type,
        question_text='prompt',
        explanation='because',
        options=options or [],
    )


def test_option_diagnostics_retains_all_tags():
    option = Option(
        option_id='o1',
        content='wrong',
        is_correct=False,
        content_gap_type=GAP_MISCONCEPTION,
        distractor_impulsive=True,
    )
    assert option_atags(option) == [DISTRACTOR_IMPULSIVE, GAP_MISCONCEPTION]
    assert option_atag(option) == DISTRACTOR_IMPULSIVE


def test_derive_atags_only_for_tagged_mcq_errors():
    options = [
        Option(option_id='o1', content='correct', is_correct=True),
        Option(option_id='o2', content='wrong', is_correct=False,
               content_gap_type=GAP_MISCONCEPTION),
    ]
    question = _question(options=options)

    assert derive_atags(question, 1, True) == [GAP_MISCONCEPTION]
    assert derive_atag(question, 1, True) == GAP_MISCONCEPTION
    assert derive_atags(question, 0, True) == []
    assert derive_atags(question, 0, False) == []
    assert derive_atags(question, 1, False) == []


def test_derive_atag_returns_none_for_untagged_and_non_mcq():
    untagged = _question(options=[
        Option(option_id='o1', content='correct', is_correct=True),
        Option(option_id='o2', content='wrong', is_correct=False),
    ])
    assert derive_atag(untagged, 1, True) is None

    non_mcq = _question(question_type='ordering', options=[
        Option(option_id='o1', content='correct', is_correct=True,
               content_gap_type=GAP_MISCONCEPTION),
    ])
    assert derive_atag(non_mcq, 0, True) is None


def test_learning_analytics_error_inversion_and_atag():
    repo = InMemoryRepository()
    ds = Data_Service(repository=repo)
    analytics = LearningAnalytics(ds)

    ds.add_question(
        q_id='q1',
        skill_cluster_id='KC1',
        question_type='mcq',
        question_text='prompt',
        explanation='because',
        options=[
            Option(option_id='o1', content='correct', is_correct=True),
            Option(option_id='o2', content='wrong', is_correct=False,
                   content_gap_type=GAP_MISCONCEPTION),
        ],
    )

    correct = analytics._process_response((None, '', 'q1', 0, None, False, 1.0, 0, 0, 'ignored'))
    incorrect = analytics._process_response((None, '', 'q1', 1, None, False, 1.0, 0, 0, 'ignored'))

    assert correct[4] is False
    assert correct[9] == []
    assert incorrect[4] is True
    assert incorrect[9] == [GAP_MISCONCEPTION]


def test_loader_reads_nested_option_diagnostics(tmp_path):
    payload = {
        'questions': [{
            'question': {
                'en_question_ID': 'q1',
                'Type': '0',
                'Prompt': 'prompt',
                'Explanation': 'because',
            },
            'options': [
                {
                    'en_option_ID': 'q1_1',
                    'en_Option_Content': 'wrong',
                    'Is_Correct': False,
                    'Display_Order': 1,
                    'distractor_diagnostics': {
                        'Content_Gap_Type': 'Gap_Misconception',
                        'Distractor_Reading_Trap': False,
                        'Distractor_Impulsive': True,
                        'Prior_Skill_Reference': [],
                    },
                },
                {
                    'en_option_ID': 'q1_2',
                    'en_Option_Content': 'correct',
                    'Is_Correct': True,
                    'Display_Order': 2,
                    'distractor_diagnostics': {
                        'Content_Gap_Type': 'None',
                        'Distractor_Reading_Trap': False,
                        'Distractor_Impulsive': False,
                        'Prior_Skill_Reference': [],
                    },
                },
            ],
            'question_diagnostics': {},
        }],
    }
    path = tmp_path / 'questions.json'
    path.write_text(json.dumps(payload), encoding='utf-8')

    question = load_questions_from_json(path)[0]
    wrong, correct = question.options

    assert wrong.content_gap_type == GAP_MISCONCEPTION
    assert wrong.distractor_impulsive is True
    assert correct.content_gap_type is None
    assert correct.distractor_impulsive is False


def test_response_atags_are_stored_in_child_table():
    query_builder = QueryBuilder()
    response_sql, response_params = query_builder.build_upsert_response(
        match_id='m1',
        student_id='S1',
        question_id='q1',
        option_id='o2',
        error=True,
        time_out=False,
        response_time=1.0,
        stress_triggers=0,
        hints_used=0,
    )
    assert 'AnswerTag' not in str(response_sql)

    delete_sql, delete_params = query_builder.build_delete_response_atags(
        'm1', 'S1', 'q1')
    insert_sql, insert_params = query_builder.build_insert_response_atag(
        'm1', 'S1', 'q1', GAP_MISCONCEPTION)
    select_sql, _ = query_builder.build_get_response_atags('S1')

    assert 'ResponseAnswerTag' in str(delete_sql)
    assert delete_params['question_id'] == 'q1'
    assert 'ResponseAnswerTag' in str(insert_sql)
    assert insert_params['answer_tag'] == GAP_MISCONCEPTION
    assert 'ResponseAnswerTag' in str(select_sql)


def test_normalize_atags_accepts_legacy_scalar_and_deduplicates():
    assert normalize_atags('Gap_Prior') == ['Gap_Prior']
    assert normalize_atags(['Gap_Prior', 'Gap_Prior', '']) == ['Gap_Prior']
    assert normalize_atags(None) == []


def test_impulsiveness_ratio_uses_all_tags():
    df = pd.DataFrame({
        'atag': [DISTRACTOR_IMPULSIVE, None],
        'atags': [[DISTRACTOR_IMPULSIVE, GAP_MISCONCEPTION], [GAP_MISCONCEPTION]],
        'error': [1, 1],
    })
    assert impulsiveness_ratio(df) == 0.5