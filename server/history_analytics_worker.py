"""Single writer per environment. Run separately from the API and AMQP receiver."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import time

import pika
from sqlalchemy import Column, DateTime, MetaData, String, Table, Text, insert, select, update
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import sessionmaker

from services.messaging.history_analytics import analyze, AwaitingCatalog, RESULT
from services.messaging.history_event import validate_event
from services.storage.history_inbox import inbox_table as inbox
from services.storage.mysql_repo import SqlAlchemyRepository

log = logging.getLogger(__name__)
metadata = MetaData()
receipts = Table("BackendHistoryAnalytics", metadata,
    Column("EventId", String(36), primary_key=True),
    Column("RetryAt", DateTime(), index=True),
    Column("ResultJson", Text().with_variant(LONGTEXT(), "mysql")),
    Column("PublishedAt", DateTime(), index=True))


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def record(conn, event_id, status, result=None):
    retry = now() + timedelta(seconds=60 if status == "awaiting_catalog" else 300)
    done = status in ("processed", "incomplete")
    values = dict(RetryAt=None if done else retry, ResultJson=result)
    if not conn.execute(update(receipts).where(receipts.c.EventId == event_id).values(**values)).rowcount:
        conn.execute(insert(receipts).values(EventId=event_id, **values))
    conn.execute(update(inbox).where(inbox.c.EventId == event_id)
                 .values(ProcessingStatus=status, ProcessedAtUtc=now() if done else None))


def process_one(native, analytics, environment):
    # All repository commits release savepoints on this connection. Only the
    # outer transaction commits mastery, student, responses and the reply together.
    with native.engine.begin() as conn:
        row = conn.execute(select(inbox).outerjoin(receipts, receipts.c.EventId == inbox.c.EventId)
            .where(inbox.c.Environment == environment, inbox.c.ProcessedAtUtc.is_(None),
                   (receipts.c.RetryAt.is_(None)) | (receipts.c.RetryAt <= now()))
            .order_by(inbox.c.ReceivedAtUtc, inbox.c.EventId).limit(1).with_for_update()).mappings().first()
        if row is None:
            return False
        original = native.SessionLocal
        native.SessionLocal = sessionmaker(bind=conn, expire_on_commit=False,
                                            join_transaction_mode="create_savepoint")
        try:
            with conn.begin_nested():
                event = validate_event(json.loads(row["PayloadJson"]))
                if (event["environment"], event["eventId"], event["playerProfileId"], event["matchId"]) != (
                    environment, row["EventId"], row["BackendPlayerProfileId"], row["BackendMatchId"]):
                    raise ValueError("Mismatched inbox identity")
                result = analyze(event, analytics, conn)
                body = json.dumps(result, allow_nan=False, sort_keys=True) if result else None
                record(conn, row["EventId"], "processed" if result else "incomplete", body)
        except AwaitingCatalog:
            record(conn, row["EventId"], "awaiting_catalog")
        except Exception as exc:
            log.error("History analysis deferred: %s", type(exc).__name__)
            record(conn, row["EventId"], "retry")
        finally:
            native.SessionLocal = original
    return True


def publish_one(engine, channel):
    with engine.begin() as conn:
        row = conn.execute(select(receipts).where(receipts.c.ResultJson.is_not(None),
            receipts.c.PublishedAt.is_(None)).limit(1).with_for_update()).mappings().first()
        if row is None:
            return False
        channel.basic_publish(exchange="sprintlabs.results", routing_key=RESULT, mandatory=True,
            body=row["ResultJson"].encode(), properties=pika.BasicProperties(
                message_id=row["EventId"], type=RESULT, delivery_mode=2, content_type="application/json"))
        conn.execute(update(receipts).where(receipts.c.EventId == row["EventId"]).values(PublishedAt=now()))
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init-db", action="store_true")
    args = parser.parse_args()
    native = SqlAlchemyRepository()
    if args.init_db:
        metadata.create_all(native.engine)
        return
    from services.Data_service import Data_Service
    from services.LearningAnalytics import LearningAnalytics
    from services.analytics_mode import enabled_diagnoses
    environment = os.environ["MATCH_HISTORY_ENVIRONMENT"]
    if environment != os.environ["CATALOG_ENVIRONMENT"] or os.environ["CATALOG_ENABLED"] != "true":
        raise RuntimeError("Catalog and history environments must match")
    if enabled_diagnoses() - {"language"}:
        raise RuntimeError("History v1 supports language diagnosis only")
    analytics = LearningAnalytics(Data_Service(repository=native))
    while True:
        try:
            params = pika.URLParameters(os.environ["ANALYTICS_AMQP_URI"])
            params.heartbeat = 300
            params.blocked_connection_timeout = 15
            with pika.BlockingConnection(params) as connection:
                channel = connection.channel()
                channel.confirm_delivery()
                while channel.is_open:
                    processed = process_one(native, analytics, environment)
                    sent = publish_one(native.engine, channel)
                    connection.process_data_events(time_limit=0 if processed or sent else 2)
        except Exception as exc:
            log.warning("Analytics worker retry: %s", type(exc).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
