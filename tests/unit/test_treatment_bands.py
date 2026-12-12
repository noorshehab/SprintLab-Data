import pytest

from services.treatment_bands import (
    BAND_MILD,
    BAND_MODERATE,
    BAND_SEVERE,
    band_for,
    diagnostic_cutoff,
    severity_z,
    treatment_value,
)

THRESHOLD = {'mean': 0.0, 'std': 1.0, 'sample_size': 1_000_000, 'test_type': 'ci'}


def test_diagnostic_cutoff_uses_ci_standard_error():
    cutoff = diagnostic_cutoff(THRESHOLD)
    assert cutoff == pytest.approx(0.00115, abs=1e-5)


def test_low_is_worse_severity_increases_as_delta_falls():
    assert severity_z('working_memory', -0.5, THRESHOLD) == pytest.approx(0.50115)
    assert severity_z('working_memory', 0.5, THRESHOLD) == 0.0


def test_attention_shorter_span_is_worse():
    # a diagnosed student has a span below the CI cutoff, so severity must
    # grow as the span shrinks (it used to be scored the other way round)
    assert severity_z('attention_span', -0.5, THRESHOLD) == pytest.approx(0.50115)
    assert severity_z('attention_span', 0.5, THRESHOLD) == 0.0


@pytest.mark.parametrize('delta,expected', [
    (-0.5, BAND_MILD),
    (-1.0, BAND_MODERATE),
    (-1.5, BAND_MODERATE),
    (-2.0, BAND_SEVERE),
    (-2.5, BAND_SEVERE),
])
def test_low_is_worse_band_boundaries(delta, expected):
    assert band_for('working_memory', delta, THRESHOLD) == expected


@pytest.mark.parametrize('delta,expected', [
    (-0.5, BAND_MILD),
    (-1.0, BAND_MODERATE),
    (-1.5, BAND_MODERATE),
    (-2.01, BAND_SEVERE),
    (-2.5, BAND_SEVERE),
])
def test_attention_band_boundaries(delta, expected):
    assert band_for('attention_span', delta, THRESHOLD) == expected


def test_missing_threshold_or_delta_has_no_band():
    assert band_for('working_memory', -1.0, None) is None
    assert band_for('working_memory', None, THRESHOLD) is None


@pytest.mark.parametrize('diagnosis,expected', [
    ('working_memory', {BAND_SEVERE: 2, BAND_MODERATE: 3, BAND_MILD: 4}),
    ('processing_speed', {BAND_SEVERE: 2, BAND_MODERATE: 3, BAND_MILD: 4}),
    ('flexibility', {BAND_SEVERE: 0, BAND_MODERATE: 2, BAND_MILD: 3}),
    ('attention_span', {BAND_SEVERE: 0, BAND_MODERATE: 2, BAND_MILD: 3}),
])
def test_treatment_values_for_each_band(diagnosis, expected):
    assert {band: treatment_value(diagnosis, band) for band in expected} == expected
