"""Answers for Atlas catalog questions in simulated play (run-through, sims)."""
from __future__ import annotations


def atlas_response(source: dict, right: bool) -> dict:
    """The typed answer body for an Atlas catalog question (its DTO carries
    `atlasDefinition`): right or wrong, in the shapes grade_source expects."""
    kind = source['questionType']
    if kind == 'MCQ':
        return {'optionId': next(c['choiceId'] for c in source['choices'] if c['isCorrect'] is right)}
    if kind == 'TrueOrFalse':
        return {'response': source['correctAnswer'] if right else not source['correctAnswer']}
    if kind == 'FillBlank':
        return {'response': source['acceptedAnswers'][0] if right else '#not-an-answer#'}
    if kind == 'Ordering':
        order = [i['itemId'] for i in sorted(source['items'], key=lambda i: i['correctPosition'])]
        return {'response': order if right else order[::-1]}
    if kind == 'MatchingPairs':
        ids = [p['pairId'] for p in source['pairs']]
        wrong = ids[1:] + ids[:1]
        return {'response': {i: (i if right or len(ids) < 2 else wrong[k]) for k, i in enumerate(ids)}}
    by_text = {}
    for option in source['options']:
        by_text.setdefault(option['optionText'], []).append(option['optionId'])
    order = [by_text[b['correctText']].pop(0)
             for b in sorted(source['blankAnswers'], key=lambda b: b['blankNumber'])]
    return {'response': order if right else order[::-1] if len(order) > 1 else ['#none#']}
