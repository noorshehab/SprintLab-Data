"""Opt-in 300 real backend histories, two receipt processes and interrupted recovery."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import pika
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import URL

from services.messaging.history_event import EVENT_TYPE
from services.storage.history_inbox import BackendHistoryInbox, inbox_table


def test_300_backend_histories_with_two_consumers_interruption_and_full_redelivery(tmp_path):
    uri = os.getenv('SPRINTLAB_TEST_AMQP_URI', '')
    path = os.getenv('SPRINTLAB_BURST_EVIDENCE_PATH', '')
    parsed = urlsplit(uri)
    if parsed.hostname not in ('localhost', '127.0.0.1', '::1') or parsed.path != '/match-history-test' or not path:
        pytest.skip('Requires explicit local broker and C# burst evidence.')
    evidence = json.loads(Path(path).read_text())
    exchange = evidence['exchange']
    assert re.fullmatch(r'history-burst-[0-9a-f]{32}', exchange)
    assert evidence['queue'] == exchange + '.diagnostics'
    assert evidence['failedExchange'] == exchange + '.failed'
    assert evidence['failedQueue'] == exchange + '.failed.queue'
    events = evidence['events']
    assert len(events) == len({event['eventId'] for event in events}) == 300
    assert len({event['matchId'] for event in events}) == 10
    assert len({event['playerProfileId'] for event in events}) == 300
    assert all(len(event['answers']) == 20 for event in events)
    database_url = URL.create('sqlite', database=str(tmp_path / 'burst-inbox.db'))
    engine = create_engine(database_url)
    BackendHistoryInbox(engine).initialize_schema()
    worker_env = dict(os.environ,
        MATCH_HISTORY_CONSUMER_ENABLED='true', MATCH_HISTORY_AMQP_URI=uri,
        MATCH_HISTORY_ENVIRONMENT='integration', MATCH_HISTORY_QUEUE=evidence['queue'],
        MATCH_HISTORY_FAILED_EXCHANGE=evidence['failedExchange'],
        MATCH_HISTORY_INBOX_DATABASE_URL=str(database_url), MATCH_HISTORY_RETRY_SECONDS='1')
    connection = pika.BlockingConnection(pika.URLParameters(uri))
    channel = connection.channel()
    channel.confirm_delivery()
    processes = []
    logs = []
    handles = []

    def start_workers():
        for index in range(2):
            log = tmp_path / f'worker-{len(logs)}.log'
            handle = log.open('w', encoding='utf-8')
            handles.append(handle)
            logs.append(log)
            processes.append(subprocess.Popen([sys.executable, '-m', 'server.match_history_consumer'],
                cwd=Path(__file__).parents[2], env=worker_env, stdout=handle, stderr=subprocess.STDOUT))

    def stop_workers():
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        processes.clear()

    def wait_for(predicate, description):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            assert all(process.poll() is None for process in processes), 'Receipt worker stopped unexpectedly.'
            if predicate():
                return
            connection.process_data_events(time_limit=0)
            time.sleep(0.05)
        pytest.fail(description)

    def row_count():
        with engine.connect() as conn:
            return conn.scalar(select(func.count()).select_from(inbox_table))

    def ready():
        return channel.queue_declare(queue=evidence['queue'], passive=True).method.message_count

    def log_count(outcome):
        return sum(log.read_text().count(f'outcome={outcome}') for log in logs)

    try:
        assert ready() == 300
        # Force a reproducible mid-burst interruption after fifty durable commits.
        with engine.begin() as conn:
            conn.execute(text('CREATE TRIGGER pause_after_50 BEFORE INSERT ON BackendMatchHistoryInbox '
                              'WHEN (SELECT COUNT(*) FROM BackendMatchHistoryInbox) >= 50 '
                              "BEGIN SELECT RAISE(ABORT, 'local burst pause'); END"))
        recovery_watch = time.monotonic()
        start_workers()
        wait_for(lambda: row_count() == 50 and all('outcome=retry' in log.read_text() for log in logs),
                 'Workers did not retain the interrupted backlog after fifty durable receipts.')
        stop_workers()
        wait_for(lambda: ready() == 250, 'Interrupted workers lost queued histories.')
        assert row_count() == 50
        with engine.begin() as conn:
            conn.execute(text('DROP TRIGGER pause_after_50'))
        receive_watch = time.monotonic()
        # Hold writes until both independent consumers have subscribed. Otherwise
        # a fast first process could drain the queue before the second starts.
        with engine.connect() as barrier:
            barrier.exec_driver_sql('BEGIN EXCLUSIVE')
            start_workers()
            wait_for(lambda: channel.queue_declare(queue=evidence['queue'], passive=True).method.consumer_count == 2,
                     'Both restarted receiver replicas did not subscribe.')
            barrier.rollback()
        wait_for(lambda: row_count() == 300 and log_count('received') == 300, 'Burst recovery did not drain all histories.')
        receive_seconds = time.monotonic() - receive_watch
        recovery_seconds = time.monotonic() - recovery_watch
        assert all('outcome=received' in log.read_text() for log in logs[-2:]), 'Both receiver replicas must participate.'
        with engine.connect() as conn:
            rows = conn.execute(select(inbox_table)).mappings().all()
        stored = {row['EventId']: row for row in rows}
        for event in events:
            receipt = stored[event['eventId']]
            assert json.loads(receipt['PayloadJson']) == event
            assert receipt['ProcessingStatus'] == 'received' and receipt['ProcessedAtUtc'] is None
        # Replay all three hundred: no additional rows or analytics side effects.
        duplicate_watch = time.monotonic()
        for event in events:
            channel.basic_publish(exchange=exchange, routing_key=EVENT_TYPE,
                body=json.dumps(event).encode(), mandatory=True,
                properties=pika.BasicProperties(content_type='application/json',
                    message_id=event['eventId'], delivery_mode=2))
        wait_for(lambda: log_count('duplicate') == 300, 'Full-burst redelivery was not acknowledged as duplicates.')
        assert row_count() == 300
        assert ready() == 0
        assert channel.queue_declare(queue=evidence['failedQueue'], passive=True).method.message_count == 0
        metrics = {
            'events': 300, 'answers': 6000, 'receiverProcesses': 2,
            'completionSeconds': evidence['completionSeconds'],
            'publicationSeconds': evidence['publicationSeconds'], 'payloadBytes': evidence['payloadBytes'],
            'remaining250ReceiptSecondsIncludingWorkerStartup': receive_seconds,
            'interruptedReceiptAndRecoverySeconds': recovery_seconds,
            'full300DuplicateReplaySeconds': time.monotonic() - duplicate_watch,
            'receivedPerRestartedWorker': [log.read_text().count('outcome=received') for log in logs[-2:]],
        }
        print(json.dumps(metrics, sort_keys=True))
        if os.getenv('SPRINTLAB_BURST_RESULT_PATH'):
            Path(os.environ['SPRINTLAB_BURST_RESULT_PATH']).write_text(json.dumps(metrics, indent=2))
    finally:
        stop_workers()
        for handle in handles:
            handle.close()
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
