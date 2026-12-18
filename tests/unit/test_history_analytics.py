from pathlib import Path
import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from sqlalchemy import create_engine, select, text
from services.messaging.history_analytics import selected, AwaitingCatalog
from services.storage.history_inbox import BackendHistoryInbox, inbox_table
from server import history_analytics_worker as worker


def test_selected_answers():
    empty = dict(selectedChoiceId=None, selectedAnswer=None, answerText=None, ordering=[], matching=[], dragDrop=[])
    assert selected(dict(empty, selectedAnswer=False)) is False
    assert selected(dict(empty, selectedChoiceId="x")) == "x"
    assert selected(dict(empty, answerText="")) == ""
    assert selected(dict(empty, ordering=[dict(itemId="b", selectedPosition=2),
                                         dict(itemId="a", selectedPosition=1)])) == ["a", "b"]
    assert selected(dict(empty, matching=[dict(leftPairId="a", selectedRightPairId="b")])) == {"a": "b"}
    assert selected(dict(empty, dragDrop=[dict(blankNumber=0, selectedOptionId="x")])) == ["x"]


@pytest.mark.parametrize("failure,expected", [(None, "processed"), (AwaitingCatalog, "awaiting_catalog"),
                                               (RuntimeError, "retry")])
def test_atomic_receipt_and_replay(monkeypatch, failure, expected):
    engine = create_engine("sqlite://")
    native = SimpleNamespace(engine=engine, SessionLocal=None)
    box = BackendHistoryInbox(engine)
    box.initialize_schema()
    worker.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("create table writes (id int)"))
    event = json.loads((Path(__file__).parents[1] / "fixtures/broker/question-history-recorded-v1.json").read_text())
    assert box.receive(event)

    def run(event, analytics, conn):
        conn.execute(text("insert into writes values (1)"))
        if failure:
            raise failure()
        return {"eventId": event["eventId"]}

    monkeypatch.setattr(worker, "analyze", run)
    assert not worker.process_one(native, None, "other")
    assert worker.process_one(native, None, event["environment"])
    assert not box.receive(event)
    assert not worker.process_one(native, None, event["environment"])
    with engine.connect() as conn:
        assert conn.execute(select(inbox_table.c.ProcessingStatus)).scalar_one() == expected
        assert conn.execute(text("select count(*) from writes")).scalar_one() == (0 if failure else 1)
    channel = Mock()
    if not failure:
        channel.basic_publish.side_effect = RuntimeError()
        with pytest.raises(RuntimeError):
            worker.publish_one(engine, channel)
        channel.basic_publish.side_effect = None
        assert worker.publish_one(engine, channel)
    assert not worker.publish_one(engine, channel)
    assert native.SessionLocal is None
