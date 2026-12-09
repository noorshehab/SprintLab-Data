# Architecture

## The shape of the system

`LearningAnalytics` (`services/LearningAnalytics.py`) is the application
service at the top of the domain layer. It owns the workflow and constructs
the collaborating components with explicit constructor injection:

```
                       ┌──────────────────────────────┐
  HTTP / background ──►│      LearningAnalytics       │
      jobs             │  ingestion, responses, KT,   │
                       │  diagnosis, treatment, match │
                       └───┬────────┬────────┬────────┘
                           │        │        │
             ┌─────────────▼──┐ ┌───▼────┐ ┌─▼──────────────┐
             │ knowledge_     │ │ behav. │ │ Treatment_     │
             │ tracing_engine │ │ diag.  │ │ Service        │
             └───────┬────────┘ │ engine │ └─┬──────────────┘
                     │          └────────┘   │ treatment rows
                     ▼                       ▼
               ┌─────────────────────────────────────┐
               │ Data_Service (facade, singleton)    │
               │  └─ repository: DataRepository ABC  │
               │      InMemoryRepository (tests/dev) │
               │      SqlAlchemyRepository (MySQL)   │
               └─────────────────────────────────────┘

      Match_Service ──► Question_Selection_Service ──► ContextualBandit
            │  ▲
            │  └── direct update('priors_updated', ...) from LearningAnalytics
            └──► MatchPlayersService (waiting players -> similarity groups)
```

There is **no mediator and no command bus**. Components call `Data_Service`
methods directly. `services/Interfaces.py` keeps the singleton metaclass and
the legacy `Publisher`/`Subscriber` ABCs, but `LearningAnalytics` calls
`Match_Service.update(...)` directly after a re-diagnosis.

### Wiring rules

- `LearningAnalytics.__init__` builds every component unless a test injects
  an alternative. Dependencies flow through constructors, never globals.
- Engines hold a `data_service` reference; they do not reach back into
  `LearningAnalytics`.
- `Match_Service` receives the same `Data_Service`, a
  `Question_Selection_Service`, and a `MatchPlayersService`. The selection
  service queries candidates through the data facade; the players service
  groups waiting students by behavioral deltas.
- Tests inject `Data_Service(repository=InMemoryRepository())` (or set
  `STORAGE_MODE=memory`) so no MySQL connection is opened.

### The full loop

1. **Answer arrives** → `LearningAnalytics.add_student_response(student_id,
   responses)`.
2. Responses are scored (error / A-Tag) and persisted. At exactly
   `calibration_window` responses the KT engine calibrates priors; after that
   every batch runs the BKT update plus similar-skill spill-over and content
   gaps.
3. Priors history is appended for post-calibration responses.
4. `behavioral_diagnosis_engine.diagnose_student()` applies the authoritative
   response-count gate:
   - first diagnosis requires **100 total responses**;
   - re-diagnosis requires **10 responses since the last stored diagnosis
     timestamp**;
   - `force=True` bypasses both gates.
5. When a diagnosis runs, Treatment_Service sets (first time) or updates
   (later) the flat treatment rows.
6. If the student already had diagnoses, `Match_Service.update(...)` absorbs
   bandit rewards from the last two priors-history windows.
7. `Match_Service.set_match(student_id)` queries candidates from the
   treatment rows, ranks them with the bandit, then applies ordering-only
   treatments: flexibility → skill blocks + interleaving; attention_span →
   hardest-first with creep.
8. For grouped matches, `MatchPlayersService` loads waiting players' latest
   deltas, z-scores them across the pool, greedily forms nearest groups of
   size `m`, and averages deltas/priors into an in-memory `MatchProfile`.
   `Match_Service.set_match_for_profile` applies that collective profile
   without writing synthetic student data.

### Forced diagnostics

The explicit API paths `/diagnostics/run` and `/matches/{id}/complete` call
`LearningAnalytics.run_diagnostics` / `complete_match`, which pass
`force=True` to the BD engine. They always attempt a diagnosis even when the
100/10 gates would otherwise skip it.

Behavioral metrics are sparse at low response counts, so a forced early pass
can legitimately produce few or no diagnoses and therefore an empty treatment
plan.

## Storage seam

`services/storage/base.py` defines `DataRepository`, the abstract surface for
students, questions, skills, student state, hints, query conditions and
diagnosis timestamps. `Data_Service` is a thin facade over an injected
repository.

- Default: `InMemoryRepository` (dict-backed; used by unit/API tests).
- MySQL: `SqlAlchemyRepository` with SQLAlchemy entity mappings in
  `services/Entities.py` and query builders in `services/storage/queries.py`.
  Select it with `STORAGE_MODE=mysql`.
- Schema/migration DDL lives in `services/storage/scripts/migration.py`.

Rules that keep the seam honest:

- All writes go through the repository — engines must not mutate loaded
  entities without persisting.
- Repositories deal in **entities**, not row dicts; conversion belongs inside
  each implementation.
- `query()` lives on the repository because SQL translation is
  implementation-specific; conditions validate against
  `services/question_schema.py` and raise on unknown attributes.
- `get_last_diagnosis_timestamp` and `count_responses_since` are part of the
  repository contract because the diagnosis gate must be consistent across
  storage backends.
- Global bandit upward statistics live in `BanditContextStats`
  (`ContextKey`, `Count`, `MeanReward`, `M2`). The bandit loads them at
  construction and `Question_Selection_Service.update` persists changed
  aggregates through `Data_Service.upsert_bandit_stats`.

## Singletons & process model

- `SigletonMeta` makes `Data_Service` a per-process singleton;
  `tests/conftest.py` clears `_instances` around every test and forces
  `STORAGE_MODE=memory`.
- The API and demo are therefore **single uvicorn worker** until MatchStore
  and JobStore are backed by durable storage. Multi-worker would fork
  divergent universes.
