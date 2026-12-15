"""Text-derived analytics for Atlas catalog questions.

Atlas sends no author fields (difficulty, Bloom level, logical steps, number
of variables, tags), but the language diagnosis and the language pre-hint only
need what our pipeline derives from the question text itself:

  language_challenging     negation / exception / indirect phrasing
  language_challenge_type  which of those
  language_level           Q1-Q4 by length, vocabulary, clauses, sentences

They are computed with the same functions the native pipeline uses
(services/question_processing/feature_derivation.derive_features) and stored
in catalog_question_analytics, keyed by the Atlas question id and overlaid on
read (services/catalog/store.py). The immutable Atlas source is never
changed. Everything that needs author input (difficulty, p_*, cognitive load,
time pressure, reasoning level) stays unknown (None); selection and BKT use
neutral defaults for those (services/question_defaults.py).

language_level is a quartile, relative to the bank it is computed over. It
is computed over the catalog questions only, so importing Atlas content does
not shift the native questions' quartiles (native reprocessing skips catalog
questions, server/reprocessing.py).
"""
from __future__ import annotations

import pandas as pd

# bump when the derivation changes, so a backfill recomputes stored rows
VERSION = 'text-v1'
FIELDS = ('language_challenging', 'language_challenge_type', 'language_level')
LANGUAGE_NAMES = {'ar': 'Arabic', 'arabic': 'Arabic', 'en': 'English', 'english': 'English'}


def _clean(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, 'item'):
        value = value.item()
    return value


def derive_text_analytics(questions) -> dict[str, dict]:
    """{question_id: {field: value}} for projected catalog questions."""
    from services.question_processing import feature_derivation
    questions = [q for q in questions if q is not None]
    if not questions:
        return {}
    frame = pd.DataFrame({
        'question_id': [q.id for q in questions],
        'question_text': [q.question_text or '' for q in questions],
        'Question_Language': [LANGUAGE_NAMES.get(str(getattr(q, 'language', '') or '').lower(),
                                                 'English') for q in questions],
        'grade_band': [getattr(q, 'grade', None) for q in questions],
        'subject': [getattr(q, 'subject', None) for q in questions],
        'curriculum': [getattr(q, 'curriculum', None) for q in questions],
        'unit_id': [q.unit_id for q in questions],
        'skill_cluster_id': [q.skill_cluster_id for q in questions],
    })
    enriched = feature_derivation.derive_features(frame)
    out = {}
    for _, row in enriched.iterrows():
        values = {name: _clean(row.get(name)) for name in FIELDS}
        values['language_challenging'] = bool(values['language_challenging'])
        if values['language_level'] is not None:
            values['language_level'] = str(values['language_level'])
        out[str(row['question_id'])] = values
    return out


def overlay(question, values: dict | None):
    """Apply stored text analytics to a projected catalog question."""
    if not values:
        return question
    for name in FIELDS:
        if name in values:
            setattr(question.attrs, name, values[name])
    question.text_analytics_ready = True
    return question
