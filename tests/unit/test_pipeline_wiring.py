"""Wiring fixed on feature/engine-fixes: hints loaded from a database, the
language tags and time pressure the question pipeline stores, and the query
builder honouring a content gap's skill."""
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from services.Data_service import Data_Service
from services.Entities import PostHint, PreHint
from services.Interfaces import SigletonMeta
from services.storage.memory import InMemoryRepository
from services.storage.queries import QueryBuilder


def test_hints_loaded_from_the_database_have_their_text():
    """Rows loaded by SQLAlchemy skip __init__; get_text() raised
    AttributeError and GET /hints/pre returned 500 on staging."""
    engine = create_engine('sqlite://')
    PreHint.__table__.create(engine)
    with Session(engine) as session:
        session.add(PreHint('pre_language', 'Read carefully', 'language', 'language'))
        session.commit()
    with Session(engine) as session:
        hint = session.get(PreHint, 'pre_language')
        assert hint.get_text() == 'Read carefully'
        assert hint.get_id() == 'pre_language'
    assert hasattr(PostHint, '_init_on_load')


def _data_service():
    SigletonMeta._instances.clear()
    return Data_Service(repository=InMemoryRepository())


def test_untagged_question_gets_the_pipelines_language_tag():
    ds = _data_service()
    ds.add_question(q_id='q1', skill_cluster_id='s1', explanation='e',
                    question_text='Which of the following is NOT a property of metals?',
                    attrs={'logical_steps': 2, 'bloom_taxonomy_level': 'Remember'})
    q = ds.get_question('q1')[0]
    assert q.language_challenging
    assert q.language_challenge_type
    assert q.get_atts()['language_challenging'] is True


def test_supplied_language_tags_win_over_detection():
    ds = _data_service()
    ds.add_question(q_id='q1', skill_cluster_id='s1', explanation='e',
                    question_text='Which of the following is NOT a property of metals?',
                    attrs={'language_challenging': False})
    ds.add_question(q_id='q2', skill_cluster_id='s1', explanation='e',
                    question_text='What is the mass of the block?',
                    attrs={'language_challenging': True,
                           'language_challenge_type': 'Uncommon_Vocabulary'})
    q1, q2 = ds.get_question(['q1', 'q2'])
    assert not q1.language_challenging
    assert q2.language_challenging and q2.language_challenge_type == 'Uncommon_Vocabulary'


def test_every_question_gets_a_time_pressure_index():
    ds = _data_service()
    ds.add_question(q_id='q1', skill_cluster_id='s1', explanation='e',
                    question_text='Add 2 and 3.',
                    attrs={'logical_steps': 6, 'theoretical_solving_time': 20})
    assert ds.get_question('q1')[0].time_pressure_index in range(1, 6)


def test_mysql_query_limits_a_skill_topic_to_that_skill():
    sql, params = QueryBuilder().build_dynamic_question_query([
        {'Topic': 'general', 'Attribute': 'cognitive_load', 'Operator': '<=', 'Threshold': 2},
        {'Topic': 'SKILL_X', 'Attribute': 'bloom_taxonomy_level', 'Operator': 'in',
         'Threshold': ['Remember', 'Understand']},
    ])
    assert 'qc.SkillClusterID = :topic_1' in str(sql)
    assert params['topic_1'] == 'SKILL_X'
    assert 'topic_0' not in params
