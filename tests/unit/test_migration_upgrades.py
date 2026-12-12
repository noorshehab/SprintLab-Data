"""Idempotent upgrade of pre-existing DiagnosticThresholds tables."""
from services.storage.scripts.migration import diagnostic_threshold_upgrades


ORIGINAL_COLUMNS = {
    'DiagnosisVersionID': 'NO', 'DiagnosisID': 'NO', 'DiagnosisName': 'NO',
    'Threshold': 'NO', 'ValidFrom': 'YES', 'ValidTo': 'YES', 'Current': 'YES',
}
CURRENT_COLUMNS = {
    **ORIGINAL_COLUMNS, 'Threshold': 'YES', 'Mean': 'YES', 'Std': 'YES',
    'SampleSize': 'YES', 'TestType': 'NO',
}


def test_original_table_gets_missing_columns_nullable_threshold_and_index():
    statements = diagnostic_threshold_upgrades(ORIGINAL_COLUMNS, {'DiagnosisVersionID'})
    joined = '\n'.join(statements)
    for column in ('Mean', 'Std', 'SampleSize', 'TestType'):
        assert f'ADD COLUMN `{column}`' in joined
    assert 'MODIFY COLUMN `Threshold` FLOAT NULL' in joined
    assert "SET `TestType` = 'threshold'" in joined
    assert 'ADD INDEX `idx_diagthresh_diagnosisid`' in joined
    assert not any('DROP' in s.upper() or 'TRUNCATE' in s.upper() for s in statements)
    # columns are added before the backfill that uses them
    assert joined.index('ADD COLUMN `TestType`') < joined.index("SET `TestType`")


def test_current_table_needs_nothing():
    assert diagnostic_threshold_upgrades(
        CURRENT_COLUMNS, {'DiagnosisVersionID', 'DiagnosisID'}) == []
