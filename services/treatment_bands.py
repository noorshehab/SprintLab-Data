from __future__ import annotations

from math import sqrt
from statistics import NormalDist

from services.treatment_schema import (
    INTERLEAVE_ATTRIBUTE,
    ATTENTION_CREEP_ATTRIBUTE,
)

CI_CONFIDENCE = 0.75
Z_CRITICAL = NormalDist().inv_cdf(1 - (1 - CI_CONFIDENCE) / 2)
BAND_Z_CUTS = (1.0, 2.0)

BAND_SEVERE = 'severe'
BAND_MODERATE = 'moderate'
BAND_MILD = 'mild'

DELTA_DIRECTIONS = {
    'working_memory': -1,
    'processing_speed': -1,
    'flexibility': -1,
    # attention span = mean questions per error-free window; shorter is worse
    'attention_span': -1,
}

BANDED_DIAGNOSES = frozenset(DELTA_DIRECTIONS)

TREATMENT_ATTRIBUTES = {
    'working_memory': 'cognitive_load',
    'processing_speed': 'time_pressure_index',
    'flexibility': INTERLEAVE_ATTRIBUTE,
    'attention_span': ATTENTION_CREEP_ATTRIBUTE,
}

TREATMENT_LEVELS = {
    'working_memory': {BAND_SEVERE: 2, BAND_MODERATE: 3, BAND_MILD: 4},
    'processing_speed': {BAND_SEVERE: 2, BAND_MODERATE: 3, BAND_MILD: 4},
    'flexibility': {BAND_SEVERE: 0, BAND_MODERATE: 2, BAND_MILD: 3},
    'attention_span': {BAND_SEVERE: 0, BAND_MODERATE: 2, BAND_MILD: 3},
}


def diagnostic_cutoff(threshold_row: dict | None,
                      confidence: float = CI_CONFIDENCE) -> float | None:
    if not threshold_row:
        return None
    mean = threshold_row.get('mean')
    std = threshold_row.get('std')
    sample_size = threshold_row.get('sample_size') or threshold_row.get('count')
    if mean is None or std is None:
        return None
    try:
        mean = float(mean)
        std = float(std)
        sample_size = int(sample_size) if sample_size else 0
    except (TypeError, ValueError):
        return None
    if sample_size <= 0:
        return mean
    z_critical = NormalDist().inv_cdf(1 - (1 - confidence) / 2)
    return mean + z_critical * std / sqrt(sample_size)


def severity_z(diagnosis_id: str, delta: float | None,
               threshold_row: dict | None) -> float | None:
    direction = DELTA_DIRECTIONS.get(diagnosis_id)
    cutoff = diagnostic_cutoff(threshold_row)
    if direction is None or delta is None or cutoff is None:
        return None
    try:
        delta = float(delta)
        std = float(threshold_row.get('std'))
    except (TypeError, ValueError):
        return None
    if std <= 0:
        return None
    return max(0.0, direction * (delta - cutoff) / std)


def band_for(diagnosis_id: str, delta: float | None,
             threshold_row: dict | None) -> str | None:
    score = severity_z(diagnosis_id, delta, threshold_row)
    if score is None:
        return None
    if score >= BAND_Z_CUTS[1]:
        return BAND_SEVERE
    if score >= BAND_Z_CUTS[0]:
        return BAND_MODERATE
    return BAND_MILD


def treatment_value(diagnosis_id: str, band: str) -> int | None:
    return TREATMENT_LEVELS.get(diagnosis_id, {}).get(band)
