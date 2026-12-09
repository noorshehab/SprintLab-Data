# Testing

179 tests across 19 files. Run from repo root:

```bash
./.venv/Scripts/python.exe -m pytest tests/ -v          # full suite (~35s)
```

> The `.venv` is Windows-layout (`Scripts/`, not `bin/`). From WSL always
> invoke it as `./.venv/Scripts/python.exe`; activating a Linux venv will not
> work. From PowerShell/CMD it behaves like a normal Windows venv.

## Suite map

| File | # | Guards |
|---|---|---|
| `tests/unit/test_bkt_logic.py` | 24 | **The learning math contract**: correct raises priors, wrong lowers them, correct ≥ wrong, monotonic in prior, degenerate inputs finite, engine clamps to [0.01, 0.99] under 200-right/400-wrong hammering, alternating answers track direction step-by-step. *Caught: the original update formula raised low priors on wrong answers and lowered high ones.* |
| `tests/unit/test_schema_contract.py` | 8 | Treatment-plan attributes resolve against `question_schema` and exist on the entity; every non-ordering treatment condition matches ≥1 question of a seeded corpus; ordering-only treatments (interleave, interleave_difficult) are checked separately and skip the corpus. *Caught: `lang_difficulty` / `max_cognitive_load` / `has_image` / `bloom_types` matching zero questions silently.* |
| `tests/unit/test_scibert_ner.py` | 15 | Science-entity layers: lexicon, unit-family anchoring, semantic mapping + threshold, fine-tuned pipeline path & its failure fallback, feature-derivation integration (source column wins, explicit theoretical time preserved, time-pressure index derived). Real model never downloaded in CI. |
| `tests/unit/test_language_tools_ar.py` | 6 | Arabic curriculum vocabulary: tashkeel/alef/ta-marbuta/alef-maqsura normalization, leading-ال stripping, article/diacritic-insensitive term matching, Arabic/English taxonomy isolation, normalized token-boundary negation flagging. |
| `tests/test_integration_pipeline.py` | 4 | Full graph with real services: per-profile treatment+match (S101–S104), direct bandit-update delivery, response loop through calibration/priors history, grouped collective-profile match. History injected via the entity API, not method mocks. |
| `tests/api/test_endpoints.py` | 7 | HTTP lifecycle: batch insert + corpus reprocessing assertions (`language_level` quartiles present), mandatory explanation rejection, option misconception-tag roundtrip, questions query, diagnostics job to completion, single and grouped match creation, match → answers → complete result shapes. *Caught: get_question scalar-vs-list contract, atags/atag column mismatch.* |
| `tests/unit/test_match_ordering.py` | 23 | Diagnosis-driven serving order: flexibility block formation (skill cluster, lesson fallback, random pool, min 3), interleave levels 0-3, attention_span hard-first with creep levels 0-3, blocks stay contiguous + creep applied inside each block when combined, ordering-only treatments never reach the DB, stress no longer reorders, never drops/duplicates. |
| `tests/unit/test_treatment_bands.py` | 18 | Severity-band resolver: CI cutoff, low-is-worse vs high-is-worse direction, 1σ/2σ boundaries, missing-threshold handling, severe/moderate/mild treatment values. |
| `tests/unit/test_treatment_service.py` | 20 | Flat-row construction (diagnoses→rows, gaps), severe default without history, banded WM load / time-pressure / interleave / creep levels, bidirectional recomputation, stale processing-speed row removal, unchanged gap behavior, profile-wide plan construction. |
| `tests/unit/test_diagnosis_gating.py` | 4 | First diagnosis at 100 responses, re-diagnosis only after 10 since the last diagnosis timestamp, and forced passes bypassing both gates. |
| `tests/unit/test_learning_analytics.py` | 4 | Response pipeline orchestration: calibration at the window, post-calibration priors/history writes, treatment set-vs-update, forced diagnostics. |
| `tests/unit/test_match_players.py` | 6 | Waiting-player loading/dedupe, z-scored delta vectors, pairwise distance grouping, partial groups, diagnosis/prior aggregation, missing/zero-variance edge cases. |
| `tests/unit/test_match_service.py` | 7 | Set_match output shape & skill-cluster blocks, attention-span creep, grouped profile dispatch, direct Data_Service calls, reward computation from priors windows. |
| `tests/unit/test_schema_alignment.py` | 2 | SQLAlchemy entity tables match migration DDL, including diagnostics/mastery table names and no play-hint DDL. |
| `tests/unit/test_question_selection.py` | 8 | Plan→conditions unwrapping (ordering-only rows skipped), query passthrough, empty-candidate safety, profile priors/treatments, bandit ranking direction, reward absorption. |
| `tests/unit/test_repository.py` | 9 | InMemoryRepository CRUD/query behavior + **swap test** proving any `DataRepository` implementation slots under Data_Service; query-builder persistence checks for `Explanation` and `MisconceptionTag`. |
| `tests/test_cicd.py` | 1 | Placeholder smoke test. |

## conftest.py behaviors (apply to every test)

- **Singleton reset** — `SigletonMeta._instances` cleared around each test so
  `Data_Service` never leaks state between tests.
- **RNG seeding** — `random.seed(42)`, `np.random.seed(42)` for deterministic
  bandit sampling.
- **Log cap** — service logs forced to WARNING during tests.
- **NER disabled** — `USE_SCIBERT_NER=0` so no model download ever happens;
  NER-specific tests stub embeddings or re-enable explicitly.

## Testing philosophy that caught the real bugs

1. **Inject fakes through constructors**, don't patch methods on your own
   entities — mocking `student.get_deltas()` hid a notify-payload contract bug
   for weeks; seeding real history via `add_diagnosis_record` exposed it.
2. **Contract tests over integration luck**: the schema-contract suite runs
   every treatment condition against a reference corpus, so "attribute renamed
   but consumers not updated" fails loudly instead of serving zero questions.
3. **Drive the real engines at least once** — the API lifecycle test was the
   first thing to execute actual BKT/BD code paths, surfacing three latent
   bugs immediately.

## Adding tests

Put unit tests in `tests/unit/<area>.py`, HTTP tests in `tests/api/`. Use the
fixtures (`data_service`, `repo`, `client`) as templates. Anything touching
serving must keep the ordering and schema-contract suites green — they are the
system's invariant guards.
