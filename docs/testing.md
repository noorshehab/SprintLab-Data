# Testing

336 tests across 30 files: 329 run everywhere, 7 need a disposable MySQL
server. Strict `xfail`s record known bugs and known engine gaps (see below
and docs/test_profiles.md). Run from the repo root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -q        # full suite, ~30s; MySQL tests skip
.\.venv\Scripts\python.exe -m pytest tests/ -q --ignore=tests/sim   # without the simulations, ~40s
```

> The `.venv` is Windows-layout (`Scripts/`, not `bin/`). From WSL always
> invoke it as `./.venv/Scripts/python.exe`; activating a Linux venv will not
> work. From PowerShell/CMD it behaves like a normal Windows venv.

## Real-MySQL tests (`tests/db`, marker `mysql`)

They run the deploy steps and the production repository against a real
MySQL. They **create and drop databases**, so they only run when you point
them at a throwaway server:

```powershell
$env:MYSQL_TEST_HOST='127.0.0.1'; $env:MYSQL_TEST_PORT='3306'
$env:MYSQL_TEST_USER='root'; $env:MYSQL_TEST_PASSWORD='...'
.\.venv\Scripts\python.exe -m pytest tests/db -q
```

Every test uses its own `sprintlab_test_<random>` database and drops only
that. The suite refuses to start if the host is the deploy `DB_HOST` or one
of the staging/production hosts. Never point it at the staging or testing
database.

In CI, `.github/workflows/tests.yml` runs the whole suite, these tests
included, against a `mysql:8.0` service container on every pull request.
`deploy_dev.yml` calls that workflow first, so a failing suite blocks the
staging deploy.

## Run-through against a live API (`scripts/runthrough.py`)

Not a pytest suite: a standard-library script that plays synthetic students
through real matches over HTTP.

- Profiles: `average`, `weak`, `stress`, `impulsive`, `attention`,
  `working_memory`.
- Each student creates matches, answers with profile-driven correctness,
  timing, stress triggers and option choice, and completes them until it has
  130 answers (`--answers`).
- It then checks that the profile's diagnosis appears, treatment rows exist,
  questions carry `preHintIds`, the right pre-hints are offered, and stress
  gets its post-feedback.
- Students are named `rt-<timestamp>-<profile>-<n>`. Nothing is deleted.
- It exits 1 if any check fails.

```powershell
# local, in-memory server
$env:STORAGE_MODE='memory'; .\.venv\Scripts\python.exe -m uvicorn server.main:app --port 8000
.\.venv\Scripts\python.exe scripts\runthrough.py --base-url http://localhost:8000 --seed-questions 40
```

`--seed-questions` inserts a synthetic question bank. Only use it on a fresh
local server: it adds questions to whatever database the server uses. After
each staging deploy, `deploy_dev.yml` runs the script against staging with 3
students.

## Suite map

| File | # | Guards |
|---|---|---|
| `tests/unit/test_bkt_logic.py` | 24 | **The learning math contract**: correct raises priors, wrong lowers them, correct ≥ wrong, monotonic in prior, degenerate inputs finite, engine clamps to [0.01, 0.99] under 200-right/400-wrong hammering, alternating answers track direction step by step. *Caught: the original update formula raised low priors on wrong answers.* |
| `tests/unit/test_kt_calibration.py` | 6 | `calibrate_priors`: ±10% per answer on the direct skill, clamping, first window only, similar skills move the same way. The xfail records that similar skills are scaled from the direct skill's prior, not their own. |
| `tests/unit/test_diagnosis_rules.py` | 23 | One test per behavioral diagnosis (all 9) with a small response frame that triggers it. Default thresholds are locked (7 CI rows, stress 2.0, impulsiveness 0.33). Also covers CI and threshold boundaries, NaN → no diagnosis, and DB thresholds overriding defaults. |
| `tests/unit/test_diagnosis_to_treatment.py` | 6 | Responses → real engine → Treatment_Service. Fading late in every match gets a stronger-than-mild attention treatment, working memory is diagnosed from stored cognitive load, and every banded diagnosis scores severity on its diagnosed side. *Caught: attention bands ran the wrong way, and working memory never fired.* |
| `tests/unit/test_diagnosis_gating.py` | 4 | First diagnosis at 100 responses, re-diagnosis only after 10 since the last diagnosis, forced runs bypass both gates. |
| `tests/unit/test_treatment_bands.py` | 18 | Severity-band resolver: CI cutoff, lower-is-worse direction for all four banded diagnoses, 1σ/2σ boundaries, missing thresholds, treatment values per band. |
| `tests/unit/test_treatment_service.py` | 20 | Treatment rows from diagnoses and gaps, severe default without history, banded working-memory load, time pressure, interleave and creep levels, recomputation in both directions, stale row removal, profile-wide plans. |
| `tests/unit/test_schema_contract.py` | 12 | Treatment attributes resolve against `question_schema` and exist on the entity. Every query treatment, including each banded level actually served, matches ≥1 question of a seeded corpus. *Caught: `lang_difficulty` / `max_cognitive_load` / `has_image` / `bloom_types` silently matching zero questions.* |
| `tests/unit/test_schema_alignment.py` | 3 | Entity tables **and column names** match the migration DDL; no play-hint table. |
| `tests/unit/test_migration_upgrades.py` | 2 | The upgrade that adds Mean/Std/SampleSize/TestType to an original-layout DiagnosticThresholds table; a current table needs nothing. |
| `tests/unit/test_match_ordering.py` | 23 | Serving order: flexibility blocks (skill cluster, lesson fallback, random pool, min 3), interleave levels 0-3, attention hardest-first with creep 0-3, combined block + creep, ordering-only treatments never reach the DB, never drops or duplicates. |
| `tests/unit/test_match_service.py` | 8 | `set_match` output and skill blocks, attention creep, grouped profile dispatch, reward from mastery before vs after a match. |
| `tests/unit/test_match_hints.py` | 9 | Per-question pre-hint placement (flexibility at a new block, language, working memory, impulsiveness), the static stress post-feedback, seed data, threshold-seed idempotency. |
| `tests/unit/test_match_players.py` | 6 | Grouping waiting players: dedupe, z-scored delta vectors, distance grouping, partial groups, profile aggregation, edge cases. |
| `tests/unit/test_question_selection.py` | 8 | Plan → conditions (ordering-only rows skipped), query passthrough, empty-candidate safety, profile priors/treatments, bandit ranking, reward absorption. |
| `tests/unit/test_learning_analytics.py` | 4 | Response pipeline: calibration at the window, priors history after calibration, treatment set vs update on (re)diagnosis. |
| `tests/unit/test_answer_tagging.py` | 8 | ATags from the chosen option, multi-tag responses, impulsiveness ratio over all tags. |
| `tests/unit/test_post_feedback.py` | 4 | LLM post-feedback request building and caching with a fake client. |
| `tests/unit/test_repository.py` | 10 | InMemoryRepository behavior and the swap test (any `DataRepository` slots under Data_Service); query-builder persistence of `Explanation` and `MisconceptionTag`. |
| `tests/unit/test_scibert_ner.py` | 15 | Science-entity layers with the model stubbed; never downloads a model. |
| `tests/unit/test_language_tools_ar.py` | 6 | Arabic curriculum vocabulary normalization and matching. |
| `tests/test_integration_pipeline.py` | 4 | Real services together: treatment + match for a student (questions served, working-memory cap and Gap_Absence bloom limit applied), bandit update, response loop, grouped profile match. |
| `tests/api/test_endpoints.py` | 8 | HTTP lifecycle: batch insert + reprocessing, mandatory explanation, misconception tags, ATags, diagnostics job, single and grouped matches, answers → complete. |
| `tests/api/test_routes.py` | 10 | Routes the lifecycle doesn't reach: student state, treatments GET/POST/PUT, pre/post hints, curriculum and skills, `/questions/query`, 404/400 paths, `preHintIds` + stress post-hint in match creation, grouped match completion. |
| `tests/db/test_mysql_pipeline.py` | 7 | Real MySQL: migration → indexes → procedures → both seeds on an empty database, idempotent re-run, upgrade of the original thresholds layout, SqlAlchemyRepository round trip (diagnosis runs, hint text), content gaps clearing and gap Topic per skill. One xfail (below). |
| `tests/sim/test_bandit_learning.py` | 7 | The selection bandit learns from every completed match (single and group, without diagnoses): reward = mastery change on the question's skills before vs after the match, missing skills left out, stats persisted, a bandit failure never fails the match. |
| `tests/unit/test_pipeline_wiring.py` | 5 | Hints loaded from a database keep their text; the pipeline's language tags (supplied tags win) and time pressure are stored; the MySQL query honours a gap's skill. |
| `tests/sim/test_simulated_profiles.py` | 63 | Every Treatments Layout profile (19) simulated 5 × 200 answers on the 27-question test set through the real services: true positives, true negatives, treatment bands, BKT tolerance. Known engine gaps are strict xfails with the reason. See docs/test_profiles.md. |
| `tests/sim/test_api_simulation.py` | 3 | The question set loads through the curriculum + batch routes; two profiles play real matches over the API (selection included) and get their diagnosis. |
| `tests/sim/test_system_findings.py` | 11 | What the simulations surfaced, now fixed: the `theoretical_time` insert crash, diagnoses replaced per run (history kept), no behavioral diagnosis before 100 answers (BKT every match), content gaps limited to their skill and never an empty match, the run-through base URL from CI. |

## Known bugs recorded as strict xfails

A strict xfail fails the suite as soon as the bug is fixed, so whoever fixes
it has to flip the test.

1. `test_kt_calibration.py::test_similar_skill_should_scale_its_own_prior`:
   calibration sets a similar skill to the direct skill's prior × 1.05/0.95,
   overwriting its own prior. Needs a decision on the intended rule.
2. `tests/db::test_priors_updates_in_the_same_second_keep_history` (MySQL
   only): mastery versions are keyed by a seconds-precision timestamp, so a
   second update within the same second overwrites the expired version and
   priors history loses it.
3. `tests/sim/test_simulated_profiles.py`: profile checks the engine cannot
   pass on this question set (overlapping derived features; BKT per-skill
   whipsaw). Strict
   when the calibration shows the check failing, non-strict when marginal.
   Details per profile in docs/test_profiles.md.

## conftest.py behaviors (apply to every test)

- **Singleton reset**: `SigletonMeta._instances` is cleared around each test,
  so `Data_Service` never leaks state. Because it is a singleton,
  `Data_Service(repository=...)` silently reuses an existing instance; clear
  the singleton before building a second one in the same test.
- **RNG seeding**: `random.seed(42)` and `np.random.seed(42)`.
- **Log cap**: service logs are forced to WARNING.
- **NER disabled**: `USE_SCIBERT_NER=0`.
- **No real LLM calls**: `POST_FEEDBACK_ENABLED=0` and an empty
  `OPENROUTER_API_KEY`, even if your shell or `.env` has a key.

## Testing philosophy that caught the real bugs

1. **Inject fakes through constructors**; don't patch methods on your own
   entities.
2. **Contract tests over integration luck**: run every treatment condition
   against a reference corpus, and compare schema columns, not just names.
3. **Drive the real engines and the real database at least once.** The
   in-memory store hides MySQL-only behavior; `tests/db` and the run-through
   exist because of that.

## Adding tests

- Unit tests go in `tests/unit/<area>.py`, HTTP tests in `tests/api/`, and
  anything that needs MySQL in `tests/db/` with `pytestmark = pytest.mark.mysql`.
- When you change a rule on purpose, change its test in the same commit.
- Keep the ordering, schema-contract and diagnosis-rule suites green: they
  guard the system's invariants.
