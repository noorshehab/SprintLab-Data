"""Opt-in receipt worker. Never registers students or invokes analytics."""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import signal
from dataclasses import dataclass
from threading import Event
from urllib.parse import urlsplit

import pika
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url

from services.messaging.history_delivery import handle_history_delivery
from services.messaging.history_event import EVENT_TYPE
from services.storage.history_inbox import BackendHistoryInbox

log = logging.getLogger('sprintlab.history_consumer')


@dataclass(frozen=True)
class ConsumerSettings:
    enabled: bool = False
    amqp_uri: str = ''
    environment: str = ''
    queue: str = 'sprintlabs.diagnostics'
    failed_exchange: str = 'sprintlabs.dead-letter'
    database_url: object = None
    retry_seconds: int = 5

    @classmethod
    def from_environment(cls, env=None, *, require_database=False):
        env = os.environ if env is None else env
        flag = env.get('MATCH_HISTORY_CONSUMER_ENABLED', 'false').lower()
        if flag not in ('true', 'false', '1', '0'):
            raise ValueError('MATCH_HISTORY_CONSUMER_ENABLED must be true or false.')
        enabled = flag in ('true', '1')
        shared_database = env.get('MATCH_HISTORY_REQUIRE_SHARED_DATABASE', 'false').lower()
        if shared_database not in ('true', 'false', '1', '0'):
            raise ValueError('MATCH_HISTORY_REQUIRE_SHARED_DATABASE must be true or false.')
        uri = env.get('MATCH_HISTORY_AMQP_URI', '')
        environment = env.get('MATCH_HISTORY_ENVIRONMENT', '')
        queue = env.get('MATCH_HISTORY_QUEUE', 'sprintlabs.diagnostics')
        failed_exchange = env.get('MATCH_HISTORY_FAILED_EXCHANGE', 'sprintlabs.dead-letter')
        try:
            retry = int(env.get('MATCH_HISTORY_RETRY_SECONDS', '5'))
            parsed = urlsplit(uri)
        except ValueError:
            raise ValueError('Invalid history consumer configuration.') from None
        if enabled:
            if parsed.scheme not in ('amqp', 'amqps') or not parsed.hostname:
                raise ValueError('A private MATCH_HISTORY_AMQP_URI is required.')
            if not re.fullmatch(r'[a-z0-9._-]{1,64}', environment):
                raise ValueError('A stable lowercase MATCH_HISTORY_ENVIRONMENT is required.')
        if not queue or not failed_exchange or not 1 <= retry <= 300:
            raise ValueError('Queue, failed exchange or retry delay is invalid.')
        database = None
        if enabled or require_database:
            try:
                if env.get('MATCH_HISTORY_INBOX_DATABASE_URL'):
                    database = make_url(env['MATCH_HISTORY_INBOX_DATABASE_URL'])
                else:
                    for key in ('DB_HOST', 'DB_NAME', 'DB_USER', 'DB_PASSWORD'):
                        if key not in env:
                            raise ValueError('Private database configuration is required.')
                    database = URL.create('mysql+pymysql', username=env['DB_USER'], password=env['DB_PASSWORD'],
                                          host=env['DB_HOST'], port=int(env.get('DB_PORT', '3306')),
                                          database=env['DB_NAME'])
                if database.get_backend_name() not in ('mysql', 'sqlite') or database.database in (None, '', ':memory:'):
                    raise ValueError('A durable MySQL or SQLite inbox database is required.')
                if shared_database in ('true', '1') and database.get_backend_name() != 'mysql':
                    raise ValueError('Container consumers require a shared MySQL inbox database.')
            except Exception:
                # URL parsers may include supplied credentials in their error text.
                raise ValueError('Invalid or missing private inbox database configuration.') from None
        return cls(enabled, uri, environment, queue, failed_exchange, database, retry)


def connection_parameters(settings):
    parameters = pika.URLParameters(settings.amqp_uri)
    parameters.heartbeat = 30
    parameters.blocked_connection_timeout = 30
    parameters.socket_timeout = 10
    parameters.stack_timeout = 20
    parameters.connection_attempts = 1
    return parameters


def consume_session(settings, inbox, stop):
    connection = pika.BlockingConnection(connection_parameters(settings))
    try:
        channel = connection.channel()
        # Passive checks only: deployment owns topology and quorum queue arguments.
        channel.queue_declare(queue=settings.queue, passive=True)
        channel.exchange_declare(exchange=settings.failed_exchange, passive=True)
        channel.basic_qos(prefetch_count=1)
        channel.confirm_delivery()

        def quarantine(body, reason):
            channel.basic_publish(
                exchange=settings.failed_exchange, routing_key=EVENT_TYPE, body=body, mandatory=True,
                properties=pika.BasicProperties(
                    content_type='application/octet-stream', delivery_mode=2,
                    message_id='quarantine-' + hashlib.sha256(body).hexdigest(),
                    headers={'failure-type': reason}))

        def delivered(ch, method, properties, body):
            outcome = handle_history_delivery(inbox, ch, method, properties, body, quarantine,
                                              expected_environment=settings.environment)
            log.info('History delivery outcome=%s', outcome)

        def check_shutdown():
            if stop.is_set():
                if channel.is_open:
                    channel.stop_consuming()
            else:
                connection.call_later(1, check_shutdown)

        channel.basic_consume(queue=settings.queue, on_message_callback=delivered, auto_ack=False)
        connection.call_later(1, check_shutdown)
        channel.start_consuming()
    finally:
        if connection.is_open:
            connection.close()


def run(settings, inbox, stop):
    while not stop.is_set():
        try:
            consume_session(settings, inbox, stop)
        except Exception as error:
            log.warning('History consumer reconnecting. FailureType=%s', type(error).__name__)
        stop.wait(settings.retry_seconds)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--init-db', action='store_true', help='Explicitly create only the inbox table.')
    args = parser.parse_args(argv)
    try:
        settings = ConsumerSettings.from_environment(require_database=args.init_db)
    except ValueError:
        log.error('Invalid history consumer configuration; check the named private environment settings.')
        return 2
    if not settings.enabled and not args.init_db:
        log.info('History consumer is disabled.')
        return 0
    connect_args = {'connect_timeout': 10, 'read_timeout': 15, 'write_timeout': 15} \
        if settings.database_url.get_backend_name() == 'mysql' else {}
    engine = None
    try:
        engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True, connect_args=connect_args)
        inbox = BackendHistoryInbox(engine)
        if args.init_db:
            inbox.initialize_schema()
            log.info('Inbox schema initialization completed; no broker connection opened.')
            return 0
        stop = Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        run(settings, inbox, stop)
        return 0
    except Exception as error:
        log.error('History worker stopped. FailureType=%s', type(error).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    # Pika exceptions may include connection details. Our supervisor logs types only.
    logging.getLogger('pika').setLevel(logging.CRITICAL)
    raise SystemExit(main())
