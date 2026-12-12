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
- **Source tags the server does not store:** the doc's CLI, the `language_challenging` flag and the time allowed are kept under `sim_tags`.
- **Rebuilding the file:** `python -m scripts.simulate.build_question_set`.

**Repeats:** 27 questions cannot fill 100+ answers without repeats. Each match draws 10 different questions; across matches, questions come back (about 7 times each over 20 matches). The engine's metrics are error rates over responses, so repeats count once per answer, the same as for a real student.

## Profiles

- **Shape:** each profile follows the spec: `profile_id`, `archetype`, `description`, `latent_masteries` (all 22 clusters), `diagnoses` (type, severity, target, rule), `non_diagnosed_targets`, `behavioral_noise` (guess/slip) and `content_gaps`.
- **Extra blocks:** profiles also carry `effects`, the numeric rules below, and `expected`: which diagnoses must fire, what the engine also flags and why, the known gaps, and the calibration numbers.
- **Masteries:** sampled from per-cluster population mean/std. Weak is −2.0 std, average is the mean, excellent is +1.6 std.
  - A child cluster of a weak prerequisite (below 0.45) is capped at that parent + 0.08.
  - A mastery of 0.25 or less counts as knowledge absence.
- **Rebuilding:** `python -m scripts.simulate.build_profiles` (seeded).

| Profile | Archetype | Diagnoses | Doc targets | Error rate | Fires (8 runs) | Engine also flags | Known gap (xfail) |
|---|---|---|---|---|---|---|---|
| `base_weak` | No diagnosis - Weak | - | all clean | 0.52 | - | - | true_negatives |
| `base_average` | No diagnosis - Average | - | all clean | 0.33 | - | - | true_negatives |
| `base_excellent` | No diagnosis - Excellent | - | all clean | 0.11 | - | - | - |
| `single_language` | Language | language | −0.28 | 0.29 | language 0% | reasoning | true_positives |
| `single_working_memory` | Working Memory | working_memory | −0.32 | 0.35 | 75% | language, reasoning | - |
| `single_processing_speed` | Processing Speed | processing_speed | −0.24 | 0.29 | 0% | language, reasoning | true_positives |
| `single_flexibility` | Flexibility | flexibility | −0.15 | 0.40 | 100% | attention_span | - |
| `single_attention_span` | Attention | attention_span | 2.0 (lower is worse) | 0.39 | 88% | - | - |
| `single_impulsiveness` | Impulse | impulsiveness | 0.50 | 0.38 | 100% | attention_span, reasoning | - |
| `single_stress` | Stress | stress | 2.5 | 0.32 | 100% | frustration | - |
| `combo_a_wm_ps` | A: WM + Processing Speed | WM, PS | −0.32, −0.24 | 0.45 | WM 25%, PS 0% | attention_span, language, reasoning | true_positives |
| `combo_b_language_impulse` | B: Language + Impulse | language, impulsiveness | −0.28, 0.50 | 0.46 | impulse 100%, language 12% | attention_span, reasoning | true_positives |
| `combo_c_attention_stress` | C: Attention + Stress | attention_span, stress | 2.0, 2.5 | 0.60 | 100%, 100% | frustration | - |
| `combo_d_flexibility_stress` | D: Flexibility + Stress | flexibility, stress | −0.15, 2.5 | 0.57 | flex 100%, stress 38% | attention_span, frustration | true_positives |
| `combo_e_gap_concept_wm` | E: gap_concept + WM | working_memory | −0.32 | 0.43 | 75% | attention_span, language, reasoning | - |
| `combo_f_flexibility_impulse` | F: Flexibility + Impulse (habit after a switch) | flexibility, impulsiveness | −0.15, 0.50 | 0.69 | 100%, 100% | attention_span, frustration, reasoning | - |
| `eg_sci7_lang_impulse_01` | G7 profile 1 (≈ B) | language, impulsiveness | −0.28, 0.52 | 0.51 | impulse 100%, language 0% | attention_span, flexibility, reasoning | true_positives |
| `eg_sci7_flex_stress_prior_02` | G7 profile 2 (≈ D + prerequisite gap) | flexibility, stress | −0.16, 2.65 | 0.70 | flex 62%, stress 0% | attention_span, frustration, language | true_positives |
| `eg_sci7_wm_reasoning_03` | G7 profile 3 (≈ E + reasoning) | working_memory, reasoning | −0.33, −0.30 | 0.68 | 100%, 100% | attention_span, language | - |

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

**How the constants were tuned:** `python -m scripts.simulate.calibrate --seeds 8 --matches 20 --write scripts/simulate/calibration.json` runs every profile 8 times through the real services and records, per profile, how often each diagnosis fired and the mean metrics. The builder reads that file to fill `expected.engine_also_flags` and the weak-signal xfails.

## What the tests assert (`tests/sim/test_simulated_profiles.py`)

Each profile plays 20 matches (200 answers), 3 times with seeds 0-2, through `LearningAnalytics._complete_player`, the code behind `POST /matches/{id}/complete`. Selection is left out, so the diagnosis sees an unfiltered random mix. The assertions use the latest diagnosis run:

- **True positives:** every expected diagnosis fires in at least 2 of 3 runs.
- **True negatives:** every other engine diagnosis stays on the healthy side of its cutoff, averaged over the 3 runs. Diagnoses the profile lists in `engine_also_flags` are exempt, each with its reason.
- **Treatments:** each banded diagnosis gets the level of its severity band.
- **BKT tolerance:**
  - Asserted: the mean BKT prior is within **0.25** of the mean latent mastery for the three base profiles, and weak < average < excellent.
  - Strict xfail: per-skill mean absolute error ≤ **0.20** fails for the average student; see below.

`tests/sim/test_api_simulation.py` loads the question set through the API and plays two profiles through real matches, selection included.

## Where the docs and the engine don't line up

1. **Language: the engine reads a different feature.**
   - The doc's language deficit is on `language_challenging` stems.
   - The engine's language metric is the error gap between `language_level` quartiles Q1 and Q4, a text length/complexity score.
   - On this set the tagged stems fall in every quartile (EG7_Q15, Q17 and Q18 are Q1), so the engine's delta stays near 0. Language profiles are a known gap.
2. **Processing speed never fires, and points the other way.**
   - The engine only reads `time_pressure_flag`. No question sets it, and MySQL has no column for it, so the metric is NaN.
   - Even with a flag, it computes err(pressure) − err(no pressure) and flags values below −0.12. That flags fewer errors under time pressure, the opposite of the doc's slow student.
   - The treatment uses `time_pressure_index`.
3. **Attention: the doc's direction is not used.**
   - The doc gives ">= +3.40". The engine's attention_span is the mean run of questions between errors, so lower is worse; the profiles follow the engine.
   - Because it tracks overall accuracy, any profile whose penalties lift the error rate past roughly 37% also gets attention_span. A weak student with no behavioral deficit does too.
4. **The CI cutoff sits at the population mean.**
   - The standard error uses n ≈ 2,900, so the cutoff is the mean + 0.002. A student at the mean is flagged about half the time on every CI metric.
   - The doc's true-negative band (mean ± 0.5 std) is therefore half inside the flagged region. The profiles target the healthy side instead, but `base_average` still dips under on WM, language or reasoning in about a third of runs.
5. **Derived features overlap.**
   - `cognitive_load_index` (variables + Bloom), `reasoning_level` (steps + Bloom) and `language_level` (text length) all rank the same long, heavy questions highest.
   - The engine can't separate working memory, reasoning, language and concept gaps on this set; those collaterals are listed per profile.
   - A stress cascade is also exactly what the frustration metric measures.
6. **The doc's CLI is overwritten.** Reprocessing re-derives `cognitive_load_index` from variables_count and Bloom, so the tagged CLI is ignored; working memory is tested against the derived value.
7. **`p_t` is 0.017 instead of 0.15, and `p_s` is 0.01-0.10.** These are the derived BKT parameters. With a slip that small, one wrong answer nearly erases a mastered skill, and the percentage change is copied onto similar skills. Final priors sit near 0.01 or 0.99, so per-skill recovery fails; the mean still tracks.

## System behaviors pinned as strict xfails (`tests/sim/test_system_findings.py`)

- **Diagnoses only ever grow.** `add_diagnosis` appends (memory) or upserts (MySQL) and never removes a diagnosis the latest run no longer finds.
- **Diagnosis runs from the first match.** `POST /matches/{id}/complete` forces a diagnosis after every match, from the first 10 answers on. The spec diagnoses over 100+ questions.
  - Together with the previous point, one noisy early run keeps its treatment for good.
- **Content-gap treatments empty the match.** A content-gap row turns into an AND-ed condition restricted to its skill, so two gaps on different skills leave no candidate question at all.
  - Over the API, simulated students get empty or short matches this way, and some never reach 100 answers in 12 matches.
- **Fixed:** `attrs.theoretical_time`, which the API schema accepts, crashed batch inserts. The entity now takes it.

## Run-through against a server

```powershell
.\.venv\Scripts\python.exe scripts\runthrough.py --base-url http://localhost:8000 `
  --question-set tests\fixtures\questions\test_set.json --profiles tests\fixtures\profiles --matches 12
```

- `--question-set` adds questions, so use it only on a fresh local server.
- One run per profile is noisy. A stray diagnosis is a WARN, not a FAIL; the pytest suite checks true negatives over several runs.
- Missing expected diagnoses, known gaps aside, and fewer than 100 answers are FAILs.
