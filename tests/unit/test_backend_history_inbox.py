import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL

from services.messaging.history_event import InvalidHistoryEvent, decode_event
from services.storage.history_inbox import BackendHistoryInbox, ConflictingHistoryEvent


@pytest.fixture
def event():
    path = Path(__file__).parents[1] / 'fixtures/broker/question-history-recorded-v1.json'
    return json.loads(path.read_text(encoding='utf-8'))


def test_real_backend_contract_preserves_false_and_unknown_telemetry(event):
    event['playerProfileId'] = '9223372036854775807'
    received = decode_event(json.dumps(event).encode())
    assert received['playerProfileId'] == '9223372036854775807'
    assert received['answers'][0]['response']['selectedAnswer'] is False
    assert received['answers'][0]['elapsedSeconds'] == 1.2
    assert received['answers'][0]['timedOut'] is None
    assert received['answers'][0]['stressTrigger'] is None


@pytest.mark.parametrize('change', [
    lambda e: e.update(schemaVersion=2),
    lambda e: e.update(schemaVersion=True),
    lambda e: e.update(playerProfileId=101),
    lambda e: e.update(matchId='0'),
    lambda e: e.update(environment=''),
    lambda e: e['answers'][0].update(sequence=2),
    lambda e: e['answers'][0].update(elapsedSeconds=1200),
    lambda e: e['answers'][0].update(answerTimeMs=-1),
    lambda e: e['answers'][0]['response'].update(selectedAnswer='false'),
])
def test_malformed_or_unsupported_events_are_rejected(event, change):
    change(event)
    with pytest.raises(InvalidHistoryEvent):
        decode_event(json.dumps(event).encode())


def test_duplicate_json_keys_are_not_silently_overwritten():
    with pytest.raises(InvalidHistoryEvent):
        decode_event(b'{"schemaVersion":1,"schemaVersion":2}')


def test_unknown_player_is_received_durably_without_student_registration(tmp_path, event):
    url = URL.create('sqlite', database=str(tmp_path / 'inbox.db'))
    engine = create_engine(url)
    inbox = BackendHistoryInbox(engine)
    inbox.initialize_schema()
    assert inbox.receive(event) is True
    engine.dispose()

    restarted_engine = create_engine(url)
    restarted = BackendHistoryInbox(restarted_engine)
    stored = restarted.get(event['eventId'])
    assert stored['ProcessingStatus'] == 'received'
    assert stored['ProcessedAtUtc'] is None
    assert json.loads(stored['PayloadJson']) == event
    assert inspect(restarted_engine).get_table_names() == ['BackendMatchHistoryInbox']
    assert restarted.receive(event) is False
    restarted_engine.dispose()


def test_concurrent_redelivery_inserts_only_one_receipt(tmp_path, event):
    engine = create_engine(URL.create('sqlite', database=str(tmp_path / 'inbox.db')))
    inbox = BackendHistoryInbox(engine)
    inbox.initialize_schema()
    with ThreadPoolExecutor(max_workers=6) as pool:
        inserted = list(pool.map(lambda _: inbox.receive(copy.deepcopy(event)), range(12)))
    assert sum(inserted) == 1
    engine.dispose()


def test_same_id_with_changed_payload_is_not_mistaken_for_a_safe_duplicate(tmp_path, event):
    engine = create_engine(URL.create('sqlite', database=str(tmp_path / 'inbox.db')))
    inbox = BackendHistoryInbox(engine)
    inbox.initialize_schema()
    inbox.receive(event)
    changed = copy.deepcopy(event)
    changed['match']['matchCode'] = 'different-match-code'
    with pytest.raises(ConflictingHistoryEvent):
        inbox.receive(changed)
    assert json.loads(inbox.get(event['eventId'])['PayloadJson']) == event
    engine.dispose()


def test_new_event_id_for_same_player_match_is_a_conflict(tmp_path, event):
    engine = create_engine(URL.create('sqlite', database=str(tmp_path / 'inbox.db')))
    inbox = BackendHistoryInbox(engine)
    inbox.initialize_schema()
    inbox.receive(event)
    repeated = copy.deepcopy(event)
    repeated['eventId'] = str(uuid4())
    with pytest.raises(ConflictingHistoryEvent):
        inbox.receive(repeated)
    engine.dispose()
