# How to test backend match-history consumption

This guide belongs to the SprintLab Data PR targeting `development`. It covers
receipt only: an event becomes an inbox row with `ProcessingStatus=received` and
`ProcessedAtUtc=NULL`. It does not create students or run analytics. An unknown
player ID is intentionally accepted. See [the full handoff](NOOR-BACKEND-HANDOFF.md)
for the event contract and Noor's remaining identity/analytics work.

The backend change is in a separate repository and has not been deployed. The
mock path below exercises the real broker and Python receiver without that backend.
One match with four humans produces four events; bots produce none.

## 1. Check out the PR and prepare Python

Run from the repository root. These shell examples use Bash on macOS/Linux; a
PowerShell environment example is included below. Use Python 3.11 or 3.12 and Docker.

```sh
git fetch origin
git switch --track origin/feature/match-history-broker
python -m venv .venv
source .venv/bin/activate
python -m pip install 'pika==1.5.1' 'SQLAlchemy>=2,<3' 'PyMySQL>=1.1,<2'
mkdir -p /tmp/noor-broker-test
```

If the local feature branch already exists, switch to it instead of creating it
again. The three dependencies above are sufficient for the standalone mock and
receipt worker. The full API/test suite uses `requirements/test.txt`.

## 2. Start a separate local test broker

```sh
docker run -d --name noor-history-test -p 127.0.0.1:5679:5672 -p 127.0.0.1:15679:15672 -e RABBITMQ_DEFAULT_USER=noor-test -e RABBITMQ_DEFAULT_PASS=local-test-only -e RABBITMQ_DEFAULT_VHOST=match-history-test rabbitmq:4.4-management
```

The sample password is for this temporary local container only. If these ports
are occupied, choose other local ports and adjust the URI/browser URL below.
Wait for RabbitMQ to start, then open <http://127.0.0.1:15679> and log in with
`noor-test` / `local-test-only`. Select the `match-history-test` virtual host.

Set these in **both terminals** used below:

```sh
export MATCH_HISTORY_AMQP_URI='amqp://noor-test:local-test-only@127.0.0.1:5679/match-history-test'
export MATCH_HISTORY_ENVIRONMENT='local-broker-test'
export MATCH_HISTORY_QUEUE='noor.history.test.inbox'
export MATCH_HISTORY_FAILED_EXCHANGE='noor.history.test.failed'
export MATCH_HISTORY_INBOX_DATABASE_URL='sqlite:////tmp/noor-broker-test/inbox.db'
export MATCH_HISTORY_CONSUMER_ENABLED='true'
export MATCH_HISTORY_REQUIRE_SHARED_DATABASE='false'
export MATCH_HISTORY_RETRY_SECONDS='1'
```

On PowerShell, activate `.venv\Scripts\Activate.ps1`, create a temporary folder,
and use `$env:NAME='value'` instead of `export`. For example:

```powershell
New-Item -ItemType Directory -Force "$env:TEMP\noor-broker-test" | Out-Null
$env:MATCH_HISTORY_AMQP_URI='amqp://noor-test:local-test-only@127.0.0.1:5679/match-history-test'
$env:MATCH_HISTORY_ENVIRONMENT='local-broker-test'
$env:MATCH_HISTORY_QUEUE='noor.history.test.inbox'
$env:MATCH_HISTORY_FAILED_EXCHANGE='noor.history.test.failed'
$env:MATCH_HISTORY_INBOX_DATABASE_URL='sqlite:///' + (($env:TEMP + '\noor-broker-test\inbox.db') -replace '\\','/')
$env:MATCH_HISTORY_CONSUMER_ENABLED='true'
$env:MATCH_HISTORY_REQUIRE_SHARED_DATABASE='false'
$env:MATCH_HISTORY_RETRY_SECONDS='1'
```

For later commands, replace `/tmp/noor-broker-test/event.json` with a file in that
Windows temporary folder. Use the same absolute database/file paths in both terminals.

## 3. Initialize test topology and the receipt table

```sh
python -m scripts.mock_match_history setup-local
python -m server.match_history_consumer --init-db
```

`setup-local` refuses non-loopback hosts or any virtual host other than
`match-history-test`. It declares only this test's durable topic exchanges and
quorum queues:

| Purpose | Name |
|---|---|
| Event exchange | `noor.history.test.events` |
| Routing key | `student.question-history.recorded.v1` |
| Consumer queue | `noor.history.test.inbox` |
| Failed exchange | `noor.history.test.failed` |
| Failed queue, binding `#` | `noor.history.test.failed.inbox` |

`--init-db` creates only `BackendMatchHistoryInbox`; it opens no broker connection.
The ordinary worker never initializes its schema implicitly.

## 4. Publish a mock event while the worker is stopped

```sh
python -m scripts.mock_match_history create --output /tmp/noor-broker-test/event.json --environment local-broker-test
python -m scripts.mock_match_history publish --event /tmp/noor-broker-test/event.json
```

`create` performs no network calls. It copies the actual backend-generated
True/False fixture, generates a fresh event ID and match ID, sets current UTC times,
and keeps a synthetic player ID (`900001`). Optional `--match-id` and `--player-id`
accept positive backend-style decimal IDs. Files are not overwritten: keep the
same saved file for duplicate testing; use a new filename to create another event.

`publish` sends persistent JSON with `message_id=eventId`, mandatory routing and
publisher confirmation. The output must include `"routedAndConfirmed": true`.
This confirms broker routing, **not yet database receipt**. A failed/unroutable
publish exits nonzero and prints its exception type without the private URI.

In the RabbitMQ UI, open **Queues and Streams → noor.history.test.inbox**:

- Ready: **1**; Consumers: **0**; Unacked: **0** (on a fresh test).
- This is evidence that the producer reached the broker.
- Do not use “Get messages” on the incoming queue while checking worker intake;
  that can consume or disturb the test message.

## 5. Start the real consumer and check the database

In terminal A, with the same environment:

```sh
python -m server.match_history_consumer
```

Expect a log containing `History delivery outcome=received`. In the broker UI,
Consumers should become **1**, and Ready/Unacked should settle to **0**. A brief
Unacked value of 1 is normal while the receiver commits. Refresh the UI if its
statistics lag. An empty queue alone is not proof of successful storage.

In terminal B, inspect the **exact event** and compare its entire saved payload:

```sh
python - /tmp/noor-broker-test/event.json <<'PY'
import json, sys
from pathlib import Path
from sqlalchemy import create_engine
from server.match_history_consumer import ConsumerSettings
from services.storage.history_inbox import BackendHistoryInbox

event = json.loads(Path(sys.argv[1]).read_text())
settings = ConsumerSettings.from_environment(require_database=True)
engine = create_engine(settings.database_url, hide_parameters=True)
try:
    row = BackendHistoryInbox(engine).get(event['eventId'])
    assert row is not None, 'No durable receipt exists for this event ID'
    assert row['ProcessingStatus'] == 'received'
    assert row['ProcessedAtUtc'] is None
    assert json.loads(row['PayloadJson']) == event
    print({key: row[key] for key in ('EventId', 'BackendMatchId', 'BackendPlayerProfileId', 'ProcessingStatus', 'ReceivedAtUtc')})
    print('PASS: exact event committed; unknown player accepted; analytics not run')
finally:
    engine.dispose()
PY
```

PowerShell users can save only the Python code inside the block to a temporary
`verify_receipt.py`, then run it through stdin **from the repository root** so
`server` and `services` resolve correctly:

```powershell
Get-Content -Raw '<path-to-verify_receipt.py>' | python - '<path-to-event.json>'
```

Use the identical environment.
For a MySQL database, the same fields can also be checked with a DB client:

```sql
SELECT EventId, BackendMatchId, BackendPlayerProfileId, ProcessingStatus,
       ReceivedAtUtc, ProcessedAtUtc, PayloadSha256
FROM BackendMatchHistoryInbox
WHERE EventId = '<eventId printed by create>';
```

**Pass means all three agree:** the publisher got a routed confirmation, the queue
settled with no unacknowledged event, and the exact event exists durably in the inbox.

## 6. Verify duplicates and an offline receiver

While the worker is running, publish the same saved file again:

```sh
python -m scripts.mock_match_history publish --event /tmp/noor-broker-test/event.json
```

Expect `outcome=duplicate`; the original row must retain the same `ReceivedAtUtc`
and hash. It must not create a second student/history or run analytics. Check:

```sql
SELECT COUNT(*) FROM BackendMatchHistoryInbox
WHERE EventId = '<same eventId>';
-- Expected: 1
```

Stop terminal A with Ctrl+C, create a **new filename/event**, and publish it:

```sh
python -m scripts.mock_match_history create --output /tmp/noor-broker-test/offline-event.json --environment local-broker-test
python -m scripts.mock_match_history publish --event /tmp/noor-broker-test/offline-event.json
```

Ready becomes 1 while the worker is stopped. Restart the worker, then run the
verification block against `offline-event.json`. It must become a new durable
receipt. Existing receipts must survive restart. Do not delete the inbox file.

## 7. Check quarantine and storage-failure behavior

The mock publisher deliberately validates normal events before sending, so it
will refuse malformed JSON/schema versions. To exercise the worker's failure
paths with actual malformed broker messages, run the existing local integration
test using backend-generated evidence (section 9), or let an operator publish a
test-only unsupported-version body to this isolated test exchange.

Expected worker behavior:

- Invalid schema, mismatched environment/message ID, or changed existing payload:
  `outcome=quarantined`; no new inbox row; one persistent message on the failed
  queue. The original is ACKed only after a confirmed, routed quarantine publish.
- Unavailable database or failed quarantine routing: `outcome=retry`; original
  remains retryable; receiver backs off and reconnects. It must not report receipt.
- If logs show only a failure type, check private settings/network/schema locally;
  do not paste credential-bearing exception messages into chat or issues.

The automated integration test creates genuine SQL INSERT failure, repairs it,
tests malformed versions, and removes/restores the test failed-queue binding to
verify that failed quarantine never discards the incoming event.

## 8. Test against a staging broker or the actual backend

This PR does not deploy the consumer or the backend publisher. Before a real match
can produce an event, deploy/configure the separate backend change after owner
approval, apply its outbox migration, and explicitly set its environment identity.

For staging, an operator must provide private AMQP credentials/connectivity and
separate staging queue/vhost bindings. The observed VM AMQP port is loopback-bound;
use approved internal networking or a private tunnel. Do not expose it publicly.
Do **not** run `setup-local` to provision or modify the deployed topology.

Configure the worker with the operator-provided staging queue, failed exchange,
`MATCH_HISTORY_ENVIRONMENT=staging`, private AMQP URI and the shared staging MySQL
database. Use `DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD` or
`MATCH_HISTORY_INBOX_DATABASE_URL`; initialize the inbox explicitly. A `local-broker-test`
event sent to a `staging` worker is deliberately quarantined.

To mock a backend send on an operator-approved **isolated staging test binding**:

```sh
python -m scripts.mock_match_history create --output /tmp/noor-broker-test/staging-event.json --environment staging
python -m scripts.mock_match_history publish --event /tmp/noor-broker-test/staging-event.json --exchange '<operator-approved test exchange>'
```

Set the private URI/environment/database/queue first. The publisher checks the
exchange passively and does not create remote topology. Verify the exact inbox
event using section 5. Avoid mixing synthetic records into production analytics.

For the real backend path:

1. Start the data receiver on the intended environment/queue/database.
2. Enable the backend outbox publisher after schema/configuration review.
3. Complete a controlled match through the existing trusted GameServer flow.
4. Check one backend `MatchHistoryOutboxMessages` row per human. Published timestamps
   should appear; `LastFailureType` should clear on success. Record the event IDs.
5. Query the data inbox by those exact IDs and compare match/player IDs and payloads.
   Four humans mean four receipts; a zero-answer human still gets a receipt.
6. Repeat completion and broker delivery: no extra rewards, outgoing events or
   inbox rows. Stop/restart the receiver and verify queued events arrive afterward.

The game server submits HTTP completion facts to the backend. It does not need
broker credentials. This mock/receiver test does not certify the deployed game's
current completion payload; check that separately in staging.

## 9. Automated checks and two-consumer burst test

Install the repository's test dependencies, then run:

```sh
python -m pip install -r requirements/test.txt
python -m pytest tests/unit/test_backend_history_inbox.py tests/unit/test_backend_history_delivery.py tests/unit/test_history_consumer_settings.py tests/unit/test_mock_match_history.py -q
python -m pytest tests/ -q
```

Tests which need live MySQL or backend-generated local broker evidence skip unless
explicitly configured. A skipped test does not prove live MySQL or staging works.

For the real C# → local broker → Python integration, in the backend feature worktree
set `SPRINTLAB_TEST_AMQP_URI` to this local URI and
`SPRINTLAB_AMQP_EVIDENCE_PATH` to an absolute temporary JSON path, then run:

```sh
dotnet test SprintLabs.Tests/Compass.Tests.csproj --no-restore --filter FullyQualifiedName~MatchHistoryAmqpTests
```

In this data worktree, use the same two variables and run:

```sh
python -m pytest tests/integration/test_backend_history_broker.py -q
```

That Python test consumes and cleans up the C# test's unique topology. To run the
300-event burst, instead set `SPRINTLAB_BURST_EVIDENCE_PATH` in both worktrees and
run C# `MatchHistoryBurstAmqpTests`, followed by:

```sh
python -m pytest tests/integration/test_backend_history_burst.py -s -q
```

It starts two real receiver processes, checks all 300 histories/6,000 answers,
interrupts after fifty durable receipts, recovers the remaining 250, then replays
all 300 and asserts no extra rows. These tests require the backend feature branch;
the standalone mock test in sections 1–6 does not.

For deployed Compose replicas, `MATCH_HISTORY_CONSUMER_REPLICAS=2` enables two
processes. Compose forces `MATCH_HISTORY_REQUIRE_SHARED_DATABASE=true`: all
replicas must use the same MySQL inbox. Separate SQLite files per container would
break shared deduplication, so configuration rejects them. The standalone local
worker examples above intentionally use a single persistent host SQLite file.

## 10. Cleanup and common problems

Stop the worker with Ctrl+C. Remove **only the temporary container you created**:

```sh
docker rm -f noor-history-test
```

Keep/delete your temporary event files and SQLite inbox according to your needs;
these examples do not delete them. Do not run queue-purge/drop-table commands on
the VM or shared staging databases to reset a local test.

| Symptom | Check |
|---|---|
| `routedAndConfirmed` never appears | Private URI, test exchange/binding, mandatory return/failure type |
| Ready grows; Consumers 0 | Worker enabled, correct vhost/queue, private network, passive topology check |
| `outcome=retry` | Inbox table exists, DB reachable/writable, failed exchange/binding exists |
| `outcome=quarantined` | Environment identity, schema, message ID, same-ID changed payload/identity conflict |
| Queue empty; no row | Check failed queue and the exact target inbox DB; empty queue alone is insufficient |
| Another mock is a conflict | Use `create` with a new match ID; same match/player must not get a second event ID |
| Compose refuses SQLite | Expected: configure one shared MySQL inbox for container replicas |
| Pika blocking-adapter deprecation warning | Supported by pinned 1.5.1; migrate before upgrading to Pika 2 |

## Recorded verification for this PR

The documented mock workflow was exercised on an isolated local RabbitMQ 4.4 broker with a real receiver process and file-backed inbox. Initial backlog, exact receipt, unchanged duplicate and offline/restart recovery passed; mandatory unroutable publication failed as expected. The corrected PowerShell stdin invocation resolved repository imports. Six mock-helper unit tests passed. After synchronizing with development `8dcf5be`, the full suite reported **364 passed, 9 skipped, 4 xfailed, 7 xpassed**. Existing expected/unexpected-pass baseline statuses are unchanged. No deployed VM broker/database was modified.
