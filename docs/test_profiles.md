# Simulated test profiles

Three things line up here:

1. **The question set:** `tests/fixtures/questions/test_set.json`, 27 questions.
2. **The student profiles:** `tests/fixtures/profiles/*.json`, 19 profiles from the Treatments Layout spec.
3. **The simulated matches:** `scripts/simulate/`.

The suite `tests/sim/` runs every profile through the real engine. `scripts/runthrough.py --profiles tests/fixtures/profiles` plays the same profiles against a live API.

## Question set

| Source | Questions | Units | Notes |
|---|---|---|---|
| Tagged example questions (grade 9/10) | 7 (`EX_*`) | 5 IGCSE-style units | The stems were images. They are rewritten as text-only MCQs (`visual_dependency: false`), with every tag kept: Bloom, difficulty, CLI, variables, steps, time allowed and solving time, language flag, and per-option gap type, impulsive/reading-trap flags, misconception and prerequisite. |
| Egypt G7 Term 1 pack | 20 (`EG7_Q01`-`Q20`) | 3 units, 6 lessons, 8 skill clusters | Taken verbatim from `Egypt_Grade7_Science_Diagnostic_Profiles_20Q.docx`. The pack has no explanations, so I drafted short ones. It has no difficulty or variables_count either, so both are set equal to its CLI. |

- **Curriculum records:** 8 units, 14 lessons, 14 objectives and 22 skill clusters, loaded through the `/curriculum/*` routes. The 22 clusters include the 7 prerequisite clusters the tagged set refers to (for example `SKILL_AEROBIC_VS_ANAEROBIC_WORD_EQUATIONS`). They have no questions of their own; each is placed in its child's lesson.
- **Prerequisite links:** there is no prerequisite route. The links travel as `attrs.prerequisite_concept_ids` and `options[].prior_skill_reference`, and are listed under `prerequisites` in the file.
- **Language tags:** the doc's `language_challenging` / `language_challenge_type` are sent in `attrs` and stored as given; untagged questions get the pipeline's detection.
- **Source tags the server re-derives:** the doc's CLI is kept under `sim_tags` (the server recomputes `cognitive_load_index`).
- **Rebuilding the file:** `python -m scripts.simulate.build_question_set`.

**Repeats:** 27 questions cannot fill 100+ answers without repeats. Each match draws 10 different questions; across matches, questions come back (about 7 times each over 20 matches). The engine's metrics are error rates over responses, so repeats count once per answer, the same as for a real student.

## Profiles

- **Shape:** each profile follows the spec: `profile_id`, `archetype`, `description`, `latent_masteries` (all 22 clusters), `diagnoses` (type, severity, target, rule), `non_diagnosed_targets`, `behavioral_noise` (guess/slip) and `content_gaps`.
- **Extra blocks:** profiles also carry `effects`, the numeric rules below, and `expected`: which diagnoses must fire, what the engine also flags and why, the known gaps, and the calibration numbers.
- **Masteries:** sampled from per-cluster population mean/std. Weak is −2.0 std, average is the mean, excellent is +1.6 std.
  - A child cluster of a weak prerequisite (below 0.45) is capped at that parent + 0.08.
  - A mastery of 0.25 or less counts as knowledge absence.
- **Rebuilding:** `python -m scripts.simulate.build_profiles` (seeded).

Detection rates are from 16 calibration runs per profile (20 matches each) against the engine on feature/attention-bandit. "marginal" means the rate sits between 50% and 80%, so the check is a non-strict xfail that may pass at the test seeds.

| Profile | Archetype | Diagnoses | Doc targets | Error rate | Caught in | Engine also flags | Known gap (xfail) |
|---|---|---|---|---|---|---|---|
| `base_weak` | No diagnosis - Weak | - | all clean | 0.53 | - | - | true_negatives (marginal) |
| `base_average` | No diagnosis - Average | - | all clean | 0.33 | - | - | true_negatives (marginal) |
| `base_excellent` | No diagnosis - Excellent | - | all clean | 0.11 | - | - | true_negatives (marginal) |
| `single_language` | Language | language | −0.28 | 0.30 | 94% | PS, reasoning | - |
| `single_working_memory` | Working Memory | working_memory | −0.32 | 0.36 | 69% | flexibility, language, PS, reasoning | true_positives (marginal) |
| `single_processing_speed` | Processing Speed | processing_speed | −0.24 | 0.29 | 100% | reasoning | - |
| `single_flexibility` | Flexibility | flexibility | −0.15 | 0.40 | 94% | - | - |
| `single_attention_span` | Attention | attention_span | −1.0 (lower is worse) | 0.40 | 62% | flexibility | true_positives (marginal) |
| `single_impulsiveness` | Impulse | impulsiveness | 0.50 | 0.36 | 100% | attention, flexibility, language, PS, reasoning | - |
| `single_stress` | Stress | stress | 2.5 | 0.33 | 88% | attention, flexibility, frustration | - |
| `combo_a_wm_ps` | A: WM + Processing Speed | WM, PS | −0.32, −0.24 | 0.45 | PS 94%, WM 44% | language, reasoning | true_positives |
| `combo_b_language_impulse` | B: Language + Impulse | language, impulsiveness | −0.28, 0.50 | 0.45 | impulse 100%, language 88% | attention, PS, reasoning | - |
| `combo_c_attention_stress` | C: Attention + Stress | attention_span, stress | −1.0, 2.5 | 0.60 | attention 100%, stress 75% | flexibility, frustration | true_positives (marginal) |
| `combo_d_flexibility_stress` | D: Flexibility + Stress | flexibility, stress | −0.15, 2.5 | 0.57 | flexibility 81%, stress 56% | attention, frustration | true_positives (marginal) |
| `combo_e_gap_concept_wm` | E: gap_concept + WM | working_memory | −0.32 | 0.43 | 81% | language, PS, reasoning | - |
| `combo_f_flexibility_impulse` | F: Flexibility + Impulse (habit after a switch) | flexibility, impulsiveness | −0.15, 0.50 | 0.70 | flexibility 81%, impulse 100% | attention, frustration, language, PS, reasoning | - |
| `eg_sci7_lang_impulse_01` | G7 profile 1 (≈ B) | language, impulsiveness | −0.28, 0.52 | 0.51 | impulse 100%, language 94% | flexibility, PS, reasoning, WM | - |
| `eg_sci7_flex_stress_prior_02` | G7 profile 2 (≈ D + prerequisite gap) | flexibility, stress | −0.16, 2.65 | 0.71 | flexibility 62%, stress 12% | attention, frustration | true_positives |
| `eg_sci7_wm_reasoning_03` | G7 profile 3 (≈ E + reasoning) | working_memory, reasoning | −0.33, −0.30 | 0.68 | reasoning 100%, WM 100% | attention, language, PS | - |

**True-negative targets.** The DiagnosticThresholds means and stds were computed on the impaired population for each diagnosis (the students weakest in it), so the engine's cutoff legitimately sits at that population's mean. The profiles' `non_diagnosed_targets` are therefore genuinely healthy values, well clear of the impaired mean: language 0.0, working memory −0.05, processing speed 0.0, flexibility 0.0, attention span 4.0, reasoning −0.05, stress 1.0, impulsiveness 0.10. (Before, they were copied from the doc as the impaired mean ± 0.5 std, which put "healthy" students inside the impaired population.)
The G7 profiles keep their own masteries for the 8 G7 clusters. Their other clusters come from the average base.

## Effect rules (calibrated)

Every answer starts from the BKT emission for the student's latent mastery m of the question's skill: `P(correct) = m(1−s) + (1−m)g`.

- g and s come from the profile's `behavioral_noise`. Per difficulty step above 3, g shrinks 5% and s grows 10%.
- These difficulty effects are deliberately small: the engine's CI metrics are raw error differences, so a strong difficulty effect alone reads as language, reasoning and working-memory deficits.
- Penalties add error probability, stack when diagnoses overlap, and are clipped to [0.02, 0.97].

| Diagnosis | Rule (feature read) | Constant |
|---|---|---|
| language | extra error on `language_challenging` stems (doc tag) | +0.30 |
| working_memory | extra error by doc CLI: CLI 3, CLI ≥ 4 | +0.35, +0.50 |
| processing_speed | pace = logical steps ÷ solving time; past 0.09 steps/s, extra error × (pace − 0.08)/0.04, capped 1.5×; answers 1.4× slower | +0.40 |
| attention_span | error climbs linearly from question 1 to question 10 of the match | +0.45 at the end |
| flexibility | first question after a unit switch, or a lesson switch within a unit | +0.25, +0.10 |
| impulsiveness | on questions with an impulsive distractor, rushes and picks it, in 0.4× the time | p = 0.30 |
| combo F habit | rushes only right after a switch | p = 0.75 |
| stress | after a wrong answer: drop 0.50; each further error fades it by 0.10; a correct answer resets it | 0.50 / 0.10 |
| reasoning (G7-3) | extra error on Bloom ≥ Apply | +0.30 |
| gap_concept | extra error above Bloom Remember on the profile's gap clusters | +0.25 |

- **Wrong-option choice when not rushing:** misconception distractors weigh 1.6, impulsive distractors 0.35, others 1. This keeps a non-impulsive student's impulsive-error rate near 0.1, well under the 0.33 threshold.
- **`stressTrigger`:** sent as 1 on the question right after a wrong answer in the same match (a lost streak). The engine's stress ratio then measures the doc's post-error collapse.

**How the constants were tuned:** `python -m scripts.simulate.calibrate --seeds 16 --matches 20 --write scripts/simulate/calibration.json` runs every profile 16 times through the real services and records, per profile, how often each diagnosis fired and the mean metrics. The builder reads that file to fill `expected.engine_also_flags` (non-expected diagnoses that fire in 20%+ of runs) and the xfails: strict below 50% (a known gap), non-strict between 50% and 80% (marginal).

## What the tests assert (`tests/sim/test_simulated_profiles.py`)

Each profile plays 20 matches (200 answers), 5 times with seeds 0-4, through `LearningAnalytics._complete_player`, the code behind `POST /matches/{id}/complete`. Selection is left out, so the diagnosis sees an unfiltered random mix. The behavioral diagnosis runs from the 10th match on (100 answers), then every match; the assertions use the latest run:

- **True positives:** every expected diagnosis fires in at least 3 of 5 runs.
- **True negatives:** no other diagnosis fires in 3 or more of the 5 runs. Diagnoses the profile lists in `engine_also_flags` are exempt, each with its reason.
- **Treatments:** each banded diagnosis gets the level of its severity band.
- **BKT tolerance:**
  - Asserted: the mean BKT prior is within **0.25** of the mean latent mastery for the three base profiles, and weak < average < excellent.
  - Strict xfail: per-skill mean absolute error ≤ **0.20** fails for the average student; see below.

`tests/sim/test_api_simulation.py` loads the question set through the API and plays two profiles through real matches, selection included.

## Fixed on feature/engine-fixes

1. **Language** reads the question's `language_challenging` tag, not text length.
   - What existed: `services/question_processing/language_tools.language_challenge_flag` detects negation, exception, uncommon vocabulary, indirect phrasing and grammatical complexity. `Data_Service.add_question` already ran it and stored `language_challenging` / `language_challenge_type` (supplied tags win).
   - What was not connected: the diagnosis used `language_level` (a text length/complexity quartile); `get_atts()` never passed the tag to it; the API schema dropped supplied tags; and corpus reprocessing overwrote `language_challenge_type` with the detected one.
   - Now: delta = error on plain questions − error on challenging ones (lower is worse, same thresholds).
2. **Processing speed** reads `time_pressure_index` (logical steps per second of solving time, 1-5), which the pipeline already computed and stored for every question.
   - delta = error on low-pressure questions − error on the top pressure quartile; more errors under pressure is worse. `time_pressure_flag` is no longer read.
3. **Diagnosis cadence.** BKT updates after every match; the behavioral diagnosis waits for 100 answers, then follows the re-diagnosis gate (every 10 new answers). `POST /diagnostics/run` (admin) still forces one.
4. **Diagnoses are replaced, not accumulated.** Each run replaces the current set (memory: `Student.set_diagnoses`; MySQL: all current `StudentDiagnostics` rows expire, then the run's diagnoses are written). Every run, including one that finds nothing, is kept in the new `StudentDiagnosisRuns` table with the engine-named deltas, so the treatment bands get the latest delta. Treatments rebuild from the current set.
5. **Content gaps** limit only their own skill's questions; other skills stay available, and if the constraints match nothing they are relaxed, so a match is never empty. The MySQL query builder now honours a condition's skill Topic (it was ignored), and MySQL content gaps that left the set are cleared.
6. **Hints from MySQL.** Rows loaded by SQLAlchemy skipped `__init__`, so `get_text()` failed and `GET /hints/pre` returned 500 on staging.

7. **Attention measures fading within each match.** It used to be the mean run of questions between errors over the student's whole history, i.e. answers ÷ (errors + 1): accuracy, not fading, so every weak student was flagged. Now, per match, it is how far into the match the student gets before their error rate within that match starts rising for good (the answers before the final unbroken run of errors), minus how far a student with the same accuracy and no fading would get by chance; averaged over matches, lower is worse. New thresholds from the same script and training data (lowest quartile): mean −0.3651, std 0.2688, n 2891.
8. **The selection bandit learns from every completed match.** Reward per question = change in mastery on its skills from before the match to after it (skills without a value on both sides are left out). It used to run only on the add-responses path, once a student had diagnoses, and compared two stale history snapshots.

## Where the docs and the engine still don't line up

1. **Derived features overlap.** `cognitive_load_index` (variables + Bloom), `reasoning_level` (steps + Bloom), the language-challenging questions and the high-pressure questions all include the long, heavy, high-Bloom items, so working memory, reasoning, language, processing speed and concept gaps show up as each other's collateral on this 27-question set. A stress cascade is also exactly what the frustration metric measures.
2. **The doc's CLI is overwritten.** Reprocessing re-derives `cognitive_load_index` from variables_count and Bloom, so the tagged CLI is ignored.
3. **`p_t` is 0.017 instead of 0.15, and `p_s` is 0.01-0.10.** With a slip that small, one wrong answer nearly erases a mastered skill, and the change is copied onto similar skills. Per-skill BKT recovery fails; the mean still tracks.
4. **MySQL priors history** loses a version when a skill is updated twice in the same second (`StudentMasteryLevels` is keyed by a seconds-precision timestamp). Fixing it means widening that key column to DATETIME(6), which is a column change rather than an add-only migration, so it is still a strict xfail.
## Run-through against a server

```powershell
.\.venv\Scripts\python.exe scripts\runthrough.py --base-url http://localhost:8000 `
  --question-set tests\fixtures\questions\test_set.json --profiles tests\fixtures\profiles --matches 12
```

- `--question-set` adds questions, so use it only on a fresh local server.
- One run per profile is noisy. A stray diagnosis is a WARN, not a FAIL; the pytest suite checks true negatives over several runs.
- A missed expected diagnosis is a WARN too, with its calibration rate: one run on a live server (selection, treatments, a shared bandit) misses one now and then. Errors, failed pre-hint lookups and fewer than 100 answers are FAILs.
