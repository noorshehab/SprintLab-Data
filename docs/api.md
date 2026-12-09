# HTTP API (`server/`)

FastAPI app: `server/main.py`. Run single-worker (in-memory state):

```bash
./.venv/Scripts/python.exe -m uvicorn server.main:app --port 8000
```

Lifespan wires the full graph: `Data_Service` → `LearningAnalytics`
(which constructs the KT/BD engines, Treatment_Service,
Question_Selection_Service and Match_Service); MatchStore and JobStore.
Services receive their dependencies directly; there is no mediator.

## Endpoints

| Route | Body | Returns | Internals |
|---|---|---|---|
| `POST /diagnostics/run` | `{studentId, Answers:[{questionId, response, responseTimeSeconds, stressTrigger?, answerTag?}]}` | **202** `{jobId, status:"processing"}` | Background task calls `LearningAnalytics.run_diagnostics`: absorbs answers, runs KT calibrate+update and content gaps, then forces BD diagnosis and sets/updates treatment rows. Explicitly bypasses the 100/10 gates |
| `GET /diagnostics/{jobId}` | — | `{status: processing\|completed\|failed, result: {priorsWritten, treatmentPlanWritten}}` | JobStore lookup; 404 for unknown ids |
| `POST /matches` | `{studentId}` or `{playerIds:[...], groupSize:m}` | **201** single `{matchId, questions, pre_hints, post_hints}` or grouped `{groups:[{matchId, playerIds, questions, pre_hints, post_hints}]}` (see "Match hints" below) | Single path calls `Match_Service.set_match`; grouped path calls `MatchPlayersService`, builds collective profiles, then `Match_Service.set_match_for_profile` |
| `POST /matches/{id}/answers` | `{studentId?, questionId, response, responseTimeSeconds, stressTrigger?, answerTag?}` | 200 `{accepted:true}` | Appends to the stored match; `studentId` attributes grouped answers; 404 unknown match |
| `POST /matches/{id}/complete` | — | 200 `{deltaMastery, updatedPriors, behavioralScores, updatedTreatmentPlan}` | Progress tracking: feeds accumulated answers through KT update + content gaps + forced BD + treatment update. See below |
| `GET /questions` | JSON body `{allQs:"True"\|"False", ids:[...]}` | 200 `{Questions:[...]}` | Whitelisted DTOs; 400 when neither filter given |
| `POST /questions/batch` | `{Questions:[{q_id, question_text, explanation, question_type?, skill_cluster_id, options:[{option_id, content, is_correct?, misconception_tag?}], attrs?}]}` | **201** `{NumInserted}` | Inserts (duplicates skipped), then **reprocesses the corpus** and rebuilds skills. `q_id`, `question_text`, `explanation`, `skill_cluster_id` and every `option_id` are required; `misconception_tag` is optional/nullable; option IDs must be unique across the batch |
| `POST /students` / `GET /students/{id}` | `{studentId}` / — | created / profile+priors+treatments | Thin Data_Service calls |
| `GET /students/{id}/treatments` | — | `{treatments:[{diagnosisId, questionAttribute, queryOperator, value}]}` | Flat treatment rows from `Data_Service.get_treatments` |
| `POST /students/{id}/treatments` | `{diagnosisId, questionAttribute, queryOperator, value}` | `{treatments:[...]}` | Inserts one treatment row and returns the updated list |
| `PUT /students/{id}/treatments` | `{treatments:[{diagnosisId, questionAttribute, queryOperator, value}]}` | `{treatments:[...]}` | Replaces all treatment rows for the student |
| `GET /health` | — | `{status, runtimeReady}` | |

## `/complete` result shapes

- `deltaMastery`: `{skill_cluster_id: new_prior − old_prior}`
- `updatedPriors`: `{skill_cluster_id: prior}`
- `behavioralScores`: one entry per BD metric —
  `{metric, value (null when NaN), diagnosed}`; metric→diagnosis-key mapping
  lives in `services/LearningAnalytics.py::_DIAG_KEYS`
- `updatedTreatmentPlan`: constraint list
  `[{Topic, Attribute, Operator, Threshold}]` from
  `Question_Selection_Service._unwrap_treatments`

## Match hints

`POST /matches` returns hints in three places:

- `pre_hints`: every pre-hint for the student's (or group profile's)
  diagnoses, as `{hintId, hintText, diagnosis, hint_type}`. This list is
  kept so older clients still work.
- `questions[i].preHintIds`: the `hintId`s from `pre_hints` to show right
  before question `i`. Empty when nothing applies. The rules are:
  - `flexibility`: the first question of each new block once the previous
    block ends. Blocks only exist when a flexibility treatment row is
    active.
  - `language`: questions with `language_challenging` set.
  - `working_memory`: questions with `cognitive_load >= 3`.
  - `impulsiveness`: questions with at least one `distractor_impulsive`
    option.
- `post_hints`: feedback items to show after an answer.
  - LLM items (`pipelineType` of `gap_prior`, `misconception`, `language_*`
    or `working_memory`) are present only when `OPENROUTER_API_KEY` is set
    and post-feedback is enabled.
  - Static items are always present when their diagnosis applies. Today
    there is one: for `stress`, `{hintId:"post_stress",
    pipelineType:"post_stress", questionId:null, trigger:"incorrect",
    text:"Keep going, You're still in this"}`, shown after any incorrect
    answer. Its text comes from the `pre_hints` row with
    `hint_type = 'post_stress'` when one is seeded.

## Batch reprocessing contract

Quartiles and BKT parameters are z-score-relative to the corpus, so after
inserting new questions `server/reprocessing.py::reprocess_corpus`:
1. rebuilds the metadata frame from **all** stored questions,
2. re-runs `derive_features` + `compute_probs`,
3. writes derived fields back through
   `Data_service.update_question_attributes`,
4. re-embeds skills (disk cache makes incremental batches cheap) and
   re-registers the similar-skills map.

Synchronous inside the request; graduate it to the 202-job pattern if corpora
grow.

## Stores & limits

- `services/storage/match_store.py`: UUID-keyed in-process `MatchStore` /
  `JobStore` behind the same seam philosophy as the data layer. Match records
  carry `playerIds`; grouped completion aggregates each player's result.
- **Single uvicorn worker only** until Phase B (Postgres) replaces the
  in-memory stores.
- ATags are resolved server-side from the selected MCQ option's pre-written
  diagnostics (`ContentGapType`, `Distractor_Impulsive`,
  `Distractor_Reading_Trap`); non-MCQ and untagged answers have none.
  Multiple tags are stored in `ResponseAnswerTag`. `stressTrigger` still
  drives the stress metric.
