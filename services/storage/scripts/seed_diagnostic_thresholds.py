"""Seed the DiagnosticThresholds table with one current row per diagnosis.

CI diagnoses store the distribution parameters (mean/std/sample_size); the
diagnosis code performs the confidence-interval test itself. Direct-threshold
diagnoses (stress, impulsiveness) store the cutoff in the Threshold column.
"""
import argparse
import os
import sys

try:
    from .db_config import DBConfig, add_arguments, config_from_namespace
except ImportError:  # direct script execution
    from db_config import DBConfig, add_arguments, config_from_namespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..')))

from services.behavioral_diagnosis.behavioral_diagnosis import DEFAULT_PARAMETERS


DIAGNOSIS_NAMES = {
    'reasoning': 'Reasoning',
    'language': 'Language',
    'attention_span': 'Sustained Attention',
    'flexibility': 'Cognitive Flexibility',
    'frustration': 'Frustration',
    'working_memory': 'Working Memory',
    'processing_speed': 'Processing Speed',
    'stress': 'Stress',
    'impulsiveness': 'Impulsiveness',
}


def _row_values(diagnosis_id, row):
    test_type = row.get('test_type', 'ci')
    if test_type == 'ci':
        return (
            diagnosis_id,
            DIAGNOSIS_NAMES.get(diagnosis_id, diagnosis_id),
            row['mean'],
            row['std'],
            row['sample_size'],
            None,
            'ci',
        )
    return (
        diagnosis_id,
        DIAGNOSIS_NAMES.get(diagnosis_id, diagnosis_id),
        None,
        None,
        None,
        row['threshold'],
        'threshold',
    )


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a) == str(b)


def _matches_current(current_rows, values) -> bool:
    """True when exactly one current row already holds these parameters, so
    re-running the seed (e.g. on every deploy) adds no new versions."""
    if len(current_rows) != 1:
        return False
    row = current_rows[0]
    _, _, mean, std, sample_size, threshold, test_type = values
    return (_same(row.get('Mean'), mean) and _same(row.get('Std'), std)
            and _same(row.get('SampleSize'), sample_size)
            and _same(row.get('Threshold'), threshold)
            and str(row.get('TestType')) == test_type)


def seed_diagnostic_thresholds(host: str | None = None, user: str | None = None,
                               password: str | None = None, port: int | str | None = None,
                               db_name: str | None = None):
    cfg = DBConfig.from_values(
        host=host, user=user, password=password, port=port, db_name=db_name)

    print(f"Connecting to MySQL at {cfg.host}:{cfg.port}/{cfg.db_name}...")
    conn = cfg.connect(autocommit=False)

    expire_sql = """
        UPDATE `DiagnosticThresholds`
        SET `Current` = FALSE, `ValidTo` = UTC_TIMESTAMP()
        WHERE `DiagnosisID` = %s AND `Current` = TRUE;
    """
    insert_sql = """
        INSERT INTO `DiagnosticThresholds` (
            `DiagnosisVersionID`, `DiagnosisID`, `DiagnosisName`,
            `Mean`, `Std`, `SampleSize`, `Threshold`, `TestType`,
            `ValidFrom`, `ValidTo`, `Current`
        ) VALUES (
            UUID(), %s, %s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(), NULL, TRUE
        );
    """

    current_sql = """
        SELECT `Mean`, `Std`, `SampleSize`, `Threshold`, `TestType`
        FROM `DiagnosticThresholds`
        WHERE `DiagnosisID` = %s AND `Current` = TRUE;
    """

    try:
        seeded = 0
        with conn.cursor() as cursor:
            for diagnosis_id, row in DEFAULT_PARAMETERS.items():
                values = _row_values(diagnosis_id, row)
                cursor.execute(current_sql, (diagnosis_id,))
                if _matches_current(cursor.fetchall(), values):
                    print(f"Diagnosis `{diagnosis_id}` already current, skipped")
                    continue
                cursor.execute(expire_sql, (diagnosis_id,))
                cursor.execute(insert_sql, values)
                seeded += 1
                print(f"Seeded diagnosis `{diagnosis_id}` ({values[-1]})")
        conn.commit()
        print(f"\nSeeded {seeded} of {len(DEFAULT_PARAMETERS)} diagnostic thresholds.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main(argv=None):
    parser = add_arguments(argparse.ArgumentParser(
        description="Seed DiagnosticThresholds with current diagnosis parameters"))
    args = parser.parse_args(argv)
    seed_diagnostic_thresholds(**vars(config_from_namespace(args)))


if __name__ == "__main__":
    main()
