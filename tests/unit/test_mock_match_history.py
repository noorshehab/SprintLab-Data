import json

import pytest

from scripts.mock_match_history import main, require_local_test_broker
from services.messaging.history_event import decode_event


def test_create_makes_valid_unique_synthetic_events_without_any_connection(tmp_path, monkeypatch):
    monkeypatch.delenv('MATCH_HISTORY_AMQP_URI', raising=False)
    paths = [tmp_path / 'first.json', tmp_path / 'second.json']
    for path in paths:
        assert main(['create', '--output', str(path), '--environment', 'local-broker-test']) == 0
    events = [decode_event(path.read_bytes()) for path in paths]
    assert events[0]['eventId'] != events[1]['eventId']
    assert events[0]['matchId'] != events[1]['matchId']
    assert events[0]['environment'] == 'local-broker-test'
    assert events[0]['answers'][0]['response']['selectedAnswer'] is False
    original = paths[0].read_bytes()
    assert main(['create', '--output', str(paths[0]), '--environment', 'local-broker-test']) == 1
    assert paths[0].read_bytes() == original


@pytest.mark.parametrize('uri', [
    'amqp://local:local@example.com/match-history-test',
    'amqp://local:local@127.0.0.1/sprintlabs',
    'https://local:local@127.0.0.1/match-history-test',
])
def test_topology_setup_refuses_nonlocal_or_non_test_brokers(uri):
    with pytest.raises(ValueError):
        require_local_test_broker(uri)


def test_local_test_broker_is_explicitly_allowed():
    require_local_test_broker('amqp://local:local@127.0.0.1:5679/match-history-test')


def test_invalid_payload_and_missing_uri_fail_without_echoing_secrets(tmp_path, monkeypatch, capsys):
    path = tmp_path / 'invalid.json'
    path.write_text(json.dumps({'schemaVersion': 99}))
    monkeypatch.setenv('MATCH_HISTORY_AMQP_URI', 'amqp://private-user:private-password@example.com/vhost')
    assert main(['publish', '--event', str(path)]) == 1
    assert 'private-password' not in capsys.readouterr().err
    valid = tmp_path / 'valid.json'
    assert main(['create', '--output', str(valid), '--environment', 'local-broker-test']) == 0
    monkeypatch.delenv('MATCH_HISTORY_AMQP_URI')
    assert main(['publish', '--event', str(valid)]) == 1
