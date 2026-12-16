"""Opt-in .NET -> local RabbitMQ -> real Python worker -> durable SQL inbox proof."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pika
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import URL

from services.storage.history_inbox import BackendHistoryInbox, inbox_table


def test_real_backend_messages_redelivery_storage_failure_and_quarantine(tmp_path):
    uri = os.getenv('SPRINTLAB_TEST_AMQP_URI', '')
    evidence_file = os.getenv('SPRINTLAB_AMQP_EVIDENCE_PATH', '')
    parsed = urlsplit(uri)
    if parsed.hostname not in ('localhost', '127.0.0.1', '::1') or parsed.path != '/match-history-test' or not evidence_file:
        pytest.skip('Requires explicit local RabbitMQ and backend-generated AMQP evidence.')
    evidence = json.loads(Path(evidence_file).read_text())
    exchange = evidence['exchange']
    assert re.fullmatch(r'history-integration-[0-9a-f]{32}', exchange)
    assert evidence['queue'] == exchange + '.diagnostics'
    assert evidence['failedExchange'] == exchange + '.failed'
    assert evidence['failedQueue'] == exchange + '.failed.queue'
    events = evidence['events']
    assert len(events) == 2
    database_url = URL.create('sqlite', database=str(tmp_path / 'received.db'))
    engine = create_engine(database_url)
    inbox = BackendHistoryInbox(engine)
    inbox.initialize_schema()
    worker_env = dict(os.environ,
        MATCH_HISTORY_CONSUMER_ENABLED='true', MATCH_HISTORY_AMQP_URI=uri,
        MATCH_HISTORY_ENVIRONMENT='integration', MATCH_HISTORY_QUEUE=evidence['queue'],
        MATCH_HISTORY_FAILED_EXCHANGE=evidence['failedExchange'],
        MATCH_HISTORY_INBOX_DATABASE_URL=str(database_url), MATCH_HISTORY_RETRY_SECONDS='1')
    connection = pika.BlockingConnection(pika.URLParameters(uri))
    channel = connection.channel()
    channel.confirm_delivery()
    log_file = (tmp_path / 'worker.log').open('w', encoding='utf-8')
    process = subprocess.Popen([sys.executable, '-m', 'server.match_history_consumer'],
                               cwd=Path(__file__).parents[2], env=worker_env,
                               stdout=log_file, stderr=subprocess.STDOUT)

    def wait_for(predicate, description):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            assert process.poll() is None, 'Receiver process stopped unexpectedly.'
            if predicate():
                return
            time.sleep(0.1)
        pytest.fail(description)

    def publish(event):
        channel.basic_publish(exchange=exchange, routing_key='student.question-history.recorded.v1',
                              body=json.dumps(event).encode(), mandatory=True,
                              properties=pika.BasicProperties(content_type='application/json',
                                                              message_id=event['eventId'], delivery_mode=2))

    def row_count():
        with engine.connect() as conn:
            return conn.scalar(select(func.count()).select_from(inbox_table))

    def ready(queue):
        return channel.queue_declare(queue=queue, passive=True).method.message_count

    try:
        # These messages were emitted by the real C# publisher, not this Python test.
        wait_for(lambda: all(inbox.get(e['eventId']) is not None for e in events),
                 'Backend events were not committed by the Python receiver.')
        assert row_count() == 2
        for event in events:
            receipt = inbox.get(event['eventId'])
            assert json.loads(receipt['PayloadJson']) == event
            assert receipt['ProcessingStatus'] == 'received'
            assert receipt['ProcessedAtUtc'] is None

        publish(events[0])
        wait_for(lambda: 'outcome=duplicate' in (tmp_path / 'worker.log').read_text(), 'Duplicate was not acknowledged.')
        assert row_count() == 2

        # A genuine DB INSERT failure must not acknowledge/discard the message.
        new_event = {**events[0], 'eventId': str(uuid4()), 'matchId': '999999'}
        with engine.begin() as conn:
            conn.execute(text("CREATE TRIGGER fail_receipt BEFORE INSERT ON BackendMatchHistoryInbox "
                              "BEGIN SELECT RAISE(ABORT, 'injected local database outage'); END"))
        publish(new_event)
        wait_for(lambda: ready(evidence['queue']) == 1, 'DB failure did not preserve a retryable delivery.')
        assert inbox.get(new_event['eventId']) is None
        with engine.begin() as conn:
            conn.execute(text('DROP TRIGGER fail_receipt'))
        wait_for(lambda: inbox.get(new_event['eventId']) is not None, 'Delivery was not recovered after DB repair.')
        assert row_count() == 3

        # Unknown schema versions go to the confirmed, durable failed queue.
        publish({**events[0], 'schemaVersion': 99})
        wait_for(lambda: ready(evidence['failedQueue']) == 1, 'Malformed event did not reach quarantine.')
        method, properties, body = channel.basic_get(evidence['failedQueue'], auto_ack=True)
        assert properties.delivery_mode == 2
        assert properties.headers['failure-type'] == 'InvalidHistoryEvent'
        assert json.loads(body)['schemaVersion'] == 99
        assert row_count() == 3

        # If quarantine has no route, the original must remain until it is repaired.
        channel.queue_unbind(evidence['failedQueue'], evidence['failedExchange'], '#')
        publish({**events[0], 'schemaVersion': 100})
        wait_for(lambda: ready(evidence['queue']) == 1, 'Failed quarantine discarded the original event.')
        channel.queue_bind(evidence['failedQueue'], evidence['failedExchange'], '#')
        wait_for(lambda: ready(evidence['failedQueue']) == 1, 'Quarantine did not recover after its binding was restored.')
        _, properties, body = channel.basic_get(evidence['failedQueue'], auto_ack=True)
        assert json.loads(body)['schemaVersion'] == 100
        assert row_count() == 3
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
        log_file.close()
        engine.dispose()
        try:
            if channel.is_open:
                channel.queue_delete(evidence['queue'])
                channel.queue_delete(evidence['failedQueue'])
                channel.exchange_delete(exchange)
                channel.exchange_delete(evidence['failedExchange'])
        finally:
            if connection.is_open:
                connection.close()
