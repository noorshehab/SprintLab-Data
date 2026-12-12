import re
import numpy as np
import pandas as pd
from scipy import stats
from services.question_processing import language_tools
from services.question_processing.scibert_ner import ScienceEntityNER

#shared instance - model loads lazily on first extraction, never at import
_science_ner: ScienceEntityNER | None = None

def get_variable_ner() -> ScienceEntityNER:
    global _science_ner
    if _science_ner is None:
        _science_ner = ScienceEntityNER()
    return _science_ner


#source column names -> canonical internal names (question-processing schema)
COLUMN_ALIASES = {
    'Question_ID': 'question_id',
    'Question_Text': 'question_text',
    'Variables_Count': 'variables_count',
    'Logical_Steps': 'logical_steps',
    'Difficulty_Level': 'difficulty_level',
}
BLOOM_TAX={
    'Remember':1,
    'Understand':2,
    'Apply':3,
    'Analyze':4,
    'Evaluate':5,
    'Create':6
}
DEFAULT_BLOOM_LEVEL = 1

MIN_THEORETICAL_TIME = 30
SECONDS_PER_LOGICAL_STEP = 15

def derive_theoretical_time(logical_steps):
    """Theoretical solving time in seconds: 30s floor, +15s per logical step."""
    steps = pd.to_numeric(pd.Series(logical_steps), errors='coerce').fillna(0)
    return MIN_THEORETICAL_TIME + SECONDS_PER_LOGICAL_STEP * steps

def _minmax(series):
    """Min-max normalize to [0, 1]."""
    s = pd.to_numeric(pd.Series(series), errors='coerce')
    mn, mx = s.min(), s.max()
    if pd.isna(mn) or pd.isna(mx) or mn == mx:
        return pd.Series(0.0, index=s.index)
    return (s - mn) / (mx - mn)


def _z(series):
    s = pd.to_numeric(pd.Series(series), errors='coerce')
    if s.std(skipna=True) == 0 or pd.isna(s.std(skipna=True)):
        return s.fillna(0.0)
    return pd.Series(stats.zscore(s.fillna(s.mean())), index=s.index)


def _bloom_level(value):
    """Map a Bloom taxonomy label/number to its 1-6 ordinal, defaulting to 1."""
    if value is None:
        return DEFAULT_BLOOM_LEVEL
    try:
        if pd.isna(value):
            return DEFAULT_BLOOM_LEVEL
    except (TypeError, ValueError):
        pass
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return int(value)
    return BLOOM_TAX.get(str(value).strip().title(), DEFAULT_BLOOM_LEVEL)


def _bloom_aligned(bloom_tax, index):
    if isinstance(bloom_tax, pd.Series):
        return bloom_tax.reindex(index).map(_bloom_level)
    return pd.Series([_bloom_level(bloom_tax)] * len(index), index=index)


def derive_cognitive_load_index(variables_count, bloom_tax):
    """Cognitive load index, integer 1-5.

    zscore(variables_count) plus the Bloom taxonomy level (1-6), min-max
    scaled to 1-5.
    """
    index = pd.Series(variables_count).index
    score = _z(variables_count) + _bloom_aligned(bloom_tax, index)
    scaled = _minmax(score) * 4 + 1  # [1, 5]
    return np.rint(scaled).astype(int)


def derive_time_pressure_index(logical_steps, theoretical_time):
    """Time-pressure index, integer 1-5, from logical steps per second."""
    steps = pd.to_numeric(pd.Series(logical_steps), errors='coerce').fillna(0)
    seconds = pd.to_numeric(pd.Series(theoretical_time), errors='coerce')
    fallback = derive_theoretical_time(steps)
    seconds = seconds.where(seconds.notna() & (seconds > 0), fallback)
    pace = steps / seconds.clip(lower=1)
    scaled = _minmax(pace) * 4 + 1
    return np.rint(scaled).astype(int)


def _safe_quartile(series, q=4):
    """Quartile labels, falling back to all-Q1 when the score is constant."""
    s = pd.to_numeric(series, errors='coerce')
    if s.nunique(dropna=True) < 2:
        return pd.Series('Q1', index=series.index)
    try:
        return pd.qcut(s, q=q, labels=['Q1', 'Q2', 'Q3', 'Q4'], duplicates='drop')
    except ValueError:
        return pd.Series('Q1', index=series.index)


def derive_language_level(question_length, vocabulary_richness, num_clauses, num_sentences,curr_vocab):
    """language_level graded Q1-Q4 from the same composite z-score formula."""
    score = _z(question_length) + _z(vocabulary_richness) + _z(num_clauses) + _z(num_sentences)+_z(curr_vocab)
    scaled = _minmax(score)
    return _safe_quartile(scaled)


def derive_reasoning_level(logical_steps, bloom_tax):
    """Reasoning difficulty labelled from logical steps and Bloom level."""
    index = pd.Series(logical_steps).index
    score = _z(logical_steps) + _bloom_aligned(bloom_tax, index)
    scaled = _minmax(score)
    return _safe_quartile(scaled)


def derive_language_challenge(texts, languages, grade_bands, subjects, curriculums):
    """Flag questions with negation/exceptions/indirect phrasing via the word lists."""
    out = []
    for text, lang, gb, sub, curr in zip(texts, languages, grade_bands, subjects, curriculums):
        res = language_tools.language_challenge_flag(text, lang, gb, sub, curr)
        out.append(res)
    return out

#derive language challenge type


def derive_vocabulary_richness(texts, languages):
    out = []
    for text, lang in zip(texts, languages):
        out.append(language_tools.vocabulary_richness(text, lang))
    return out



def derive_features(df, text_col=None, language_col='Question_Language'):
    """Apply all derivations to a question metadata frame and return enriched copy.

    Canonical source columns are ``question_text``, ``variables_count``,
    ``logical_steps`` and ``bloom_taxonomy_level``. Legacy source names are
    aliased in :data:`COLUMN_ALIASES`. Derived columns are produced for
    language_level, reasoning_level, cognitive_load_index, language challenge
    fields and the text-based features used by ``prob_calcs``.
    """
    out = df.copy()

    #collapse source column names into canonical internal names
    rename = {}
    if text_col and text_col in out.columns:
        rename[text_col] = 'question_text'
    for src, internal in COLUMN_ALIASES.items():
        if src in out.columns and src not in rename:
            rename[src] = internal
    if rename:
        out = out.rename(columns=rename)

    if 'question_text' not in out.columns:
        out['question_text'] = ''
    out['question_text'] = out['question_text'].fillna('')
    texts = out['question_text'].astype(str)

    #language
    langs = texts.map(lambda t: language_tools.detect_language(t))
    out['language'] = langs

    #vocabulary richness from text
    out['vocabulary_richness'] = pd.Series(
        derive_vocabulary_richness(texts, langs), index=out.index
    )

    def _column(name, default=None):
        if name in out.columns:
            return out[name]
        return pd.Series([default] * len(out), index=out.index)

    gb = _column('grade_band')
    sub = _column('subject')
    curr = _column('curriculum')
    unit_ids = _column('unit_id')
    skill_ids = _column('skill_cluster_id')
    if 'Skill_Cluster_ID' in out.columns:
        skill_ids = skill_ids.where(
            skill_ids.notna() & (skill_ids.astype(str) != ''),
            out['Skill_Cluster_ID'],
        )

    #subject: explicit specific subject wins, otherwise infer from the
    #curriculum identifiers attached to the question
    sub = pd.Series(
        [
            language_tools.infer_subject(s, u, k)
            for s, u, k in zip(sub, unit_ids, skill_ids)
        ],
        index=out.index,
    )
    out['subject'] = sub

    challenge_results = derive_language_challenge(texts, langs, gb, sub, curr)
    out['language_challenging'] = pd.Series(
        [r['language_challenge'] for r in challenge_results], index=out.index
    )
    out['language_challenge_type'] = pd.Series(
        [r['language_challenge_type'] for r in challenge_results], index=out.index
    )
    out['curriculum_vocab_score'] = pd.Series(
        [r['curriculum_vocab_score'] for r in challenge_results], index=out.index
    )

    #text length features
    out['question_length'] = texts.map(lambda t: len(re.findall(r'\w+', t)) if t else 0)
    out['num_sentences'] = texts.map(lambda t: len(re.findall(r'[.!?。؟]', t)) if t else 0)
    out['num_clauses'] = texts.map(lambda t: len(re.findall(r'[,،;؛:]', t)) if t else 0)

    #raw DB-backed features
    if 'variables_count' not in out.columns:
        out['variables_count'] = 0
    if 'logical_steps' not in out.columns:
        out['logical_steps'] = 0
    out['variables_count'] = pd.to_numeric(out['variables_count'], errors='coerce').fillna(0)
    out['logical_steps'] = pd.to_numeric(out['logical_steps'], errors='coerce').fillna(0)
    bloom = out['bloom_taxonomy_level'] if 'bloom_taxonomy_level' in out.columns else pd.Series([None] * len(out), index=out.index)

    #quartiles
    out['language_level'] = derive_language_level(
        out['question_length'], out['vocabulary_richness'],
        out['num_clauses'], out['num_sentences'], out['curriculum_vocab_score'],
    )
    out['reasoning_level'] = derive_reasoning_level(out['logical_steps'], bloom)
    out['cognitive_load_index'] = derive_cognitive_load_index(out['variables_count'], bloom)
    derived_time = derive_theoretical_time(out['logical_steps'])
    if 'theoretical_time' in out.columns:
        explicit_time = pd.to_numeric(out['theoretical_time'], errors='coerce')
        out['theoretical_time'] = explicit_time.where(
            explicit_time.notna() & (explicit_time > 0), derived_time)
    else:
        out['theoretical_time'] = derived_time
    out['time_pressure_index'] = derive_time_pressure_index(
        out['logical_steps'], out['theoretical_time'])

    return out
