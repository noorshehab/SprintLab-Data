"""Seed the pre_hints table with the fixed diagnosis hints.

Four rows are pre-hints. The `post_stress` row is the static stress
post-feedback; Match_Service reads it by hint_type and keeps it out of the
pre-hint list. Each hint references a current DiagnosisID in
DiagnosticThresholds, so run seed_diagnostic_thresholds first. Re-running is
safe: rows are upserted on hint_id.

    python -m services.storage.scripts.seed_pre_hints
"""
import argparse

try:
    from .db_config import DBConfig, add_arguments, config_from_namespace
except ImportError:  # direct script execution
    from db_config import DBConfig, add_arguments, config_from_namespace


PRE_HINTS = [
    {
        'hint_id': 'pre_working_memory',
        'hint_text': 'Write things down if you need',
        'diagnosis': 'working_memory',
        'hint_type': 'working_memory',
    },
    {
        'hint_id': 'pre_flexibility',
        'hint_text': "We're gonna do something different now",
        'diagnosis': 'flexibility',
        'hint_type': 'flexibility',
    },
    {
        'hint_id': 'pre_language',
        'hint_text': 'Read the question carefully. Every word matters',
        'diagnosis': 'language',
        'hint_type': 'language',
    },
    {
        'hint_id': 'pre_impulsiveness',
        'hint_text': "Don't be impulsive. Think about every option",
        'diagnosis': 'impulsiveness',
        'hint_type': 'impulsiveness',
    },
    {
        'hint_id': 'post_stress',
        'hint_text': "Keep going, You're still in this",
        'diagnosis': 'stress',
        'hint_type': 'post_stress',
    },
]


def seed_pre_hints(host: str | None = None, user: str | None = None,
                   password: str | None = None, port: int | str | None = None,
                   db_name: str | None = None):
    cfg = DBConfig.from_values(
        host=host, user=user, password=password, port=port, db_name=db_name)

    print(f"Connecting to MySQL at {cfg.host}:{cfg.port}/{cfg.db_name}...")
    conn = cfg.connect(autocommit=False)

    current_sql = """
        SELECT DISTINCT `DiagnosisID`
        FROM `DiagnosticThresholds`
        WHERE `Current` = TRUE;
    """
    upsert_sql = """
        INSERT INTO `pre_hints` (`hint_id`, `hint_text`, `diagnosis`, `hint_type`)
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            `hint_text` = VALUES(`hint_text`),
            `diagnosis` = VALUES(`diagnosis`),
            `hint_type` = VALUES(`hint_type`);
    """

    try:
        with conn.cursor() as cursor:
            cursor.execute(current_sql)
            available = {row['DiagnosisID'] for row in cursor.fetchall()}

            missing = sorted({h['diagnosis'] for h in PRE_HINTS} - available)
            if missing:
                raise RuntimeError(
                    "Missing current DiagnosticThresholds rows for: "
                    + ", ".join(missing)
                    + ". Run seed_diagnostic_thresholds first.")

            for hint in PRE_HINTS:
                cursor.execute(upsert_sql, (
                    hint['hint_id'], hint['hint_text'],
                    hint['diagnosis'], hint['hint_type'],
                ))
                print(f"Seeded pre-hint `{hint['hint_id']}` -> `{hint['diagnosis']}`")
        conn.commit()
        print(f"\nSeeded {len(PRE_HINTS)} pre-hints.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main(argv=None):
    parser = add_arguments(argparse.ArgumentParser(
        description="Seed the fixed diagnosis pre-hints"))
    args = parser.parse_args(argv)
    seed_pre_hints(**vars(config_from_namespace(args)))


if __name__ == "__main__":
    main()
