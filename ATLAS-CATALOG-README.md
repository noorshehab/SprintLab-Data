# Atlas catalog integration for SprintLab Data

Staging deployment verified 2026-12-13: feature commit `b2cb089`, runtime image
`noxed-catalog/data:b2cb089`, with private ingestion enabled for `staging` and
dedicated durable `Noxed_Catalog_Staging` storage. Existing native staging data was
retained. No question release was approved automatically and production was not
changed. This is a manual feature rollout; integrate the feature source and retain
the catalog variables before the next normal CI deployment, which currently
rewrites its `.env`. Private runtime configuration and backups are retained on the
host under `/opt/noxed-staging/catalog-release-20261213`.

Atlas owns authored content and shared identities. This feature receives an immutable
publication into a durable catalog database, validates every dependency, and returns
`ready` only after the complete local transaction commits. Backend activation is a
separate operation that verifies this receipt. Saving an Atlas draft does not publish.

## Configuration and explicit schema initialization

The feature is disabled by default. Set these variables on the Data process:

| Variable | Meaning |
| --- | --- |
| `CATALOG_ENABLED` | `false` by default; set `true` to enable private routes and native catalog reads. |
| `CATALOG_ENVIRONMENT` | Exact environment name from the Atlas target/manifest, such as `staging`. |
| `CATALOG_API_KEY` | Private service secret of at least 32 characters. Every catalog route requires `X-Catalog-Key`. |
| `CATALOG_DATABASE_URL` | Explicit durable SQLAlchemy MySQL URL or file-backed SQLite URL. Memory databases are rejected. |

Use a separate database/file for each environment. Provision its database/directory
and database account before initialization. Example URL forms are
`mysql+pymysql://USER:PASSWORD@HOST/DATABASE?charset=utf8mb4` and
`sqlite:///C:/data/sprintlab-catalog-staging.sqlite`.
Keep credentials in the deployment secret store. No key is accepted in a URL or
substituted with a human token. Comparison is constant-time; a short/missing key
fails closed. Disabled routes return 404. Enabled invalid configuration prevents
normal service construction rather than silently bypassing publication.

Run this command explicitly with the target configuration already set:

```powershell
python -m server.catalog_admin init-db
```

It creates only the new `catalog_*` tables and is idempotent. Startup, inventory,
imports and reads never create tables or migrate the existing native schema.
No existing question/student/history table is truncated, recreated, or rewritten.
The catalog database must remain durable even when legacy `STORAGE_MODE=memory`.
The normal application runs with `python -m uvicorn server.main:app`.
Use private HTTPS ingress in deployed environments; explicitly configured loopback
HTTP targets are for local verification only. Data does not accept target URLs or
make outbound requests as part of publication.

## Wire contract

All routes below require `X-Catalog-Key`; JSON fields and statuses are case-sensitive.
Hash exact UTF-8 string bytes, not a parsed/re-serialized projection.

| Method/path | Request | Result |
| --- | --- | --- |
| `POST /internal/catalog/releases` | `{manifestJson, manifestSha256}` | Durable `staging` receipt; identical retries reuse it. |
| `PUT /internal/catalog/releases/{publicationId}/chunks/{index}` | `{chunkJson, chunkSha256}` | Validated durable chunk receipt. Index is nonnegative. |
| `POST /internal/catalog/releases/{publicationId}/finalize` | Empty body | Atomic canonical import and committed `ready` receipt. Incomplete dependencies/conflicts return 409. |
| `GET /internal/catalog/releases/{publicationId}` | None | Exact manifest question set/hashes, status, received counts; absent release returns 404. |
| `GET /internal/catalog/contexts/{contextId}` | None | Environment, generation 0 and empty active IDs. Backend owns activation/generations. |
| `POST /internal/catalog/inventory` | `{environment, questions:[{questionId,sourceJson,sourceSha256}]}` | Read-only `missing`, `identical`, `adoptable`, or `conflict` classifications. |

A manifest is schema version 1, exactly one context/environment, and 1 through 5000
unique questions. It includes `publicationId`, `contextId`, `expectedGeneration`,
question IDs/source hashes/optional predecessor IDs, complete taxonomy context +
units/lessons/skills, and assets with image IDs, SHA256, byte lengths, and `image/png`.
The source is one exact Atlas service-export question object. A chunk string is
`{questions:[{questionId,sourceJson}],assets:[{imageId,pngBase64}]}`. See the frozen
six-type example in [tests/fixtures/catalog-contract.json](tests/fixtures/catalog-contract.json).

The actual outer HTTP body is bounded to 16 MiB, including streamed bodies without
Content-Length. Raw chunks and aggregate inventory source strings are bounded to
8 MiB. Each chunk/inventory batch has at most 25 question records. Each PNG is at
most 5 MiB; signature, chunk boundaries/checksums, header fields and dimensions are
checked without decompressing untrusted pixels. Dimensions are limited to 16384 per
axis and 40 million pixels. Length/hash mismatches and invalid sources return 400;
immutable identity conflicts return 409. Storage failures return a safe 503.
Malformed JSON, duplicate JSON keys, non-finite numbers and invalid Unicode fail
validation without echoing input or internal errors.

Question/metadata/taxonomy/image IDs are nonempty canonical UUIDs. Atlas answer IDs
are preserved printable ASCII strings of up to 80 characters, not necessarily UUIDs.
Ownership is scoped by answer kind (`choices`, `items`, `pairs`, `options`): another
question cannot steal a kind/ID, including an existing unmanaged native answer ID.
The same text or ID string across different answer kinds is permitted. Valid IDs
contain ASCII characters 33 through 126; spaces and other whitespace are invalid.

Native question writes made through the catalog adapter reserve question/answer
ownership in the durable catalog database before calling potentially separate
legacy storage. If that native write fails ambiguously, reservations remain and
imports fail closed pending reconciliation. Check native persistence before
repairing such a reservation; do not blindly delete ownership records. Legacy
question IDs up to 64 characters remain supported in these ownership records.
Unenriched catalog questions are excluded from legacy corpus reprocessing so a
normal native batch insertion does not attempt to overwrite immutable Atlas data.

## Durability, conflicts, revisions and taxonomy

Tables `catalog_release`, `catalog_chunk`, `catalog_staged_question`, and
`catalog_staged_asset` retain exact staging bytes. Canonical `catalog_question`,
`catalog_asset`, `catalog_reference`, and `catalog_answer_owner` retain committed
source, PNG bytes, typed hierarchy and answer ownership. MySQL uses LONGTEXT/
LONGBLOB so default text/blob column limits cannot silently truncate chunks/media.
Answer IDs use a binary MySQL collation to preserve case-sensitive identity.

A changed manifest under one publication ID or changed chunk under one index
conflicts. Byte-identical items repeated in another chunk do not duplicate storage.
Finalize locks the release, rechecks all dependencies, compares existing canonical
and native content, and commits source/media/taxonomy/receipt together. Failure rolls
back all canonical inserts and leaves staging retryable. Concurrent finalize retries
return the same receipt. Retry a timed-out request with its original ID/bytes, or
query its receipt; never assume timeout means the transaction did not commit.

An existing canonical question ID with a different source snapshot is a conflict,
never a duplicate skip or overwrite. An unmanaged native question can be adopted
only when every authoritative field can be proved equal (for example a native
adapter retaining a complete Atlas source snapshot). Legacy flattened answers or
missing metadata cannot prove equality and therefore report a safe conflict for
reconciliation. Inventory never writes, enriches, or claims readiness from counts.

Question revisions use new question/answer IDs and may declare `replacesQuestionId`.
Data retains both immutable versions and their assets for historical lookup. Data
does not activate/retire gameplay eligibility; backend performs that swap.
Taxonomy parent/context/numeric identity cannot change under the same ID.
Descriptive unit/lesson titles and skill names can update the current projection
in the release transaction; the original taxonomy remains in every earlier exact
manifest as an audit/history snapshot. No deletion or garbage-collection operation
is provided for retained catalog records/assets.

## Native question reads and exact grading

When enabled, `Data_Service.repository` is a catalog adapter over the existing native
repository. Normal `get_question`, `list_questions`, `query`, `get_unit`, `get_lesson`,
and `get_skill` resolve committed Atlas identities after restart. Pending records
are excluded. Unrelated student/history operations still use the existing repository.
Legacy ingestion cannot overwrite a committed catalog question. There is no
per-question enrichment or corpus reprocessing during publication.

Normal question DTOs include `atlasDefinition` (all typed source fields/IDs), exact
`timerSeconds`, and `analyticsReady=false`. The native entity also retains
`atlas_source_json` with the exact original text and a Decimal `timer_seconds`.
Missing explanation and derived analytics are unknown (`None`), not fabricated
instructional text, zero difficulty, or invented probability values. Queries for
unknown derived fields do not match invented zeros. Analytics enrichment is a
separate future workflow; `ready` means catalog/reference and typed grading readiness.

`LearningAnalytics._calculate_error` uses exact Atlas grading for imported records:

| Atlas type | Correct response representation |
| --- | --- |
| `MCQ` | Correct `choiceId` string. |
| `TrueOrFalse` | Actual JSON boolean, including false. The string `"false"` and integer 0 do not match false. |
| `FillBlank` | One accepted string variant, trimmed and case-insensitive. Embedded commas remain part of the answer. |
| `Ordering` | Array of `itemId` strings in ascending `correctPosition`. |
| `MatchingPairs` | Object mapping each left `pairId` to its selected right `pairId`; the expected mapping is each pair ID to itself. Duplicate labels do not replace identity. |
| `DragAndDrop` | Array of selected `optionId` strings, one per zero-based blank. Each option instance can be used once; duplicate labels retain distinct IDs. |

This does not invent option IDs for booleans or fill answers, flatten structures to
commas, or change grading for legacy non-Atlas questions. A future completed-match
adapter should map matching events `{leftPairId,selectedRightPairId}` into the
canonical mapping before invoking this grading path. History ingestion itself is
outside this change.

## Verification and rollout

Run focused and repository tests with the existing project environment:

```powershell
python -m pytest tests/unit/test_catalog.py tests/api/test_catalog_routes.py -q
python -m pytest -q
```

The normal API test imports the shared six-type Arabic/false/decimal-timer/PNG
fixture through all real routes, proves incomplete data cannot become ready, then
restarts the service graph and reads the questions through `/questions/query`.
Unit coverage includes exact grading (duplicate labels and pair identities),
immutable conflicts, native adoption/conflict, media validation, schema/config/auth,
body/chunk bounds, read-only inventory, idempotent/concurrent retries, revision
history retention, taxonomy display updates and rollback of late conflicts.

For an owned disposable local MySQL only, create the dedicated database
`sprintlab_catalog_data_agent_test`, then set `CATALOG_TEST_DATABASE_URL` to its
SQLAlchemy URL and run the focused command. That opt-in fixture deliberately drops
only its catalog tables before each test. It refuses any host other than loopback
or any other database name. Do not point it at staging, production, or the separate
cross-service integration database. The default suite uses temporary SQLite files
and explicitly disables catalog configuration inherited from a developer shell.

Roll out with the flag disabled, provision/initialize the correct environment DB,
then configure Atlas's private target/key and enable Data. Preview existing IDs in
bounded inventory batches, resolve conflicts explicitly, then publish immutable
releases. Backend must verify each matching committed Data receipt before enabling
new gameplay. Its separate legacy-bank cutover flag still requires reviewed initial
reconciliation; this Data feature alone does not protect old unsynchronized game
banks. Back up canonical/staging/media data together. Do not delete history or
rewrite IDs to resolve discrepancies. Disabling publication is a reversible
operational stop; restoring a database requires backend receipt reconciliation
before affected new-game eligibility is enabled again.
