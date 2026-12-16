"""Manual-ack delivery policy, independent of the AMQP client implementation."""
from services.messaging.history_event import InvalidHistoryEvent, decode_event
from services.storage.history_inbox import ConflictingHistoryEvent


def handle_history_delivery(inbox, channel, method, properties, body, quarantine, *, expected_environment=None):
    """quarantine must return only after a persistent, routed publish is confirmed."""
    try:
        event = decode_event(body)
        if expected_environment is not None and event['environment'] != expected_environment:
            raise InvalidHistoryEvent('Event belongs to a different environment.')
        if properties.message_id != event['eventId']:
            raise InvalidHistoryEvent('AMQP message ID does not match event ID.')
        inserted = inbox.receive(event)
    except (InvalidHistoryEvent, ConflictingHistoryEvent) as error:
        try:
            quarantine(body, type(error).__name__)
        except Exception:
            return _retry(channel, method.delivery_tag)
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return 'quarantined'
    except Exception:
        # Storage/commit failures must not be mistaken for malformed messages.
        return _retry(channel, method.delivery_tag)
    channel.basic_ack(delivery_tag=method.delivery_tag)
    return 'received' if inserted else 'duplicate'


def _retry(channel, tag):
    channel.basic_nack(delivery_tag=tag, requeue=True)
    # The transport loop reconnects with backoff; do not spin on a broken database.
    channel.stop_consuming()
    return 'retry'
