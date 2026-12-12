"""Create/replay synthetic backend events; topology setup is local-test-only."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pika

from services.messaging.history_event import EVENT_TYPE, decode_event, validate_event

EXCHANGE = 'noor.history.test.events'
QUEUE = 'noor.history.test.inbox'
FAILED_EXCHANGE = 'noor.history.test.failed'
FAILED_QUEUE = 'noor.history.test.failed.inbox'


def require_local_test_broker(uri):
    parsed = urlsplit(uri)
    if parsed.scheme not in ('amqp', 'amqps') or parsed.hostname not in ('127.0.0.1', 'localhost', '::1') \
            or unquote(parsed.path) != '/match-history-test':
        raise ValueError('Topology setup requires a loopback match-history-test broker.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('create', help='Write a new synthetic event without connecting anywhere.')
    create.add_argument('--output', type=Path, required=True)
    create.add_argument('--environment', required=True)
    create.add_argument('--match-id')
    create.add_argument('--player-id', default='900001')
    sub.add_parser('setup-local', help='Create isolated test topology on a local test broker only.')
    publish = sub.add_parser('publish', help='Publish an existing event unchanged, waiting for routed confirmation.')
    publish.add_argument('--event', type=Path, required=True)
    publish.add_argument('--exchange', default=EXCHANGE)
    publish.add_argument('--routing-key', default=EVENT_TYPE)
    args = parser.parse_args(argv)
    try:
        if args.command == 'create':
            if not re.fullmatch(r'[a-z0-9._-]{1,64}', args.environment):
                raise ValueError('A lowercase environment is required.')
            template = Path(__file__).resolve().parents[1] / 'tests/fixtures/broker/question-history-recorded-v1.json'
            event = json.loads(template.read_text(encoding='utf-8'))
            now = datetime.now(timezone.utc)
            event.update(eventId=str(uuid4()), environment=args.environment,
                         matchId=args.match_id or str(uuid4().int % (2**63 - 1) or 1),
                         playerProfileId=args.player_id, occurredAtUtc=now.isoformat())
            event['match'].update(matchCode='mock-' + str(uuid4()),
                                  startedAtUtc=(now - timedelta(minutes=1)).isoformat(), endedAtUtc=now.isoformat())
            validate_event(event)
            # Refuse overwrites: publishing this same saved file is the duplicate test.
            with args.output.open('x', encoding='utf-8') as target:
                json.dump(event, target, indent=2, ensure_ascii=False, allow_nan=False)
            print(json.dumps({'eventId': event['eventId'], 'matchId': event['matchId'],
                              'playerProfileId': event['playerProfileId'], 'file': str(args.output)}))
            return 0

        uri = os.environ.get('MATCH_HISTORY_AMQP_URI', '')
        if args.command == 'setup-local':
            require_local_test_broker(uri)
        else:
            body = args.event.read_bytes()
            event = decode_event(body)  # Validate before opening a broker connection.
        parsed = urlsplit(uri)
        if parsed.scheme not in ('amqp', 'amqps') or not parsed.hostname:
            raise ValueError('A private MATCH_HISTORY_AMQP_URI is required.')
        parameters = pika.URLParameters(uri)
        parameters.socket_timeout = 10
        parameters.stack_timeout = 20
        parameters.blocked_connection_timeout = 30
        parameters.heartbeat = 30
        connection = pika.BlockingConnection(parameters)
        try:
            channel = connection.channel()
            if args.command == 'setup-local':
                quorum = {'x-queue-type': 'quorum'}
                channel.exchange_declare(exchange=EXCHANGE, exchange_type='topic', durable=True)
                channel.queue_declare(queue=QUEUE, durable=True, arguments=quorum)
                channel.queue_bind(queue=QUEUE, exchange=EXCHANGE, routing_key=EVENT_TYPE)
                channel.exchange_declare(exchange=FAILED_EXCHANGE, exchange_type='topic', durable=True)
                channel.queue_declare(queue=FAILED_QUEUE, durable=True, arguments=quorum)
                channel.queue_bind(queue=FAILED_QUEUE, exchange=FAILED_EXCHANGE, routing_key='#')
                print(json.dumps({'exchange': EXCHANGE, 'queue': QUEUE,
                                  'failedExchange': FAILED_EXCHANGE, 'failedQueue': FAILED_QUEUE}))
            else:
                channel.exchange_declare(exchange=args.exchange, passive=True)
                channel.confirm_delivery()
                channel.basic_publish(exchange=args.exchange, routing_key=args.routing_key, body=body,
                    mandatory=True, properties=pika.BasicProperties(content_type='application/json',
                        content_encoding='utf-8', type=EVENT_TYPE, app_id='sprintlabs.backend.mock',
                        message_id=event['eventId'], delivery_mode=2))
                print(json.dumps({'publishedEventId': event['eventId'], 'routedAndConfirmed': True}))
            return 0
        finally:
            if connection.is_open:
                connection.close()
    except Exception as error:
        print(f'Mock command failed. FailureType={type(error).__name__}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    # Connection exceptions can contain credentials; main reports only their types.
    import logging
    logging.getLogger('pika').setLevel(logging.CRITICAL)
    raise SystemExit(main())
