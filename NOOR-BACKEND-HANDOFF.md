# Backend → SprintLab Data: completed-match history handoff

Date: 2026-12-12. Owner of the next analytics integration: Noor.

## Status — read this first

This implements the **receive now, continue analytics later** option requested by
the backend owner. The durable event, backend outbox, data-service inbox and
manual-ack delivery policy, AMQP adapters and opt-in workers are implemented and
tested locally. The user approved `RabbitMQ.Client` **7.3.0** and Python `pika`
**1.5.1**, both pinned. **No messages have been published to the live broker.**

This data-service branch targets `development` for PR review. The backend sender
is a separate local change and has not been deployed. There has been no feature
merge, deployment, live database migration, student registration, or analytics
processing. The user must review before merge/deployment. A received inbox row
means **received**, not diagnosed.

Start with [NOOR-BROKER-TESTING.md](NOOR-BROKER-TESTING.md) for executable local
setup, a mock backend publisher, queue/inbox checks, replay/restart verification,
and the later real-backend staging acceptance steps.

Feature branches are `feature/match-history-broker` in both repositories:

- Backend base: `MostafaElsadaad/SprintLabsBE`, development `b794604`.
- Data base: `noorshehab/SprintLab-Data`, initially `90af6b5`; synchronized with
  development `8dcf5be` before PR publication.
- Backend worktree: `K:/Projects/worktrees/backend-match-history-broker`.
- Data worktree: `K:/Projects/worktrees/data-match-history-broker`.

Existing unrelated work in the original checkouts was preserved.

## Why this shape

The Unity dedicated server already submits a completed match to the backend. The
backend validates the human roster and match facts, saves typed selections where
available, and awards progression in a transaction. Replaying completion returns
the previous result and must not award or publish the match again.

Publishing directly inside that transaction would make broker outages block
rewards. Publishing only after committing without an outbox could lose events if
the backend crashed between the two operations. Instead, immutable outgoing
events commit **with** match completion. Background delivery retries them later.

The data service cannot assume that a backend player is an existing student, or
that a backend match is a match previously created by its own `/matches` endpoint.
The inbox therefore has no student/match foreign key and does not call analytics.
It retains the event so Noor can implement those mappings explicitly.

## Trigger, cardinality and trust

The trigger is the first successful backend completion of a match, not a Unity
client callback and not each individual answer. Registration alone emits nothing.
For each registered **human** player in that match, one event is persisted.

- Two humans plus a bot slot produce two events, not three.
- A human who answered no questions still produces an event with `answers: []`.
- Repeating completion produces no new event IDs or payloads.
- Invalid or rolled-back completion produces no committed outgoing events.
- This does not backfill matches completed before the change is deployed.

The existing GameServer authorization remains in place. No public browser/player
endpoint was added. IDs and match membership come from the backend's registered
human roster. Typed selections are validated against the published question bank
where they were supplied. Rewards are never accepted from the new event receiver.

## Broker topology observed read-only

The existing broker runs in the `sprintlabs-rabbitmq` container on the API VM.
Its AMQP and management ports are loopback-bound on the host. **Do not expose
them publicly to make this work.** Use an approved internal network/tunnel and
private service credentials when configuring deployment.

| Item | Existing value |
|---|---|
| Virtual host | `sprintlabs` |
| Outgoing exchange | `sprintlabs.events`, durable topic |
| Event routing key | `student.question-history.recorded.v1` |
| Receiving queue | `sprintlabs.diagnostics`, durable quorum |
| Quarantine exchange | `sprintlabs.dead-letter`, durable topic |
| Quarantine queue | `sprintlabs.failed`, durable quorum, binding `#` |
| Reserved result exchange/queue | `sprintlabs.results` → `sprintlabs.backend-results` |

The result path is not part of this change. No automatic diagnosis result is
published back to the backend. Queue arguments currently only specify quorum;
do **not** assume rejected deliveries will automatically dead-letter. A permanent
failure must be published to the quarantine exchange with confirmation before
the original message is acknowledged.

Staging and production must use separately reviewed queue/vhost configurations.
The `environment` field helps identify records; it is not a replacement for
queue isolation, credentials or access control. No topology was changed here.

## Event contract, version 1

Canonical event type: `student.question-history.recorded.v1`.
AMQP `message_id` must equal JSON `eventId`. The producer must use persistent
messages, mandatory routing, and publisher confirmation. The message body is
UTF-8 JSON. JSON bodies up to 16 MiB are accepted by the intake validator; the
existing match-completion HTTP request is limited to 4 MiB.
The producer serializes transport JSON without HTML escaping to avoid inflating
accepted fill-blank responses beyond the receiver limit. Never embed these raw
JSON bodies directly in HTML. Large-history regression coverage verifies 1,000
answers containing 3,000 `<` characters each without truncation.

See [the example event](tests/fixtures/broker/question-history-recorded-v1.json) for a complete real test-generated
message, and [the typed fixtures](tests/fixtures/broker/typed/) for one produced through real backend match
completion for each of the six supported question types. These are synthetic
test fixtures, not a production question bank or real player records.

| Field | Meaning |
|---|---|
| `eventId` | Stable canonical UUID, allocated once in the outbox |
| `eventType`, `schemaVersion` | Event name above and integer `1` |
| `source` | `sprintlabs.backend` |
| `environment` | Configured backend environment identity, e.g. `staging` |
| `occurredAtUtc` | Backend completion time, ISO UTC |
| `matchId` | **Backend** match primary key, decimal string |
| `playerProfileId` | **Backend player-profile** primary key, decimal string |
| `match` | Code, optional Mirror room, type, optional school/community, UTC start/end, total slots |
| `result` | Placement, winner flag, correct/wrong counts, max streak and aggregate measured times |
| `answers` | Original chronological order **for this player**, including repeated question IDs |

All backend database identifiers are decimal strings, preserving the full positive
Int64 range. Do not parse them through JavaScript `Number`. A player-profile ID
is **not** the backend account/UserId, email, name, or an existing DS student ID.
No personal identity, authentication tokens, question text, or correct-answer bank
is included.

### Each answer

| Field | Meaning |
|---|---|
| `sequence` | Consecutive order from 1 within this player's event |
| `questionId` | Shared question UUID when the typed response was supplied; otherwise null |
| `legacyQuestionId` | Optional old numeric backend question ID, kept separately as a decimal string |
| `questionType` | Backend type; typed responses use the six cases below |
| `isCorrect` | Dedicated-server/backend completion fact |
| `answerTimeMs`, `questionTimeMs` | Elapsed and allowed time in milliseconds |
| `elapsedSeconds`, `allowedSeconds` | The same times divided by 1000, without whole-second rounding |
| `streakBeforeAnswer`, `streakAfterAnswer` | The validated per-player streak sequence |
| `timedOut`, `stressTrigger`, `hintsUsed` | Currently null: these facts are not retained by the completion request |
| `response` | Typed selected-answer object, or null when unavailable |

**Do not invent missing facts.** A missing response is not proof of a timeout,
an incorrect answer is not a stress event, and unknown hint usage is not zero.
Legacy/missing selections remain accepted as incomplete history. Do not invent
UUIDs for old numeric question IDs or send incomplete data through analytics
that assumes those UUIDs are known.

### Typed selections

The `response` object always has these six keys; inactive scalar keys are null
and inactive collection keys are empty lists. Exactly the appropriate response
is active:

| Question type | Active value |
|---|---|
| `MCQ` | `selectedChoiceId`: shared option/choice ID |
| `TrueOrFalse` | `selectedAnswer`: boolean; **false is a real answer** |
| `FillBlank` | `answerText`: original typed string |
| `Ordering` | `ordering`: `{itemId, selectedPosition}` list |
| `MatchingPairs` | `matching`: `{leftPairId, selectedRightPairId}` list |
| `DragAndDrop` | `dragDrop`: `{blankNumber, selectedOptionId}` list |

Selections and collection ordering are preserved. Answer positions are not
question IDs, option text is not an option ID, and a repeated question is still
a separate attempt identified by event + sequence. Shared question/option IDs
must match the DS question bank before Noor invokes its models.

## Backend changes

`MatchProgressionService` stages the per-human snapshots before the same final
`SaveChanges`/transaction commit as rewards and history. The new table is
`MatchHistoryOutboxMessages`:

- Stable event ID and immutable `PayloadJson`.
- Unique `(MatchId, PlayerProfileId)` so replay cannot create another event.
- Created/due/published UTC timestamps, attempt count, expiring lease ID/time,
  and the last failure's **type** only.
- Existing match/player foreign keys with restricted deletion.

`MatchHistoryOutboxDispatcher` claims one due event with a conditional SQL UPDATE,
so multiple API/worker processes cannot claim the same active lease. A successful
publish marks it published. Failure clears the lease and schedules an exponential
retry capped at five minutes. A crash releases ownership through lease expiry.

If the broker accepted an event but the publisher crashed before recording that
fact, the exact same ID/payload can be sent again. **At-least-once transport is
intentional; there is no exactly-once network claim.** The receiver's inbox is the
duplicate guard. Exception messages/payloads/connection URIs are not logged.

There is an additive EF migration `20261212143729_MatchHistoryBrokerOutbox` and a
reviewable `specs/033-match-history-broker/migration.sql` in the backend repository. It creates the new table/indexes/FKs;
it has not been applied to a live database. Apply the reviewed migration before
deploying backend code that writes to the new table.

Outgoing capture occurs on completion; disabling the eventual publisher is a
delivery pause, not deletion of pending history. Old completed matches are not
automatically replayed. Cleanup/retention of published events requires a separately
reviewed operational decision; no rows are automatically deleted here.

## Data-service changes

Files are in the `feature/match-history-broker` data worktree:

- `services/messaging/history_event.py`: JSON/schema/ID/time/order/result and typed
  response validation. Unsupported versions, duplicate JSON keys and non-finite
  numbers are rejected without logging their input.
- `services/storage/history_inbox.py`: SQLAlchemy durable raw-event inbox.
- `services/messaging/history_delivery.py`: manual-ack/quarantine/requeue policy.
- `server/match_history_consumer.py`: opt-in AMQP worker, passive topology checks,
  prefetch of one, publisher-confirmed quarantine, reconnect and shutdown handling.
- `docker-compose.yml`: optional `broker` profile for the separate consumer process.
- `tests/unit/test_backend_history_*.py`: persistence, duplicates, contract and
  acknowledgement failure tests.
- `tests/fixtures/broker/typed/`: the backend-generated examples accepted by Python.

`BackendMatchHistoryInbox` stores `EventId`, source/environment, backend match/player
IDs, canonical payload, SHA-256, received UTC time, `ProcessingStatus='received'`,
and `ProcessedAtUtc=NULL`. It deliberately does not insert students or call
`LearningAnalytics.complete_match`.

There is a unique event ID and a unique source/environment/match/player identity.
An identical redelivery returns a duplicate result without rewriting anything.
Changing an existing event's payload, or assigning a second event ID to the same
player/match, is a conflict for quarantine, not a silent overwrite.

The SQLAlchemy table supports MySQL LONGTEXT; SQLite is used for local persistence
and concurrency tests. `BackendHistoryInbox(engine).initialize_schema()` is an
explicit schema-initialization operation. Nothing automatically creates the table
in API startup, and no live schema initialization has been run.

Delivery policy:

1. Decode and validate the body; require AMQP message ID to match the event.
2. Commit an inbox row, or verify an identical committed duplicate.
3. Only then ACK the original delivery.
4. Storage failures NACK/requeue and stop consumption so the transport can back off.
5. Permanent contract/identity conflicts go to confirmed durable quarantine first.
6. If quarantine fails, keep the original retryable; do not discard it.

The actual AMQP adapters were exercised together using an isolated local RabbitMQ
4.4 broker and durable quorum queues. The C# completion/dispatcher published real
events consumed by the Python worker into a file-backed SQLite inbox. This is
local integration evidence, not a deployment or a test against the live broker.

## Noor's next integration steps

1. After owner approval, initialize the inbox in the intended staging database and
   configure credentials privately using the steps below. The workers default to
   disabled and must use reviewed environment-specific topology.
2. Choose a durable identity mapping keyed by `(source, environment, playerProfileId)`.
   Look up/create the DS student only when processing an inbox event; preserve the
   mapping across restarts. Do not assume backend user IDs or display names match
   DS student IDs. Likewise map backend match IDs instead of using the DS `/matches`
   creation flow to fabricate a different question-selection session.
3. Verify all shared question/option IDs exist in the intended DS bank. Preserve
   incomplete events for reconciliation; missing UUID/selection/telemetry must not
   be guessed from the legacy ID or correctness flag.
4. Implement a separate typed response adapter for each of the six question types.
   Do not flatten ordering/matching/drag-drop into a single MCQ option ID. Preserve
   decimal seconds and false boolean answers.
5. Make response insertion and downstream model updates retry-safe before processing
   the inbox. `(eventId, sequence)` identifies an attempt. Existing analytics calls
   are not automatically made idempotent by this transport work; a crash halfway
   through multi-step processing must not train/write the same response twice.
6. Mark an inbox row processed only when the corresponding durable processing
   checkpoint/side effects have completed. A zero-answer event can register/map a
   student if desired but must not be forced through an API requiring answers.
7. Diagnosis/treatment results flowing back through `sprintlabs.results` are a future
   contract and are not implied by receipt. Agree that contract separately.

## Configuration and rollout review

The backend option section is `MatchHistoryBroker`. Proposed private runtime
settings (no credentials are committed):

```text
MatchHistoryBroker__Enabled=false
MatchHistoryBroker__EnvironmentName=staging
MatchHistoryBroker__ConnectionUri=<private AMQP URI, injected securely>
MatchHistoryBroker__Exchange=sprintlabs.events
MatchHistoryBroker__RoutingKey=student.question-history.recorded.v1
MatchHistoryBroker__PollIntervalSeconds=5
MatchHistoryBroker__PublishTimeoutSeconds=15
MatchHistoryBroker__LeaseSeconds=120
```

The API registers `MatchHistoryOutboxWorker`; it returns without connecting when
disabled. When enabled, it drains due rows using a shared, lazily opened AMQP
connection and confirmed channel. The publisher is a singleton; a semaphore
serializes channel access. Every successful call includes publisher confirmation.
Closed/failed sessions are discarded and reopened on the next outbox attempt;
the publisher never silently retries an ambiguous send. Session creation passively
verifies the exchange. Host shutdown disposes the shared resources. It never
creates broker topology. Configuration
validation requires a lowercase environment identity and a lease at least 30
seconds longer than the publish timeout. Restart to apply configuration changes.
`MatchHistoryBroker__EnvironmentName` is required **even when publishing is
disabled**, because completion always captures immutable snapshots. There is no
implicit `local` identity or framework-environment fallback. Configure this and
apply the migration before starting the new backend. Use `local` explicitly for
local work, `staging` for staging and `production` for production, matching the
receiver exactly. A pre-existing framework setting such as
`ASPNETCORE_ENVIRONMENT=Development` does not identify the deployment's data.

The independent data worker uses these private environment settings:

```text
MATCH_HISTORY_CONSUMER_ENABLED=false
MATCH_HISTORY_AMQP_URI=<private AMQP URI, injected securely>
MATCH_HISTORY_ENVIRONMENT=staging
MATCH_HISTORY_QUEUE=sprintlabs.diagnostics
MATCH_HISTORY_FAILED_EXCHANGE=sprintlabs.dead-letter
MATCH_HISTORY_RETRY_SECONDS=5
MATCH_HISTORY_REQUIRE_SHARED_DATABASE=false
```

For durable storage, use the existing `DB_HOST`, `DB_PORT` (default 3306), `DB_NAME`,
`DB_USER`, `DB_PASSWORD` settings, or explicitly supply
`MATCH_HISTORY_INBOX_DATABASE_URL`. Only MySQL or file-backed SQLite is accepted;
in-memory storage is rejected. Do not use a disposable container filesystem for a
SQLite production inbox. The worker does not load `.env` itself; inject the
environment through the process supervisor or compose `env_file`.

After reviewing the target database, initialize only the inbox table explicitly:

```sh
python -m server.match_history_consumer --init-db
```

This command requires database settings and opens no broker connection. It does
not run automatically at API or consumer startup. Run the receiver separately:

```sh
python -m server.match_history_consumer
```

With the optional compose profile, first configure the private settings in the
deployment environment, then use `docker compose --profile broker up -d history-consumer`.
That service explicitly enables consumption; the module defaults to disabled.
Set `MATCH_HISTORY_CONSUMER_REPLICAS=2` in compose's interpolation environment
or its `.env` file to start two independent consumer processes; default is one.
Alternatively use `docker compose --profile broker up -d --scale history-consumer=2 history-consumer`.
Each process keeps prefetch one and owns its own connection/channel and ACKs.
Every replica must use **the same durable inbox database**. The compose service
forces `MATCH_HISTORY_REQUIRE_SHARED_DATABASE=true`, which requires MySQL during
worker configuration and explicit schema initialization. A SQLite URL fails
configuration before opening a broker connection. Separate container-local SQLite
files do not provide shared deduplication and are not a valid scaled deployment.
Direct local processes retain the default false flag and can use SQLite for tests. The
replica setting controls receipt throughput; Noor's future analytics processor
needs its own retry/concurrency design. There is no automatic scaling here.
Review container-to-broker/database connectivity before starting it. No host ports
or live network changes are supplied by this change, and the API's ordinary compose
startup remains unchanged. Both adapters perform passive topology checks; an
operator must provision the reviewed queue/bindings/exchanges first.

The receiver checks `MATCH_HISTORY_ENVIRONMENT` against each event before storing
it. A mismatched environment is quarantined; separate queues/vhosts are still
required. It uses manual ACKs, prefetch one, bounded MySQL connect/read/write
timeouts and reconnect backoff. The pinned Pika 1.5.1 blocking adapter is supported
but emits a deprecation warning; migration to the newer connection adapter is
required before a future Pika 2 upgrade.

After user approval of the completed implementation, the staged rollout should:

1. Review schema SQL, environment identity and stage/prod queue isolation.
2. Apply only the additive outbox/inbox schemas to staging.
3. Deploy the receiver and backend with publishing/consuming initially disabled.
4. Configure private service credentials and the exact reviewed topology.
5. Enable the receiver, then publishing; complete a controlled staging match.
6. Verify one outbox event/inbox row per human and matching stable IDs. Verify an
   existing unknown DS player is accepted as a receipt without failing the match.
7. Repeat completion and broker delivery; prove no extra rewards or inbox rows.
8. Interrupt broker/receiver and confirm later delivery; test quarantine in isolated
   staging/test queues, not by poisoning another environment's shared queue.
9. Review the evidence before considering production promotion.

Rollback: pause delivery/consumption first and preserve pending/inbox records. An
older backend can ignore the added outbox table. Do not drop a table to roll back
application code; that destroys the retained delivery evidence.

## Local verification and limitations

Backend tests use the existing .NET suite. The new tests exercise completion rollback,
replay, the human/bot boundary, all typed selections, retry timing, expired leases,
two-worker ownership and failure to record a confirmed send. Receiver tests exercise
restart persistence, concurrent duplicates, changed payloads, unknown players,
contract validation and ACK/quarantine failure boundaries.

The six typed fixtures were emitted by the actual backend completion service and
then parsed by Python. This checks the cross-language payload rather than two
independently invented examples.

Opt-in MySQL tests and staging/production broker tests have not been run. The local
broker test used its own loopback port, test vhost, credentials and unique queues.
No services, queues, users, schemas or records on the VM were modified. Never paste
broker/DB credentials into this file or send credential-bearing logs to diagnose
connection failures.

## Verification results for this prepared change

- Full regression results: backend **840 passed, 20 skipped, zero failures**; data **364 passed, 9 skipped, 4 xfailed, 7 xpassed**. Baseline expected/unexpected-pass statuses are unchanged. `dotnet build SprintLabs.sln --no-restore --verbosity quiet` succeeded with zero errors.
- The final review found and corrected implicit environment identity and oversized
  escaped JSON issues. Five regression cases passed (omitted/invalid environment,
  explicit environment, and large accepted completion). Python accepted the actual
  **3,438,549-byte** backend event containing all 1,000 full answer strings.
- Actual local AMQP checks: **5 backend tests and 2 cross-language Python tests
  passed**, including mandatory unroutable-publish failure, persistent quorum
  delivery, duplicate receipt, database failure/recovery, malformed-event quarantine
  and unavailable quarantine routing without discarding the original delivery.
- EF generated the additive migration and scoped MySQL SQL using the Infrastructure
  design-time factory. The SQL was reviewed; no database update command was run.
- Local tests opt in with `SPRINTLAB_TEST_AMQP_URI` pointing to a loopback broker
  using vhost `match-history-test`. Set `SPRINTLAB_AMQP_EVIDENCE_PATH` to a temporary
  JSON path, run the C# `MatchHistoryAmqpTests`, then the Python
  `tests/integration/test_backend_history_broker.py` test with the same settings.
  The latter starts the real worker and cleans up only its unique test topology.
  Ordinary regression runs leave these two variables unset.

These results validate the persistence, contract, delivery policy and local AMQP
transport. MySQL deployment behavior, private networking and a controlled staging
match still require verification after the user's approval to deploy.

## Burst refinement

The owner approved retaining per-player events and refining connection reuse,
consumer concurrency and burst verification. See `refinement-plan.md` and
`burst-verification.md` in the backend spec folder for reproducible commands,
actual workload, measurements and limitations. The refined publisher opens one
connection/channel for a healthy session, rather than one for each event. A local
test observes the broker's connection/channel inventory while thirty concurrent
calls publish; another forcibly closes that publisher's local broker connection
and verifies the next attempt opens a new session. A canceled call before sending
does not tear down a healthy session. Publisher failures still propagate to the
durable outbox and keep the same event ID for retry.

## Local burst evidence copy


Date: 2026-12-12. Local evidence recorded before PR publication; no feature merge or deployment.

## Workload and assertions

Ten independently registered matches, each containing thirty distinct human
players, completed from ten concurrent tasks with independent relational contexts.
There were 300 distinct players and 6,000 answers (twenty per player). The real
completion service atomically retained 300 immutable outgoing histories. Replaying
all ten completions left the exact event IDs and payloads unchanged.

The actual outbox dispatcher drained those events through the refined publisher
into an isolated local RabbitMQ 4.4 durable quorum queue. All 300 outbox rows were
marked published only after mandatory routed publication and confirmation. Payload
size in the final run was 1,953,650 bytes in total. No live broker was used.

Two real Python worker processes consumed against one file-backed SQLite inbox.
A test-only SQL trigger forced INSERT failure after fifty committed receipts. Both
workers requeued failed deliveries; after terminating them, fifty rows remained
durable and 250 messages remained ready. After removing the trigger and restarting
the workers, all remaining messages were received with exact JSON payloads. A test
write lock ensured both replicas subscribed before releasing the backlog. The
restarted workers received 124 and 126 messages respectively. All 300 events were
then published again: 300 duplicate outcomes, still exactly 300 inbox rows, no
quarantine messages and no analytics processing.

## Measurements and limits

In the final local run, the ten concurrent completion tasks finished in **3.37 s**.
The subsequent confirmed outbox drain took **10.76 s**. After receiver restart,
the remaining 250 receipts took **2.75 s**, including process startup and waiting
for both subscriptions. The intentional interruption and total receipt recovery
phase took **4.06 s**; publishing and acknowledging the duplicate replay took
**1.61 s**.

These are separate sequential test phases, not an end-to-end production latency
measurement. The local Windows/Docker/SQLite filesystem and serialized SQLite
transactions affect timings. This verifies delivery/recovery for the stated
workload; it does not establish a production SLA, continuous arrival capacity,
maximum-payload capacity, live MySQL throughput or staging connectivity. Repeat
representative acceptance tests on staging after owner approval to deploy.

## Connection lifecycle and concurrency checks

`MatchHistoryPublisherReuseAmqpTests` observed thirty concurrent sends using one
connection and one channel. A canceled call before sending retained that healthy
session. Disposing the publisher removed the session and prevented further sends.
The recovery test verified an unroutable mandatory send fails, repaired routing
works on the next attempt, a broker-forced connection closure creates a different
connection, and publishing after exchange deletion fails then recovers after the
exchange/binding is restored. Failures are not silently resent by the publisher.

Compose configuration rendering verified replica settings one and two, no exposed
consumer ports, and forced `MATCH_HISTORY_REQUIRE_SHARED_DATABASE=true`. Unit tests
first reproduced acceptance of container-local SQLite, then verified it is rejected
with this flag, including explicit schema initialization. MySQL settings validate
without opening a connection; live MySQL behavior is still unverified.

## Reproduction

Use only an isolated local test broker. The tests require a loopback AMQP URI with
vhost `match-history-test`. Provision a temporary user and pass credentials through
the local test environment, not tracked files. Local broker example ports are
5679 for AMQP and 15679 for management; do not reuse production credentials.

Set `SPRINTLAB_TEST_AMQP_URI`, and for inventory/reconnect tests set
`SPRINTLAB_TEST_RABBITMQ_MANAGEMENT_URI` to the matching loopback management URL.
Set `SPRINTLAB_BURST_EVIDENCE_PATH` to an absolute temporary JSON path, then run:

```sh
dotnet test SprintLabs.Tests/Compass.Tests.csproj --no-restore --filter FullyQualifiedName~MatchHistoryPublisherReuseAmqpTests
dotnet test SprintLabs.Tests/Compass.Tests.csproj --no-restore --filter FullyQualifiedName~MatchHistoryBurstAmqpTests
```

In the data worktree, using the same AMQP URI and burst evidence path:

```sh
python -m pytest tests/integration/test_backend_history_burst.py -s -q
```

`SPRINTLAB_BURST_RESULT_PATH` optionally writes measurements to a temporary JSON
file. Successful C# burst tests leave only their unique `history-burst-<uuid>`
topology for Python; the Python test validates those names and owns its cleanup.
Without an evidence path, C# cleans its topology. The temporary backend database
is removed by its owning test. Keep AMQP/evidence variables unset for ordinary
regression runs; tests skip rather than connect implicitly.

## Review disposition

The independent review's important storage finding was fixed with test-first
MySQL enforcement for Compose. The two-consumer startup race was treated as an
important verification issue and fixed with a subscription barrier. A fixed-delay
connection-close check was replaced by observing disappearance/replacement, and
channel-close recovery was added to the existing recovery test. RabbitMQ's abort
timeout now explicitly uses its five-second minimum.

Deferred minor: cancellation **while a publisher confirmation is pending** has
not been separately fault-injected. Pre-send cancellation, broker connection loss,
channel failure, mandatory returns and outbox confirmed-but-unrecorded retries are
covered. This gap does not claim exactly-once delivery; ambiguous sends always
retain at-least-once semantics and receiver deduplication.

Ruling: use independently scaled processes and shared MySQL for Compose rather
than shared Pika channels or container-local SQLite. This preserves manual-ACK
ownership and cross-replica deduplication; container deployment requires MySQL
configuration. Live MySQL/staging and maximum-payload capacity were outside this
local verification; treating them as certified would risk rollout failures, so
they remain explicit acceptance checks before production promotion.

## PR publication verification

The feature branch was synchronized with development `8dcf5be`. The new standalone mock CLI and testing guide were exercised against an isolated local RabbitMQ 4.4 container: initial backlog, exact durable receipt, unchanged duplicate, offline backlog/restart recovery and mandatory unroutable-publish failure. Six mock-helper unit tests passed. Final full Python suite after the development update: **364 passed, 9 skipped, 4 xfailed, 7 xpassed**; baseline expected/unexpected-pass statuses unchanged. No live broker or database was modified. See NOOR-BROKER-TESTING.md for runnable steps.
