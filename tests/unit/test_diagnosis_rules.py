"""One test per behavioral diagnosis rule, plus the locked default thresholds.

Each test starts from a neutral frame (no errors, so every metric is either
NaN or far from its cutoff) and changes only what its rule looks at.
"""
import numpy as np
import pandas as pd
import pytest

from services.answer_tagging import DISTRACTOR_IMPULSIVE
from services.behavioral_diagnosis import behavioral_diagnosis as bd
from services.behavioral_diagnosis.behavioral_diagnosis import (
    CI, DEFAULT_PARAMETERS, diagnosis, test_threshold as threshold_test)

N = 40


def _frame(**overrides):
    df = pd.DataFrame({
        'error': [0] * N,
        'stress_triggers': [0] * N,
        'atag': [None] * N,
        'atags': [[] for _ in range(N)],
        'time_pressure_index': [[1, 2, 4, 5][i % 4] for i in range(N)],
        'language_challenging': [i % 3 == 0 for i in range(N)],
        'reasoning_level': [['Q1', 'Q2', 'Q3', 'Q4'][i % 4] for i in range(N)],
        'language_level': [['Q1', 'Q2', 'Q3', 'Q4'][i % 4] for i in range(N)],
        'unit': ['U1'] * N,
        'timestamps': list(range(N)),
        'cognitive_load': [1] * N,
    })
    for column, values in overrides.items():
        df[column] = values
    return df


def _diagnosed(df, thresholds=None):
    return list(diagnosis(df, thresholds)['diagnoses'])


#--- locked defaults -----------------------------------------------------

def test_default_parameters_are_locked():
    assert DEFAULT_PARAMETERS['stress'] == {'threshold': 2.0, 'test_type': 'threshold'}
    assert DEFAULT_PARAMETERS['impulsiveness'] == {'threshold': 0.33, 'test_type': 'threshold'}
    expected_ci = {
        'reasoning': (-0.1933, 0.0705, 2891),
        'language': (-0.1668, 0.0673, 2891),
        'attention_span': (-0.3651, 0.2688, 2891),
        'flexibility': (-0.0705, 0.0322, 2891),
        'frustration': (-0.2943, 0.0432, 1736),
        'working_memory': (-0.2232, 0.0479, 959),
        'processing_speed': (-0.1226, 0.0782, 2885),
    }
    for diagnosis_id, (mean, std, n) in expected_ci.items():
        row = DEFAULT_PARAMETERS[diagnosis_id]
        assert (row['mean'], row['std'], row['sample_size'], row['test_type']) == (
            mean, std, n, 'ci'), diagnosis_id
    assert set(DEFAULT_PARAMETERS) == set(expected_ci) | {'stress', 'impulsiveness'}


def test_ci_rule_is_strictly_below_the_75pct_upper_bound():
    mean, std, n = -0.2, 0.1, 100
    upper = mean + 1.1503493803760079 * std / np.sqrt(n)
    assert CI(upper - 1e-9, mean, std, n)
    assert not CI(upper, mean, std, n)
    assert not CI(np.nan, mean, std, n)


def test_threshold_rule_is_strictly_above():
    assert threshold_test(2.01, 2.0)
    assert not threshold_test(2.0, 2.0)
    assert not threshold_test(np.nan, 2.0)


def test_neutral_frame_and_nan_metrics_diagnose_nothing():
    result = diagnosis(_frame())
    assert list(result['diagnoses']) == []
    # no errors at all -> ratio metrics are undefined rather than zero
    assert np.isnan(result['stress_ratio'])
    assert np.isnan(result['impulse_error_rate'])
    assert np.isnan(result['frustration'])
    assert np.isnan(result['working_memory'])


#--- one rule each -------------------------------------------------------

def test_reasoning_more_errors_on_hard_reasoning_questions():
    errors = [1 if lvl == 'Q4' else 0 for lvl in _frame()['reasoning_level']]
    df = _frame(error=errors, language_level=['Q2'] * N)
    assert 'reasoning' in _diagnosed(df)


def test_language_more_errors_on_language_challenging_questions():
    errors = [1 if hard else 0 for hard in _frame()['language_challenging']]
    result = diagnosis(_frame(error=errors))
    assert result['language'] == -1
    assert 'language' in result['diagnoses']


def test_language_ignores_text_length_quartiles():
    # long (Q4) questions failing but no challenging wording: not language
    errors = [1 if lvl == 'Q4' and not hard else 0 for lvl, hard in zip(
        _frame()['language_level'], _frame()['language_challenging'])]
    result = diagnosis(_frame(error=errors, reasoning_level=['Q2'] * N))
    assert result['language'] > 0
    assert 'language' not in result['diagnoses']


def test_flexibility_errors_right_after_a_unit_switch():
    units = ['U1' if (i // 4) % 2 == 0 else 'U2' for i in range(N)]
    errors = [1 if i > 0 and units[i] != units[i - 1] else 0 for i in range(N)]
    df = _frame(unit=units, error=errors)
    result = diagnosis(df)
    assert result['flexibility'] < 0
    assert 'flexibility' in result['diagnoses']


def _matches(per_match_errors, matches=10):
    """Frame of `matches` 10-question matches with errors at the given
    positions (0-based) in every match."""
    errors = [1 if q in per_match_errors else 0 for _ in range(matches) for q in range(10)]
    n = len(errors)
    return _frame(error=errors, match_id=[f'm{i // 10}' for i in range(n)]) if n == N else \
        pd.DataFrame({'error': errors, 'match_id': [f'm{i // 10}' for i in range(n)],
                      'timestamps': list(range(n))})


def test_attention_errors_bunched_late_in_each_match():
    # same accuracy (3 errors a match): late errors are fading, spread are not
    late = bd.attention(_matches({7, 8, 9}))
    spread = bd.attention(_matches({1, 4, 7}))
    assert late < spread
    cutoff = bd.CI  # the CI rule itself: flagged below the lowest-quartile mean
    row = DEFAULT_PARAMETERS['attention_span']
    assert cutoff(late, row['mean'], row['std'], row['sample_size'])
    assert not cutoff(spread, row['mean'], row['std'], row['sample_size'])


def test_attention_late_errors_through_the_full_diagnosis():
    df = _frame(error=[1 if i % 10 >= 7 else 0 for i in range(N)],
                match_id=[f'm{i // 10}' for i in range(N)])
    result = diagnosis(df)
    assert result['attention'] < -2
    assert 'attention_span' in result['diagnoses']


def test_attention_uniformly_weak_students_are_not_diagnosed():
    # 300 students with half their answers wrong, independently of position,
    # over 20 matches: on average no fading, and only chance flags (the old
    # whole-history metric flagged every one of them)
    rng = np.random.default_rng(0)
    row = DEFAULT_PARAMETERS['attention_span']
    values = []
    for _ in range(300):
        errors = (rng.random(200) < 0.5).astype(int).tolist()
        values.append(bd.attention(pd.DataFrame({
            'error': errors, 'match_id': [f'm{i // 10}' for i in range(200)],
            'timestamps': list(range(200))})))
    assert abs(np.mean(values)) < 0.05
    flagged = np.mean([CI(v, row['mean'], row['std'], row['sample_size']) for v in values])
    assert flagged < 0.15


def test_attention_ignores_accuracy_when_errors_are_spread():
    # 1, 3 and 5 errors a match, all spread out: none of them fade
    for positions in ({4}, {1, 4, 7}, {0, 2, 4, 6, 8}):
        value = bd.attention(_matches(positions))
        assert value > DEFAULT_PARAMETERS['attention_span']['mean'], positions


def test_attention_without_match_ids_uses_blocks_of_ten():
    df = _matches({7, 8, 9}).drop(columns=['match_id'])
    assert bd.attention(df) == pytest.approx(bd.attention(_matches({7, 8, 9})))


def test_attention_no_errors_not_diagnosed():
    assert 'attention_span' not in _diagnosed(_frame())


def test_frustration_errors_pile_up_after_a_first_mistake():
    pattern = [0, 0, 0, 1, 1, 1, 1]
    errors = [pattern[i % len(pattern)] for i in range(N)]
    result = diagnosis(_frame(error=errors))
    assert result['frustration'] < DEFAULT_PARAMETERS['frustration']['mean']
    assert 'frustration' in result['diagnoses']


def test_working_memory_errors_on_high_load_questions():
    load = [5 if i >= 30 else 1 for i in range(N)]
    errors = [1 if i >= 30 else 0 for i in range(N)]
    result = diagnosis(_frame(cognitive_load=load, error=errors))
    assert result['working_memory'] == -1
    assert 'working_memory' in result['diagnoses']


def test_processing_speed_more_errors_under_time_pressure():
    # high pressure = top quartile of time_pressure_index (here: 5); delta =
    # error(low) - error(high); more errors under pressure is worse (lower)
    errors = [1 if tpi == 5 else 0 for tpi in _frame()['time_pressure_index']]
    result = diagnosis(_frame(error=errors))
    assert result['processing_speed'] == -1
    assert 'processing_speed' in result['diagnoses']


def test_processing_speed_fewer_errors_under_pressure_is_not_flagged():
    errors = [0 if tpi == 5 else 1 for tpi in _frame()['time_pressure_index']]
    result = diagnosis(_frame(error=errors))
    assert result['processing_speed'] == 1
    assert 'processing_speed' not in result['diagnoses']


def test_stress_errors_double_under_stress_triggers():
    triggers = [1 if i % 4 == 0 else 0 for i in range(N)]
    # all triggered answers wrong, 1 in 6 untriggered answers wrong
    errors = [1 if t else (1 if i % 6 == 1 else 0) for i, t in enumerate(triggers)]
    result = diagnosis(_frame(stress_triggers=triggers, error=errors))
    assert result['stress_ratio'] > 2.0
    assert 'stress' in result['diagnoses']


def test_stress_threshold_from_db_overrides_default():
    triggers = [1 if i % 4 == 0 else 0 for i in range(N)]
    errors = [1 if t else (1 if i % 6 == 1 else 0) for i, t in enumerate(triggers)]
    df = _frame(stress_triggers=triggers, error=errors)
    raised = {'stress': {'threshold': 100.0, 'test_type': 'threshold'}}
    assert 'stress' not in _diagnosed(df, raised)


def test_impulsiveness_share_of_impulsive_errors():
    errors = [1 if i % 2 == 0 else 0 for i in range(N)]
    atags = [[DISTRACTOR_IMPULSIVE] if i % 4 == 0 else [] for i in range(N)]
    result = diagnosis(_frame(error=errors, atags=atags))
    assert result['impulse_error_rate'] == pytest.approx(0.5)
    assert 'impulsiveness' in result['diagnoses']


def test_impulsiveness_below_threshold_not_diagnosed():
    errors = [1 if i % 2 == 0 else 0 for i in range(N)]
    atags = [[DISTRACTOR_IMPULSIVE] if i == 0 else [] for i in range(N)]
    assert 'impulsiveness' not in _diagnosed(_frame(error=errors, atags=atags))


def test_every_diagnosis_has_a_rule_test():
    covered = {'reasoning', 'language', 'flexibility', 'attention_span',
               'frustration', 'working_memory', 'processing_speed',
               'stress', 'impulsiveness'}
    assert covered == set(DEFAULT_PARAMETERS)
    assert bd.diagnosis is diagnosis
