"""Durable receipt-only inbox. It deliberately has no student foreign key."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, MetaData, String, Table, Text, UniqueConstraint, insert, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.exc import IntegrityError

from services.messaging.history_event import validate_event

metadata = MetaData()
inbox_table = Table(
    'BackendMatchHistoryInbox', metadata,
    Column('EventId', String(36), primary_key=True),
    Column('Source', String(64), nullable=False),
    Column('Environment', String(64), nullable=False),
    Column('BackendMatchId', String(20), nullable=False),
    Column('BackendPlayerProfileId', String(20), nullable=False),
    Column('PayloadJson', Text().with_variant(LONGTEXT(), 'mysql'), nullable=False),
    Column('PayloadSha256', String(64), nullable=False),
    Column('ReceivedAtUtc', DateTime(), nullable=False),
    Column('ProcessingStatus', String(16), nullable=False),
    Column('ProcessedAtUtc', DateTime(), nullable=True),
    UniqueConstraint('Source', 'Environment', 'BackendMatchId', 'BackendPlayerProfileId',
                     name='uq_backend_history_match_player'),
)


class ConflictingHistoryEvent(ValueError):
    """Same event ID changed, or another ID claimed an already received player/match."""


class BackendHistoryInbox:
    def __init__(self, engine):
        self.engine = engine

    def initialize_schema(self):
        """Explicit deployment step; never invoked by the API or consumer startup."""
        metadata.create_all(self.engine)

    def receive(self, event) -> bool:
        validate_event(event)
        payload = json.dumps(event, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
        digest = hashlib.sha256(payload.encode('utf-8')).hexdigest()
        values = dict(EventId=event['eventId'], Source=event['source'], Environment=event['environment'],
                      BackendMatchId=event['matchId'], BackendPlayerProfileId=event['playerProfileId'],
                      PayloadJson=payload, PayloadSha256=digest,
                      ReceivedAtUtc=datetime.now(timezone.utc).replace(tzinfo=None),
                      ProcessingStatus='received', ProcessedAtUtc=None)
        try:
            # Return only after COMMIT; the AMQP caller may acknowledge after this.
            with self.engine.begin() as connection:
                connection.execute(insert(inbox_table).values(**values))
            return True
        except IntegrityError:
            # The failed INSERT has already rolled back. Inspect the durable row on
            # a fresh connection; never treat arbitrary integrity failures as success.
            existing = self.get(event['eventId'])
            if existing is not None:
                if existing['PayloadSha256'] == digest:
                    return False
                raise ConflictingHistoryEvent('Changed payload for an existing event ID.') from None
            with self.engine.connect() as connection:
                other = connection.execute(select(inbox_table.c.EventId).where(
                    inbox_table.c.Source == event['source'],
                    inbox_table.c.Environment == event['environment'],
                    inbox_table.c.BackendMatchId == event['matchId'],
                    inbox_table.c.BackendPlayerProfileId == event['playerProfileId'])).first()
            if other is not None:
                raise ConflictingHistoryEvent('Another event ID already owns this player/match.') from None
            raise

    def get(self, event_id):
        with self.engine.connect() as connection:
            row = connection.execute(select(inbox_table).where(inbox_table.c.EventId == event_id)).mappings().first()
        return dict(row) if row is not None else None
