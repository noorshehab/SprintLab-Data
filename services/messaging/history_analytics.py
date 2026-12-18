"""Project one validated backend player history onto the existing analytics engine."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from sqlalchemy import text

RESULT = "student.match-analytics.completed.v1"


class AwaitingCatalog(Exception):
    """Retry when Atlas has published all referenced question IDs."""


def selected(response):
    for field in ("selectedChoiceId", "selectedAnswer", "answerText"):
        if response[field] is not None:
            return response[field]
    if response["ordering"]:
        return [x["itemId"] for x in sorted(response["ordering"], key=lambda x: x["selectedPosition"])]
    if response["matching"]:
        return {x["leftPairId"]: x["selectedRightPairId"] for x in response["matching"]}
    return [x["selectedOptionId"] for x in sorted(response["dragDrop"], key=lambda x: x["blankNumber"])]


def utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)


def analyze(event, engine, conn):
    from services.catalog.source import grade_source
    service = engine.data_service
    student = "backend:" + event["playerProfileId"]
    match = "backend:" + event["matchId"]
    eligible = [a for a in event["answers"] if a["questionId"] and a["response"] is not None]
    if not eligible:
        return None
    questions = service.get_question([a["questionId"] for a in eligible])
    if len(questions) != len(eligible) or any(not getattr(q, "atlas_source", None) for q in questions):
        raise AwaitingCatalog()
    answers = []
    for item, q in zip(eligible, questions):
        value = selected(item["response"])
        if grade_source(q.atlas_source, value) != item["isCorrect"]:
            raise ValueError("Backend and Atlas grades disagree")
        answers.append(dict(questionId=item["questionId"], response=value,
                            responseTimeSeconds=item["elapsedSeconds"], timeOut=item["timedOut"],
                            hintsUsed=item["hintsUsed"], stressTrigger=item["stressTrigger"]))
    if service.get_student(student) is None:
        service.add_student(student)

    # A native response is keyed by (match, student, question). Preserve repeat
    # attempts as separate native rows, but train the engine once per player.
    repeats = Counter()
    native_ids = []
    for answer in answers:
        key = answer["questionId"]
        repeats[key] += 1
        occurrence = repeats[key]
        native_ids.append(match if occurrence == 1 else f"{match}:repeat:{occurrence}")
    for mid in dict.fromkeys(native_ids):
        conn.execute(text("INSERT INTO `Match` (MatchID, CreatedTimeStamp, MatchType, NumParticipants) "
                          "VALUES (:mid,:ended,:kind,:players) ON DUPLICATE KEY UPDATE MatchID=MatchID"),
                     dict(mid=mid, ended=utc(event["match"]["endedAtUtc"]),
                          kind=event["match"]["matchType"], players=event["match"]["totalPlayers"]))
    outcome = engine.complete_match(dict(matchId=match, studentId=student, answers=answers),
                                    response_match_ids=native_ids)
    return dict(eventType=RESULT, eventId=event["eventId"], environment=event["environment"],
                matchId=event["matchId"], playerProfileId=event["playerProfileId"],
                processedAnswers=len(answers), skippedAnswers=len(event["answers"])-len(answers),
                mastery=outcome["updatedPriors"], diagnoses=sorted(service.get_diagnoses(student) or []))
