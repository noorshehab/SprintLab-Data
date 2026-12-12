"""Shared treatment-row metadata.

Treatment rows live in the Treatment table and carry
{diagnosis_id, question_attribute, query_operator, value}.
Two of the current treatments are ordering-only: they are stored on the
student as treatment rows so escalation logic and the API can see them,
but they are never translated into query conditions.
"""

INTERLEAVE_ATTRIBUTE = 'interleave'
ATTENTION_CREEP_ATTRIBUTE = 'interleave_difficult'

# attributes that must never reach Data_service.query()
NON_QUERY_TREATMENT_ATTRIBUTES = frozenset({
    INTERLEAVE_ATTRIBUTE,
    ATTENTION_CREEP_ATTRIBUTE,
})
