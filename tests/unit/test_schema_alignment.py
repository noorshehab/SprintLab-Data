import re
from pathlib import Path

from services.Entities import Base

MIGRATION = Path(__file__).resolve().parents[2] / 'services/storage/scripts/migration.py'


def _migration_tables():
    source = MIGRATION.read_text()
    return set(re.findall(r'CREATE TABLE IF NOT EXISTS `([^`]+)`', source))


def test_entity_tables_exist_in_migration():
    missing = set(Base.metadata.tables) - _migration_tables()
    assert not missing, f"entities map to tables missing from migration: {sorted(missing)}"


def test_play_hints_are_not_created():
    assert 'play_hints' not in _migration_tables()
