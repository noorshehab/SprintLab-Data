import numpy as np
import pandas as pd
import scipy.stats as stats

from services.answer_tagging import DISTRACTOR_IMPULSIVE

# Fallback parameters used when the DiagnosticThresholds table has no rows
# (e.g. the in-memory test repository).  The database is the source of truth:
# diagnosis() accepts a {diagnosis_id: row} mapping loaded by the engine.
DEFAULT_PARAMETERS = {
    'reasoning': {
        'mean': -0.1933, 'std': 0.0705, 'sample_size': 2891, 'test_type': 'ci'},
    'language': {
        'mean': -0.1668, 'std': 0.0673, 'sample_size': 2891, 'test_type': 'ci'},
    'attention_span': {
        'mean': 2.679, 'std': 0.546, 'sample_size': 2891, 'test_type': 'ci'},
    'flexibility': {
        'mean': -0.0705, 'std': 0.0322, 'sample_size': 2891, 'test_type': 'ci'},
    # (edited by mostafa nashaat reason: adding frustration threshold parameters using 2nd pass logic on train set)
    'frustration': {
        'mean': -0.2943, 'std': 0.0432, 'sample_size': 1736, 'test_type': 'ci'},
    # (edited by mostafa nashaat reason: adding working memory threshold parameters on train set)
    'working_memory': {
        'mean': -0.2232, 'std': 0.0479, 'sample_size': 959, 'test_type': 'ci'},
    'processing_speed': {
        'mean': -0.1226, 'std': 0.0782, 'sample_size': 2885, 'test_type': 'ci'},
    'stress': {'threshold': 2.0, 'test_type': 'threshold'},
    'impulsiveness': {'threshold': 0.33, 'test_type': 'threshold'},
}

# Legacy alias kept for callers that imported the old dict.
parameters = DEFAULT_PARAMETERS


def _threshold_row(thresholds, diagnosis_id):
    row = (thresholds or {}).get(diagnosis_id) or DEFAULT_PARAMETERS[diagnosis_id]
    return row


def _ci_test(delta, row, confidence=0.75):
    return CI(delta, row['mean'], row['std'],
              row.get('sample_size') or row.get('count'), confidence)


def _direct_test(metric, row):
    return test_threshold(metric, row['threshold'])

def CI(delta,diagnosis_mean,diagnosis_std,n,confidence=0.75):
    se=diagnosis_std/np.sqrt(n)

    z_critical= stats.norm.ppf(1 - (1 - confidence) / 2)

    ci_upper = diagnosis_mean + z_critical * se

    return delta < ci_upper

def test_threshold(metric,threshold):
    if metric > threshold:
        return True
    return False

def stress(df):
    stress_conditions=df[df['stress_triggers']>0]
    no_stress_conditions=df[df['stress_triggers']==0]
    return stress_conditions['error'].mean()/no_stress_conditions['error'].mean() if no_stress_conditions['error'].mean()>0 else np.nan

def impulsiveness_ratio(df):
    if 'atags' in df.columns:
        impulsive = df['atags'].apply(
            lambda tags: isinstance(tags, (list, tuple, set))
            and DISTRACTOR_IMPULSIVE in tags)
    else:
        impulsive = df['atag'] == DISTRACTOR_IMPULSIVE
    impluse_error=df[impulsive]
    regular_error=df[df['error']==1]
    return len(impluse_error)/len(regular_error) if len(regular_error)!= 0 else np.nan


# Legacy spelling kept for callers/tests.
implusivity = impulsiveness_ratio



#processing speed: time pressure is a computed measure, the question's
#time_pressure_index (1-5, logical steps per second of solving time, set by
#the question pipeline). High pressure = the top quartile of the student's
#answered questions (ties included), as working memory splits on load.
#delta = error on low-pressure questions - error on high-pressure ones; more
#errors under pressure gives a lower delta, which is worse, as for
#language/reasoning/working memory
def processing_speed(df):
    if 'time_pressure_index' not in df.columns:
        return np.nan
    pressure = pd.to_numeric(df['time_pressure_index'], errors='coerce')
    if pressure.notna().sum() == 0:
        return np.nan
    cut = pressure.quantile(0.75)
    high = df[pressure >= cut]['error'].mean()
    low = df[pressure < cut]['error'].mean()
    if pd.isna(high) or pd.isna(low):
        return np.nan
    return low - high


#reasoning
def reasoning(df):
    q1=df[df['reasoning_level']=='Q1']
    q1_error=q1['error'].mean()

    q4=df[df['reasoning_level']=='Q4']
    q4_error=q4['error'].mean()

    delta= q1_error-q4_error
    return delta

    
#language: excess error on questions the pipeline tags language_challenging
#(negation, exception, uncommon vocabulary, indirect phrasing, grammatical
#complexity; services/question_processing/language_tools.py) over the rest.
#delta = error on plain questions - error on challenging ones; lower is worse
def language(df):
    if 'language_challenging' not in df.columns:
        return np.nan
    challenging = df['language_challenging'].fillna(False).astype(bool)
    hard_error = df[challenging]['error'].mean()
    plain_error = df[~challenging]['error'].mean()
    if pd.isna(hard_error) or pd.isna(plain_error):
        return np.nan
    return plain_error - hard_error


#cognitive flexibility
def switch(df):
    df = df.sort_values('timestamps').reset_index(drop=True)
    df['next_unit'] = df['unit'].shift(-1)
    df['next_error'] = df['error'].shift(-1)

    # Check switch (unit changed)
    def check_switch(current_unit, next_unit):
        if current_unit is None or pd.isna(current_unit):
            return np.nan
        if next_unit is None or pd.isna(next_unit):
            return np.nan
        return 1 if current_unit != next_unit else 0

    df['is_switch'] = df.apply(
        lambda row: check_switch(row['unit'], row['next_unit']),
        axis=1
    )

    # Filter to valid transitions
    df_valid = df[df['next_unit'].notna()]
    if len(df_valid) == 0:
        return np.nan

    switch_error = df_valid[df_valid['is_switch'] == 1]['next_error'].mean()
    stay_error = df_valid[df_valid['is_switch'] == 0]['next_error'].mean()

    if pd.isna(switch_error) or pd.isna(stay_error):
        return np.nan

    return stay_error-switch_error

#sustained attention 
def attention(df):
    df['cum_error'] = df['error'].expanding().mean()

    df['error_increased'] = df['cum_error'].transform(
            lambda x: x > x.shift()
        )
    
    df['window_id'] = df['error_increased'].cumsum()
    
    # Count questions per window per student
    window_counts = df.groupby('window_id').size().reset_index(name='window_length')
  
    attn_span= window_counts['window_length'].mean()
    return attn_span

#effort
# (edited by mostafa nashaat reason: function to calculate frustration delta using isolated mistake logic)
def frustration_delta(df):
    errors = df['error'].values
    window_size = 3
    deltas = []
    
    for i in range(len(errors)):
        if errors[i] == 1 and (i == 0 or errors[i-1] == 0):
            start_idx = max(0, i - window_size)
            end_idx = min(len(errors), i + 1 + window_size)

            before_mistake = errors[start_idx : i]
            after_mistake = errors[i + 1 : end_idx]

            if len(before_mistake) > 0 and len(after_mistake) > 0:
                eb = np.mean(before_mistake)
                ea = np.mean(after_mistake)
                deltas.append(eb - ea)

    if not deltas:
        return np.nan
    return np.mean(deltas)

#cognitive load/working memory
# (edited by mostafa nashaat reason: calculate working memory delta)
def working_memory_delta(df):
    if 'cognitive_load' not in df.columns:
        return np.nan
    threshold = df['cognitive_load'].quantile(0.75)
    error_high = df[df['cognitive_load'] > threshold]['error'].mean()
    error_reg = df[df['cognitive_load'] <= threshold]['error'].mean()
    
    if pd.isna(error_high) or pd.isna(error_reg):
        return np.nan
        
    return error_reg - error_high


#diagnosis function: inputs-> student responses  

def diagnosis(df, thresholds=None):
    #thresholds: {diagnosis_id: row} loaded from DiagnosticThresholds; falls
    #back to DEFAULT_PARAMETERS when the repository has no rows
    processing_speed_delta=processing_speed(df)
    stress_ratio=stress(df)
    impulsivity_ratio=impulsiveness_ratio(df)
    reasoning_delta=reasoning(df)
    language_delta=language(df)
    switch_delta=switch(df)
    attention_delta=attention(df)
    # (edited by mostafa nashaat reason: use frustration_delta and working_memory_delta functions)
    frustration_val=frustration_delta(df)
    working_memory_val=working_memory_delta(df)

    #tests
    processing_speed_test=_ci_test(processing_speed_delta, _threshold_row(thresholds, 'processing_speed'))
    stress_test=_direct_test(stress_ratio, _threshold_row(thresholds, 'stress'))
    impulsiveness_test=_direct_test(impulsivity_ratio, _threshold_row(thresholds, 'impulsiveness'))
    reasoning_test=_ci_test(reasoning_delta, _threshold_row(thresholds, 'reasoning'))
    language_test=_ci_test(language_delta, _threshold_row(thresholds, 'language'))
    switch_test=_ci_test(switch_delta, _threshold_row(thresholds, 'flexibility'))
    attention_test=_ci_test(attention_delta, _threshold_row(thresholds, 'attention_span'))
    # (edited by mostafa nashaat reason: add frustration and working memory test to diagnosis)
    frustration_test=_ci_test(frustration_val, _threshold_row(thresholds, 'frustration'))
    working_memory_test=_ci_test(working_memory_val, _threshold_row(thresholds, 'working_memory'))

    diagnoses=[]
    if reasoning_test:
        diagnoses.append('reasoning')
    if language_test:
        diagnoses.append('language')
    if switch_test:
        diagnoses.append('flexibility')
    if attention_test:
        diagnoses.append('attention_span')
    # (edited by mostafa nashaat reason: add frustration and working memory diagnosis)
    if frustration_test:
        diagnoses.append('frustration')
    if working_memory_test:
        diagnoses.append('working_memory')
    if processing_speed_test:
        diagnoses.append('processing_speed')
    if stress_test:
        diagnoses.append('stress')
    if impulsiveness_test:
        diagnoses.append('impulsiveness')
    

    # (edited by mostafa nashaat reason: add frustration and working memory results to returned series)
    return pd.Series({ 'processing_speed':processing_speed_delta,'stress_ratio':stress_ratio,'reasoning':reasoning_delta,'language':language_delta,'flexibility':switch_delta,'attention':attention_delta,'frustration':frustration_val, 'working_memory':working_memory_val,'impulse_error_rate':impulsivity_ratio,
                      'processing_speed_diag':processing_speed_test,'impulsiveness_diag':impulsiveness_test,'stress_diag':stress_test,'reasoning_diag':reasoning_test,'language_diag':language_test,'flexibility_diag':switch_test,'attention_diag':attention_test,'frustration_diag':frustration_test, 'working_memory_diag':working_memory_test
                      ,'diagnoses':diagnoses})