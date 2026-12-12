# Operations

## Environment variables

| Variable | Default | Effect |
|---|---|---|
| `SPRINTLAB_LOG_LEVEL` | `INFO` | Log level for the `sprintlab` hierarchy (DEBUG shows service and repository traffic) |
| `SPRINTLAB_LOG_CONSOLE` | unset | Set to `1` to mirror logs to stderr |
| `EMBEDDING_FALLBACK` | `1` | `0` forces the real Qwen embedding model; default uses deterministic hash embeddings |
| `EMBEDDING_MODEL` | `Qwen/Qwen3-Embedding-0.6B` | Embedding model id |
| `EMBEDDING_CACHE_PATH` | unset | Disk cache file for skill embeddings |
| `USE_SCIBERT_NER` | `1` | `0` = lexicon+unit-only science entity extraction (tests pin this) |
| `SCIBERT_MODEL` | `allenai/scibert_scivocab_uncased` | Base encoder for contextual matching |
| `SCIBERT_NER_MODEL` | unset | Fine-tuned token-classification checkpoint; authoritative when set |
| `SCIBERT_SIM_THRESHOLD` | `0.55` | Semantic-match cutoff for off-lexicon words |
| `DEMO_QUESTIONS_CSV` | the sprintlabfiles CSV | Question source for the demo |

Log output lives at `logs/sprintlab_log.txt` (rotating, 5 MB × 3 backups).

## Running

```bash
# tests
./.venv/Scripts/python.exe -m pytest tests/ -v
# API
./.venv/Scripts/python.exe -m uvicorn server.main:app --port 8000
# demo UI
./.venv/Scripts/python.exe -m uvicorn demo.app:app --port 8500
```

**Windows venv from WSL**: always `./.venv/Scripts/python.exe`; there is no
`bin/`. From Windows shells it's a normal venv.

## Deployment and promotion

Three long-lived branches, one environment each:

| Branch | Environment | Workflow | Container / port on the VM | Database |
|---|---|---|---|---|
| `development` | staging (`learning-intelligence-staging-api.noxed.tech`) | `deploy_dev.yml` | `sprintlab-api-dev`, 127.0.0.1:8000, `~/SprintLabData-dev` | `vars.DEV_DB_NAME` |
| `production` | production (`vars.PROD_DOMAIN`) | `deploy_prod.yml` | `sprintlab-api-prod`, 127.0.0.1:8001, `~/SprintLabData-prod` | `vars.PROD_DB_NAME` |

nginx on the VM routes each domain to its own port, so both run side by side.

**Promotion flow**

1. Feature branches merge into `development` by pull request. Each merge runs
   the test suite, deploys staging and plays the run-through
   (`scripts/runthrough.py`, students `rt-<timestamp>-…`) against it.
2. When staging is good, open a pull request **development → production**.
   Merge it (no squash, so production keeps development's history).
3. The push to `production` runs `deploy_prod.yml`: the same test suite
   (`tests.yml`), then the deploy job, which waits on the `production`
   environment's required reviewers, then builds the image, applies
   migrations (add-only), seeds thresholds and hints, starts the container
   and checks `/health` locally and over HTTPS.
4. Production gets a health check only. Never run the run-through or the
   `--seed-questions` / `--question-set` options against it: they add data.

`workflow_dispatch` re-runs a deploy by hand; the production deploy job only
runs when started from the `production` branch.

**Production settings (repo or `production` environment)**

| Name | Kind | Notes |
|---|---|---|
| `PROD_DEPLOY_ENABLED` | variable | Set to `true` once the rows below, DNS and the environment's reviewers are in place. Until then a push to `production` runs the tests and skips the deploy. |
| `PROD_DOMAIN` | variable | Required; the deploy fails fast if unset. DNS must point at the VM before the first deploy (certbot). |
| `PROD_DB_NAME` | variable | Required; refused if equal to `DEV_DB_NAME`. |
| `PROD_DB_PASSWORD` | secret | Optional; falls back to `DB_PASSWORD`. |
| `PROD_DB_HOST`, `PROD_DB_PORT`, `PROD_DB_USER` | variables | Optional; fall back to `DB_HOST`, `DB_PORT`, `DB_USER`. |
| `PROD_VM_HOST` | variable | Optional; SSH host, falls back to `DB_HOST` (same VM as staging). |
| `OPENROUTER_API_KEY`, `SSH_KEY_VM`, `LETSENCRYPT_EMAIL`, `VM_USER` | shared | Same as staging. |

Set required reviewers on the `production` environment (Settings →
Environments) so a merge cannot deploy without a person approving it.

**Image contents.** `.dockerignore` keeps the build context to `server/`,
`services/` (including `services/storage/scripts/`, which the deploy runs) and
`requirements/`; tests, docs, demo, notebooks, ML, experiments and the
top-level `scripts/` stay out of the image.

## Hard limits today

- **Single process.** Data_Service, MatchStore and JobStore are in-memory.
  Running more than one uvicorn worker forks divergent state. This is *the*
  blocker for production deployment.
- **No auth** on any route — do not expose publicly as-is.
- **GET /questions takes a JSON body** per the original API spec; unusual but
  intentional.

## Phase B: PostgreSQL (the seam is ready)

`SqlAlchemyRepository` already implements the MySQL schema. For a
PostgreSQL backend, implement `DataRepository` against
`services/storage/base.py`:

1. Rows ↔ entities convert **inside** the repository (entities stay the
   interface currency).
2. Nested student state → child tables or JSONB:
   responses, priors/deltas/diagnoses histories, treatment rows.
3. `query()` translates condition dicts into WHERE clauses;
   `services/question_schema.py::resolve_attribute` gives canonical column
   names (aliases keep old callers working).
4. `update_question_attributes(q_id, fields)` becomes a targeted UPDATE.
5. Alembic (already installed) for migrations; hand the repository to
   `Data_Service(repository=...)`.
6. Replace MatchStore/JobStore with DB-backed equivalents, then multi-worker
   uvicorn is safe.

The swap test (`test_repository.py`) is the acceptance gate: a repository that
passes it requires zero changes above the seam.

## Roadmap / known gaps

- **Vector DB for embeddings**: skill embeddings currently re-embed per batch
  (disk-cached). `embedding_service.get_cached/embed/save_cache` is exactly
  the seam a vector store replaces.
- **Unmapped diagnoses**: `reasoning`, `frustration`, `impulsive` have BD
  metrics but no entries in `initial_treatment_map` — students diagnosed only
  with those get empty plans (they still affect nothing downstream). Same
  pattern previously hit stress/flexibility/attention_span.
- **Relative quartiles**: language/reasoning levels shift meaning on every
  corpus insert; reprocessing handles it, but stored historical snapshots
  won't be comparable across large corpus changes.
- **Semantic NER is heuristic** without a fine-tuned checkpoint; fine-tune on
  labeled questions and point `SCIBERT_NER_MODEL` at it when label data exists.
- **BD small-sample behavior**: most behavioral metrics are NaN below ~dozens
  of responses; the API bypasses gates deliberately, so early `/complete`
  calls legitimately return few/zero diagnosed scores.
- `reprocessing.py` could move into `question_processing_service` as a method
  if the server-local placement bothers anyone (naming is historical).
