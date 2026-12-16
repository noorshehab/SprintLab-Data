"""Deploy-time scripts and the SqlAlchemy repository against a real MySQL.

Runs the same steps as the staging deploy (migration -> indexes ->
procedures -> seed_diagnostic_thresholds -> seed_pre_hints), on an empty
database and on one created with the original DiagnosticThresholds layout,
then round-trips data through the production repository.
"""
from __future__ import annotations

import time

import pytest

from services.behavioral_diagnosis.behavioral_diagnosis import DEFAULT_PARAMETERS
from services.storage.scripts import (
    indexes, migration, procedures, seed_diagnostic_thresholds, seed_pre_hints)

pytestmark = pytest.mark.mysql

CURRENT_THRESHOLD_COLUMNS = {
    'DiagnosisVersionID', 'DiagnosisID', 'DiagnosisName', 'Mean', 'Std',
    'SampleSize', 'Threshold', 'TestType', 'ValidFrom', 'ValidTo', 'Current'}

#the layout the first migration created (commit ba403cc)
ORIGINAL_THRESHOLDS_DDL = """
    CREATE TABLE `DiagnosticThresholds` (
        `DiagnosisVersionID` VARCHAR(64) PRIMARY KEY,
        `DiagnosisID` VARCHAR(64) NOT NULL,
        `DiagnosisName` VARCHAR(128) NOT NULL,
        `Threshold` FLOAT NOT NULL,
        `ValidFrom` DATETIME DEFAULT CURRENT_TIMESTAMP,
        `ValidTo` DATETIME NULL,
        `Current` BOOLEAN DEFAULT TRUE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""


def _deploy(cfg):
    kwargs = dict(host=cfg.host, user=cfg.user, password=cfg.password,
                  port=cfg.port, db_name=cfg.db_name)
    migration.run_migration(**kwargs)
    indexes.create_indexes(**kwargs)
    procedures.create_scd2_stored_procedures(**kwargs)
    procedures.create_student_scd_procedures(**kwargs)
    seed_diagnostic_thresholds.seed_diagnostic_thresholds(**kwargs)
    seed_pre_hints.seed_pre_hints(**kwargs)


def _rows(cfg, sql, args=()):
    conn = cfg.connect()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, args)
            return cursor.fetchall()
    finally:
        conn.close()


def _columns(cfg, table):
    return {row['COLUMN_NAME'] for row in _rows(
        cfg, "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
             "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (cfg.db_name, table))}


def _assert_seeded(cfg):
    current = _rows(cfg, "SELECT DiagnosisID, COUNT(*) n FROM DiagnosticThresholds "
                         "WHERE Current = TRUE GROUP BY DiagnosisID")
    assert {r['DiagnosisID']: r['n'] for r in current} == {d: 1 for d in DEFAULT_PARAMETERS}
    hints = {r['hint_id']: r for r in _rows(cfg, "SELECT * FROM pre_hints")}
    assert set(hints) == {h['hint_id'] for h in seed_pre_hints.PRE_HINTS}
    assert hints['post_stress']['hint_type'] == 'post_stress'


def test_deploy_steps_on_empty_database(test_db):
    _deploy(test_db)
    assert _columns(test_db, 'DiagnosticThresholds') == CURRENT_THRESHOLD_COLUMNS
    _assert_seeded(test_db)


def test_deploy_steps_are_idempotent(test_db):
    _deploy(test_db)
    versions = _rows(test_db, "SELECT COUNT(*) n FROM DiagnosticThresholds")[0]['n']
    _deploy(test_db)
    assert _rows(test_db, "SELECT COUNT(*) n FROM DiagnosticThresholds")[0]['n'] == versions
    _assert_seeded(test_db)


def test_deploy_upgrades_original_thresholds_layout(test_db, create_database):
    create_database(test_db.db_name)
    conn = test_db.connect()
    try:
        with conn.cursor() as cursor:
            cursor.execute(ORIGINAL_THRESHOLDS_DDL)
            cursor.execute(
                "INSERT INTO DiagnosticThresholds (DiagnosisVersionID, DiagnosisID, "
                "DiagnosisName, Threshold) VALUES ('legacy-1', 'stress', 'Stress', 2.0)")
    finally:
        conn.close()

    _deploy(test_db)

    assert _columns(test_db, 'DiagnosticThresholds') == CURRENT_THRESHOLD_COLUMNS
    legacy = _rows(test_db, "SELECT * FROM DiagnosticThresholds "
                            "WHERE DiagnosisVersionID='legacy-1'")[0]
    assert legacy['TestType'] == 'threshold'
    # identical to the seed's stress row, so it stays current: nothing lost
    assert legacy['Current'] == 1
    _assert_seeded(test_db)


def test_repository_round_trip(test_db):
    _deploy(test_db)
    from services.Entities import PostHint
    from services.storage.mysql_repo import SqlAlchemyRepository

    repo = SqlAlchemyRepository()

    repo.add_student('S1')
    assert repo.get_student('S1') is not None

    repo.add_skill('KC-1', ['KC-2'], lesson_id='L1', unit_id='U1')
    repo.add_skill('KC-2', [], lesson_id='L1', unit_id='U1')
    assert repo.get_skill('KC-1').get_similar() == ['KC-2']

    repo.add_question(
        q_id='q1', skill_cluster_id='KC-1', question_text='What is 2 + 2?',
        explanation='Add the numbers.', question_type='mcq', unit_id='U1',
        lesson_id='L1', options=[
            {'option_id': 'q1-A', 'content': '4', 'is_correct': True, 'display_order': 0},
            {'option_id': 'q1-B', 'content': '22', 'is_correct': False, 'display_order': 1,
             'distractor_impulsive': True, 'misconception_tag': 'concatenates'},
        ])
    question = repo.get_question(['q1'])[0]
    assert question is not None and question.explanation == 'Add the numbers.'
    assert {o.option_id: o.distractor_impulsive for o in question.options} == {
        'q1-A': False, 'q1-B': True}

    repo.update_priors('S1', 'KC-1', 0.42)
    assert repo.get_priors('S1')['KC-1'] == pytest.approx(0.42)
    #on MySQL, history = the expired versions written by
    #sp_record_student_mastery; add_priors_history is a no-op
    repo.add_priors_history('S1', '2026-01-01T00:00:00', {'KC-1': 0.42})
    assert repo.get_priors_history('S1') == {}
    time.sleep(1.1)  # see test_priors_updates_in_the_same_second_keep_history
    repo.update_priors('S1', 'KC-1', 0.55)
    assert repo.get_priors('S1')['KC-1'] == pytest.approx(0.55)
    history = repo.get_priors_history('S1')
    assert [snapshot['KC-1'] for snapshot in history.values()] == [pytest.approx(0.42)]

    repo.create_match('m1', 'match', 1)
    repo.update_responses('S1', [
        ('m1', '2026-01-01T00:00:00', 'q1', 'q1-B', True, False, 3.5, 1, 0,
         ['Distractor_Impulsive'])])
    assert repo.count_responses('S1') == 1
    record = repo.get_response_records('S1')[0]
    assert record['questionId'] == 'q1' and bool(record['error']) is True

    repo.add_diagnosis('S1', ['stress', 'attention_span'],
                       deltas={'stress': 3.0, 'attention': 2.0},
                       timestamp='2026-01-01T00:00:01')
    assert set(repo.get_diagnoses('S1')) == {'stress', 'attention_span'}
    #history holds every run, the current one included, with engine-named deltas
    history = repo.get_diagnoses_history('S1')
    assert [set(h['diagnoses']) for h in history] == [{'stress', 'attention_span'}]
    assert history[-1]['deltas'] == {'stress': 3.0, 'attention': 2.0}
    assert repo.get_diagnosis('S1')['attention_span'] == pytest.approx(2.0)
    #a later run replaces the current set; history keeps both runs
    repo.add_diagnosis('S1', ['language'], deltas={'language': -0.3, 'attention': float('nan')},
                       timestamp='2026-01-01T00:00:02')
    assert repo.get_diagnoses('S1') == ['language']
    history = repo.get_diagnoses_history('S1')
    assert [h['diagnoses'] for h in history][-1] == ['language']
    assert len(history) == 2 and history[-1]['deltas']['attention'] is None
    assert repo.get_last_diagnosis_timestamp('S1') == history[-1]['timestamp']

    thresholds = repo.get_diagnostic_thresholds()
    assert thresholds['stress']['threshold'] == pytest.approx(2.0)
    assert thresholds['attention_span']['mean'] == pytest.approx(-0.3651, abs=1e-4)
    assert thresholds['attention_span']['test_type'] == 'ci'

    repo.create_treatment('S1', 'working_memory', 'cognitive_load', '<=', 2)
    assert [(t['diagnosis_id'], t['value']) for t in repo.get_treatments('S1')] == [
        ('working_memory', 2)]
    repo.replace_treatments('S1', [{'diagnosis_id': 'flexibility',
                                    'question_attribute': 'interleave',
                                    'query_operator': '==', 'value': 0}])
    assert [t['diagnosis_id'] for t in repo.get_treatments('S1')] == ['flexibility']

    hints = repo.get_pre_hints_by_diagnosis('language')
    assert [h.hint_id for h in hints] == ['pre_language']
    #loaded rows used to lack their text: GET /hints/pre returned 500
    assert hints[0].get_text() == 'Read the question carefully. Every word matters'
    assert repo.get_pre_hint('post_stress').hint_type == 'post_stress'

    repo.add_post_hint(PostHint('ph-1', 'Count carefully', 'q1', 0))
    assert [h.hint_id for h in repo.get_post_hints_by_question('q1')] == ['ph-1']

    repo.upsert_post_feedback('k' * 64, 'misconception', 'v1', 'test-model', 'q1',
                              'q1-B', {'text': 'hello'})
    cached = repo.get_post_feedback('k' * 64)
    assert cached['pipeline_type'] == 'misconception'


@pytest.mark.xfail(strict=True, reason=(
    'sp_record_student_mastery keys versions by a DATETIME (seconds) '
    'timestamp; a second update in the same second hits ON DUPLICATE KEY '
    'and overwrites the expired row, so that version never reaches history. '
    'KT updates priors many times per second.'))
def test_priors_updates_in_the_same_second_keep_history(test_db):
    _deploy(test_db)
    from services.storage.mysql_repo import SqlAlchemyRepository

    repo = SqlAlchemyRepository()
    repo.add_student('S1')
    repo.add_skill('KC-1', [], lesson_id='L1', unit_id='U1')
    repo.update_priors('S1', 'KC-1', 0.42)
    repo.update_priors('S1', 'KC-1', 0.55)

    assert repo.get_priors('S1')['KC-1'] == pytest.approx(0.55)
    history = repo.get_priors_history('S1')
    assert [snapshot['KC-1'] for snapshot in history.values()] == [pytest.approx(0.42)]

def test_latest_diagnosis_deltas_reach_treatment_bands(test_db):
    """Was a strict xfail: history returned only expired versions and deltas
    were stored under the diagnosis id (attention_span) instead of the
    engine's name (attention), so the bands fell back to severe."""
    _deploy(test_db)
    from services.Data_service import Data_Service
    from services.Interfaces import SigletonMeta
    from services.Treatment_service import Treatment_Service
    from services.storage.mysql_repo import SqlAlchemyRepository

    SigletonMeta._instances.clear()
    ds = Data_Service(repository=SqlAlchemyRepository())
    ds.add_student('S1')
    # engine-shaped deltas: an attention value 1.5 std under the cutoff is a
    # moderate case (not severe)
    ds.add_diagnosis('S1', ['attention_span'],
                     deltas={'attention': -0.76, 'stress_ratio': 1.0},
                     timestamp='2026-01-01T00:00:00')

    plan = Treatment_Service(ds).set_treatment_plan('S1')
    creep = next(r['value'] for r in plan if r['diagnosis_id'] == 'attention_span')
    SigletonMeta._instances.clear()
    assert creep == 2  # moderate; the severe fallback gives 0

def test_content_gaps_clear_and_gap_topic_limits_its_skill(test_db):
    _deploy(test_db)
    from services.storage.mysql_repo import SqlAlchemyRepository

    repo = SqlAlchemyRepository()
    repo.add_student('S1')
    for skill in ('KC-1', 'KC-2'):
        repo.add_skill(skill, [], lesson_id='L1', unit_id='U1')
        for bloom in ('Remember', 'Apply'):
            repo.add_question(
                q_id=f'{skill}-{bloom}', skill_cluster_id=skill, question_text='t',
                explanation='e', question_type='mcq', unit_id='U1', lesson_id='L1',
                attrs={'bloom_taxonomy_level': bloom})
        repo.update_priors('S1', skill, 0.1)

    repo.update_content_gaps('S1', {'KC-1': 'Gap_Absence', 'KC-2': 'Gap_Absence'})
    assert repo.get_content_gaps('S1') == {'KC-1': 'Gap_Absence', 'KC-2': 'Gap_Absence'}
    #KC-2 recovered: the full map no longer has it, so its gap clears
    repo.update_content_gaps('S1', {'KC-1': 'Gap_Absence'})
    assert repo.get_content_gaps('S1') == {'KC-1': 'Gap_Absence'}

    #a skill Topic limits the condition to that skill (it used to be ignored)
    gap = {'Topic': 'KC-1', 'Attribute': 'bloom_taxonomy_level', 'Operator': 'in',
           'Threshold': ['Remember', 'Understand']}
    assert set(repo.query([gap])) == {'KC-1-Remember'}


def test_answers_come_back_in_the_order_they_were_given(test_db):
    """Staging run-through, attention student: answers were read back sorted
    by QuestionID inside each match, so the errors a student made on the last
    questions of a match landed anywhere and the per-match attention measure
    never saw fading (locally, in memory, the order was kept and it passed)."""
    _deploy(test_db)
    from services.storage.mysql_repo import SqlAlchemyRepository
    repo = SqlAlchemyRepository()
    repo.add_student('S1')
    order = ['q9', 'q2', 'q7', 'q1', 'q5']
    for qid in order:
        repo.add_question(q_id=qid, skill_cluster_id='KC-1', question_text=f'{qid}?',
                          explanation='x', question_type='mcq')
    for match in ('m1', 'm2'):
        repo.create_match(match, 'match', 1)
        # errors only on the last two answers of each match
        repo.update_responses('S1', [
            (match, '', qid, None, i >= 3, False, 5.0, 0, 0, None)
            for i, qid in enumerate(order)])
    responses = repo.get_responses('S1')
    assert [r[2] for r in responses] == order * 2
    assert [bool(r[4]) for r in responses] == [False, False, False, True, True] * 2


def test_deploy_adds_answer_order_to_an_existing_response_table(test_db):
    _deploy(test_db)
    conn = test_db.connect()
    try:
        with conn.cursor() as cursor:
            cursor.execute("ALTER TABLE `Response` DROP INDEX `uq_response_seq`, DROP COLUMN `Seq`")
    finally:
        conn.close()
    assert 'Seq' not in _columns(test_db, 'Response')
    _deploy(test_db)
    assert 'Seq' in _columns(test_db, 'Response')
    _deploy(test_db)   # idempotent
