import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from services.messaging.history_delivery import handle_history_delivery
from services.messaging.history_event import decode_event
from services.storage.history_inbox import BackendHistoryInbox


@pytest.fixture
def setup(tmp_path):
    engine = create_engine(URL.create('sqlite', database=str(tmp_path / 'inbox.db')))
    inbox = BackendHistoryInbox(engine)
    inbox.initialize_schema()
    payload = (Path(__file__).parents[1] / 'fixtures/broker/question-history-recorded-v1.json').read_bytes()
    event = decode_event(payload)
    yield inbox, payload, event
    engine.dispose()


class Channel:
    def __init__(self, on_ack=lambda: None):
        self.calls = []
        self.on_ack = on_ack

    def basic_ack(self, delivery_tag):
        self.on_ack()
        self.calls.append(('ack', delivery_tag))

    def basic_nack(self, delivery_tag, requeue):
        self.calls.append(('nack', delivery_tag, requeue))

    def stop_consuming(self):
        self.calls.append(('stop',))


def deliver(inbox, channel, payload, event, quarantine=lambda *_: None):
    return handle_history_delivery(inbox, channel, SimpleNamespace(delivery_tag=7),
                                   SimpleNamespace(message_id=event['eventId']), payload, quarantine)


def test_ack_is_after_durable_commit_and_redelivery_is_a_noop(setup):
    inbox, payload, event = setup

    def verify_commit():
        # get() uses a separate connection: an uncommitted INSERT would not suffice.
        assert inbox.get(event['eventId']) is not None

    channel = Channel(verify_commit)
    assert deliver(inbox, channel, payload, event) == 'received'
    assert deliver(inbox, channel, payload, event) == 'duplicate'
    assert channel.calls == [('ack', 7), ('ack', 7)]


def test_database_failure_requeues_and_stops_without_acknowledging(setup):
    inbox, payload, event = setup
    with inbox.engine.begin() as connection:
        connection.execute(text('DROP TABLE BackendMatchHistoryInbox'))
    channel = Channel()
    assert deliver(inbox, channel, payload, event) == 'retry'
    assert channel.calls == [('nack', 7, True), ('stop',)]


def test_bad_event_is_confirmed_in_quarantine_before_original_ack(setup):
    inbox, payload, event = setup
    bad = json.dumps({**event, 'schemaVersion': 2}).encode()
    published = []
    channel = Channel(lambda: published == [bad] or pytest.fail('ACK before quarantine'))
    assert deliver(inbox, channel, bad, event, lambda body, _: published.append(body)) == 'quarantined'
    assert inbox.get(event['eventId']) is None
    assert channel.calls == [('ack', 7)]


def test_quarantine_failure_keeps_the_original_delivery_retryable(setup):
    inbox, payload, event = setup

    def fail(*_):
        raise OSError('Simulated unavailable quarantine exchange')

    channel = Channel()
    assert deliver(inbox, channel, b'not-json', event, fail) == 'retry'
    assert channel.calls == [('nack', 7, True), ('stop',)]


def test_mismatched_amqp_message_id_is_quarantined(setup):
    inbox, payload, event = setup
    channel = Channel()
    reasons = []
    result = handle_history_delivery(inbox, channel, SimpleNamespace(delivery_tag=7),
                                     SimpleNamespace(message_id='different'), payload,
                                     lambda _, reason: reasons.append(reason))
    assert result == 'quarantined'
    assert reasons == ['InvalidHistoryEvent']
    assert inbox.get(event['eventId']) is None


def test_wrong_environment_is_quarantined_without_cross_environment_storage(setup):
    inbox, payload, event = setup
    channel = Channel()
    reasons = []
    result = handle_history_delivery(inbox, channel, SimpleNamespace(delivery_tag=7),
                                     SimpleNamespace(message_id=event['eventId']), payload,
                                     lambda _, reason: reasons.append(reason), expected_environment='production')
    assert result == 'quarantined'
    assert inbox.get(event['eventId']) is None


@pytest.mark.parametrize('path', sorted((Path(__file__).parents[1] / 'fixtures/broker/typed').glob('*.json')),
                         ids=lambda p: p.stem)
def test_every_backend_generated_typed_payload_is_accepted(path):
    event = decode_event(path.read_bytes())
    assert event['answers'][0]['questionType'] == path.stem
