# Component Reference

## Entities (`services/Entities.py`)

- **`student`** — id, priors `{skill: float}`, responses list of
  `(match_id, date, q_id, response, error, timeout, response_time,
  stress_triggers, hints_used, atags)` tuples, diagnoses, deltas
  history / diagnoses history (`{timestamp: ...}`), priors history,
  flat treatment rows `[{diagnosis_id, question_attribute,
  query_operator, value}]`, content gaps.
- **`question`** — ~50 fields; the serving-relevant ones are `skill_ids`,
  `difficulty_level`, `bloom_taxonomy_level`, `language_level`,
  `reasoning_level`, `cognitive_load(_index)`, `time_pressure_index`,
  `logical_steps`, `theoretical_time`, `time_pressure_flag`,
  `visual_dependency`, `multi_concept_flag`, `p_t/p_s/p_g`. `get_atts()`
  returns a dict used by the BD feature frame.
- Canonical attribute names live in `services/question_schema.py`
  (aliases like `lang_difficulty` → `language_level`,
  `has_image` → `visual_dependency` resolve automatically in queries;
  truly unknown names raise).

## Knowledge tracing

**`BKT.update_prior(prior, guess, slip, improvement, response)`** — standard
Bayesian BKT: learning transition `P* = P + P_T(1−P)`, then Bayes' rule on
the response. Guaranteed invariants (contract-tested):
correct raises the prior, wrong lowers it, `P(L|correct) ≥ P(L|wrong)`,
result strictly inside (0, 1). The engine clamps stored values to
**[0.01, 0.99]**.

> History note: the original implementation contradicted its own docstring
> and could *raise* priors on wrong answers (0.05 → 0.949). The contract
> tests in `tests/unit/test_bkt_logic.py` caught it; don't regress.

**`knowledge_tracing_engine`** — `calibrate_priors` (multiplier heuristic over
the first N responses), `update_student_priors` (BKT per skill + proportional
spill-over to similar skills via the skills map), `update_content_gaps`
(error-tag voting for weak skills), `predict_response`.

## Behavioral diagnosis

**Trigger:** first profile at 100 responses, re-profile every 10 after that.
The API's `/complete` and diagnostics pipelines bypass these gates on purpose.

Each metric computes a delta from the per-response feature frame, then tests
against pretrained population parameters — most via a one-sided 75% CI test
(`delta < mean + z·σ/√n`), ratios via plain thresholds:

| Metric | Delta | Diagnose when |
|---|---|---|
| language | error(Q1 language) − error(Q4) | below population CI |
| reasoning | error(Q1 reasoning) − error(Q4) | below CI |
| flexibility | stay-error − switch-error across units | below CI |
| attention_span | per match: answers before the final unbroken run of errors (where the in-match error rate starts rising for good) minus the span chance predicts at the student's accuracy, averaged over matches (lower = worse, 0 = no fading) | below CI |
| working_memory | regular − high-load (>Q75 cognitive_load) error | below CI |
| frustration | ±3-window error drop around isolated mistakes | below CI |
| processing_speed | error(time pressure) − error(no pressure) | below CI |
| stress | error-with-triggers ÷ error-without | ratio > 2.0 |
| impulsivity | `Distractor_Impulsive`-tagged errors ÷ all errors | rate > 0.33 |

Output: diagnosis list + all deltas, appended to the student's history.
Requires `stress_triggers` on answers for stress. ATags are derived from the
selected MCQ option's pre-written diagnostics and stored in
`ResponseAnswerTag`; non-MCQ and untagged answers stay untagged.

## Treatment plans (`Treatment_service.py`)

Treatment levels come from the latest diagnosis delta and the population
`DiagnosticThresholds` (`mean`, `std`, `sample_size`). The diagnostic cutoff
is the 75% CI bound; severity `z = (delta - cutoff) / std` in the
direction that is worse for that diagnosis (lower is worse for all four banded diagnoses, attention_span included). Bands are mild `< 1σ`,
moderate `1–2σ`, severe `≥ 2σ`. When there is no history, the severe band is
used.

| Diagnosis | Severe | Moderate | Mild |
|---|---|---|---|
| working_memory | `cognitive_load <= 2` | `<= 3` | `<= 4` |
| processing_speed | `time_pressure_index <= 2` | `<= 3` | `<= 4` |
| flexibility | `interleave == 0` | `== 2` | `== 3` |
| attention_span | `interleave_difficult == 0` | `== 2` | `== 3` |
| Gap_Absence | `bloom_taxonomy_level ∈ [Remember, Understand]` | same | same |
| Gap_Concept | `visual_dependency == True` (currently commented out) | same | same |
| language | `language_level == 'Q1'` (currently commented out) | same | same |

`flexibility` and `attention_span` are stored as treatment rows so the API
can see them, but `Question_Selection_Service` never turns them into
database query conditions - they are applied to the already-selected match by
`Match_Service`.

Both `set_treatment_plan` and `update_treatment_plan` rebuild the full plan
from diagnoses and bands, so levels move in both directions. Content-gap
constraints scale by per-skill prior improvement. Processing-speed treatment
uses the normalized `time_pressure_index` (steps/second), not raw seconds or
step counts.

Unmapped diagnoses (`reasoning`, `frustration`, `impulsive`) produce no
constraints today — known roadmap item.

## Multi-player matchmaking (`MatchPlayersService.py`)

`MatchPlayersService.match_players(player_ids, group_size)` loads each waiting
player's latest diagnosis deltas, current diagnoses, BKT priors and content
gaps through `Data_Service`. It builds a vector from the canonical delta keys,
z-scores each dimension across the waiting pool, and computes a pairwise
Euclidean distance matrix.

Groups are formed greedily: the most-central unmatched player seeds a group,
then its nearest unmatched neighbors join until the group reaches
`group_size`; repeat until no players remain (a final partial group is
allowed). Each group becomes an in-memory `MatchProfile`: union of diagnoses,
mean deltas, mean priors, and merged content gaps. `Match_Service` turns that
profile into treatment rows with `Treatment_Service.build_plan_for_profile`
and serves it through `Question_Selection_Service.get_optimal_set_for_profile`
without writing synthetic student state.

## Serving chain

1. `Question_Selection_Service.get_candidate_questions` unwraps the plan into
   condition dicts `{'Topic', 'Attribute', 'Operator', 'Threshold'}`
   (general entries keep Topic `'general'`; specific entries carry the skill
   cluster).
2. `Data_service.query()` ANDs them (topic = skill-cluster filter;
   operators `== != > >= < <= in`; aliases resolve; unknown attributes raise).
3. `ContextualBandit.select` scores `(1 − mean(priors_on_skills)) × difficulty
   × p_g`, samples with a confidence bonus over observed rewards, returns top-N
   (10). `update()` absorbs observed rewards per context bucket; the global
   count/mean/M2 statistics are persisted in `BanditContextStats` and reloaded
   into the bandit when the selection service is constructed.
   Rewards come from every completed match (`POST /matches/{id}/complete`,
   each player of a group): per question, the change in mastery on its skills
   from before the match to after it, with the pre-match mastery as context
   (`Match_Service.reward_match`). Skills without a value on both sides are
   left out, so a new student's first match gives no reward.
4. `Match_Service.set_match` applies ordering-only treatments, one helper
   per diagnosis: flexibility builds same-skill blocks (min 3, lesson
   fallback, random pool below 3) and interleaves them at levels 0-3;
   attention_span then orders each block hardest-first and lets the N
   hardest questions creep N positions toward the end *inside each block*
   (levels 0-3), preserving block sequence. Applied in that sequence when
   combined; stress no longer affects order.

## Question processing (`services/question_processing/`)

Pipeline: raw metadata frame → `derive_features` → `compute_probs` → merged
frame → entities (via ingestion or `server/reprocessing.py` write-back).

Derived fields:

| Field | How |
|---|---|
| vocabulary_richness | type–token ratio, EN/Arabic tokenizers |
| language_challenge | negation/exception/hedge word lists plus curriculum vocabulary (English `curriculum_vocab.py`, Arabic `curriculum_vocab_ar.py`) |
| curriculum_vocab_score | density-weighted curriculum-term match; Arabic terms are normalized (tashkeel stripped, أ/إ/آ→ا, ة→ه, ى→ي, leading ال removed) before matching on both sides |
| variables_count / logical_steps | DB-backed question diagnostics |
| theoretical_time | explicit value if supplied and > 0, else 30s + 15s × logical_steps |
| time_pressure_index | logical_steps / theoretical_time, min-max to 1–5 int |
| question_length / sentences / clauses | word/punctuation counts from question text |
| cognitive_load_index | z(variables_count) + Bloom ordinal, min-max to 1–5 int |
| language_level / reasoning_level | composite z-scores quartiled Q1–Q4 (**relative** to corpus — recomputed on every batch insert) |
| p_s / p_g / p_t | collective z-score over question_length, variables_count, vocabulary_richness and logical_steps; p_s = scaled×0.1, p_g = inverted×0.3, p_t fixed 0.017 |

### SciBERT science-entity NER (`scibert_ner.py`)

Layers: (1) fine-tuned checkpoint via `SCIBERT_NER_MODEL` if set; (2)
unit-anchored quantities (`velocity 6 km/s`; unit family names the concept —
`300 m` is distance) plus a ~25-concept lexicon (physics/chem/bio surface
forms); (3) SciBERT contextual embeddings matching off-lexicon words to
concept prototypes. Falls back layer-by-layer; never blocks ingestion.
Tests run with `USE_SCIBERT_NER=0`.

## Logging (`log_setup.py`)

`sprintlab` logger hierarchy → `logs/sprintlab_log.txt`
(RotatingFileHandler 5 MB × 3). Format:
`timestamp | LEVEL | service | message`. Construction, service calls, bandit runs, prior updates and treatment writes
are all instrumented. WARNING lines ("query matched nothing", "no candidate
questions") historically surfaced real contract bugs — take them seriously.
