"""Which analytics run: one place to read ANALYTICS_MODE.

Modes
  full          every behavioral diagnosis (today's behaviour; the default)
  bkt_language  BKT + bandit, and of the behavioral diagnoses only language
  bkt           BKT + bandit only; the behavioral diagnosis does not run

BKT (mastery after every match), content gaps and the bandit's question
selection run in every mode. A mode is just a set of enabled diagnoses, so a
new mode is one entry in MODES. ENABLED_DIAGNOSES (comma-separated, or
"none") overrides the mode's set, e.g. ENABLED_DIAGNOSES=language,stress.

A diagnosis that is disabled is never stored by a new run, and diagnoses a
student already has stored for it are ignored while it is disabled: they do
not drive treatments, ordering, pre-hints, post-feedback or group profiles
(Data_Service.get_diagnoses / get_treatments filter them). The stored rows
and the diagnosis history are left untouched, so switching back to `full`
uses them again until the next diagnosis run replaces them.

Read at call time (not import time) so tests and a restarted process see the
current environment. An unknown value is an error: the server refuses to
start (server/main.py lifespan) rather than silently running everything.
"""
from __future__ import annotations

import os

# every diagnosis the behavioral engine can produce
BEHAVIORAL_DIAGNOSES = frozenset({
    'reasoning', 'language', 'flexibility', 'attention_span', 'frustration',
    'working_memory', 'processing_speed', 'stress', 'impulsiveness',
})

MODES: dict[str, frozenset] = {
    'full': BEHAVIORAL_DIAGNOSES,
    'bkt_language': frozenset({'language'}),
    'bkt': frozenset(),
}
DEFAULT_MODE = 'full'

# diagnosis name -> its flag in behavioral_diagnosis.diagnosis()'s result
DIAG_FLAGS = {
    'reasoning': 'reasoning_diag', 'language': 'language_diag',
    'flexibility': 'flexibility_diag', 'attention_span': 'attention_diag',
    'frustration': 'frustration_diag', 'working_memory': 'working_memory_diag',
    'processing_speed': 'processing_speed_diag', 'stress': 'stress_diag',
    'impulsiveness': 'impulsiveness_diag',
}


def analytics_mode(env=None) -> str:
    env = os.environ if env is None else env
    mode = (env.get('ANALYTICS_MODE') or DEFAULT_MODE).strip().lower()
    if mode not in MODES:
        raise ValueError(f"ANALYTICS_MODE must be one of {sorted(MODES)}, got '{mode}'")
    return mode


def enabled_diagnoses(env=None) -> frozenset:
    env = os.environ if env is None else env
    override = (env.get('ENABLED_DIAGNOSES') or '').strip()
    if override:
        if override.lower() == 'none':
            return frozenset()
        names = frozenset(n.strip() for n in override.split(',') if n.strip())
        unknown = names - BEHAVIORAL_DIAGNOSES
        if unknown:
            raise ValueError(f"ENABLED_DIAGNOSES has unknown diagnoses {sorted(unknown)}; "
                             f"known: {sorted(BEHAVIORAL_DIAGNOSES)}")
        return names
    return MODES[analytics_mode(env)]


def behavioral_enabled(env=None) -> bool:
    return bool(enabled_diagnoses(env))


def is_active_diagnosis(name, enabled=None) -> bool:
    """False only for a behavioral diagnosis that is switched off. Anything
    else (a skill id on a content-gap treatment row, 'general') is kept."""
    enabled = enabled_diagnoses() if enabled is None else enabled
    return str(name) not in BEHAVIORAL_DIAGNOSES or str(name) in enabled


def active_diagnoses(diagnoses) -> list:
    enabled = enabled_diagnoses()
    return [d for d in (diagnoses or []) if is_active_diagnosis(d, enabled)]


def active_treatments(rows) -> list:
    enabled = enabled_diagnoses()
    return [r for r in (rows or [])
            if is_active_diagnosis(r.get('diagnosis_id'), enabled)]


def describe(env=None) -> dict:
    return {'analyticsMode': analytics_mode(env),
            'enabledDiagnoses': sorted(enabled_diagnoses(env))}
