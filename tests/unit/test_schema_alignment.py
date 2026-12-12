import re
from pathlib import Path

from services.Entities import Base

MIGRATION = Path(__file__).resolve().parents[2] / 'services/storage/scripts/migration.py'


def _migration_tables():
    source = MIGRATION.read_text()
    return set(re.findall(r'CREATE TABLE IF NOT EXISTS `([^`]+)`', source))


def _migration_columns():
    source = MIGRATION.read_text()
    return {
        match.group(1): set(re.findall(r'^\s*`(\w+)`\s+[A-Z]', match.group(2), re.M))
        for match in re.finditer(
            r'CREATE TABLE IF NOT EXISTS `(\w+)` \((.*?)\) ENGINE', source, re.S)
    }


def test_entity_tables_exist_in_migration():
    missing = set(Base.metadata.tables) - _migration_tables()
    assert not missing, f"entities map to tables missing from migration: {sorted(missing)}"


def test_entity_columns_match_migration_ddl():
    """Column names, not just table names: a column the code reads but the DDL
    lacks only fails at runtime on MySQL (e.g. DiagnosticThresholds.Mean)."""
    ddl = _migration_columns()
    problems = {}
    for name, table in Base.metadata.tables.items():
        entity = {column.name for column in table.columns}
        if entity != ddl.get(name, set()):
            problems[name] = {
                'entity_only': sorted(entity - ddl.get(name, set())),
                'ddl_only': sorted(ddl.get(name, set()) - entity),
            }
    assert not problems, problems


def test_play_hints_are_not_created():
    assert 'play_hints' not in _migration_tables()
