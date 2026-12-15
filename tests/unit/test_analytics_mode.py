"""ANALYTICS_MODE: full / bkt_language / bkt, and questions with missing
derived values (e.g. Atlas catalog imports before enrichment).

BKT and the bandit run in every mode; the behavioral diagnosis only for the
diagnoses the mode enables. Stored diagnoses of a disabled diagnosis are
ignored, not deleted.
"""
import pandas as pd
import pytest

from scripts.simulate.offline import build_analytics
from scripts.simulate.play import load_question_set
from services import analytics_mode as am
from services.behavioral_diagnosis import behavioral_diagnosis_engine as engine_module
from services.question_defaults import fill_difficulties, bkt_params


@pytest.fixture
def mode(monkeypatch):
    def set_mode(value, enabled=None):
        monkeypatch.setenv('ANALYTICS_MODE', value)
        if enabled is None:
            monkeypatch.delenv('ENABLED_DIAGNOSES', raising=False)
        else:
            monkeypatch.setenv('ENABLED_DIAGNOSES', enabled)
    return set_mode


@pytest.fixture
def analytics():
    return build_analytics(load_question_set())


#--- the setting ---------------------------------------------------------------

def test_modes_map_to_enabled_diagnoses():
    assert am.enabled_diagnoses({}) == am.BEHAVIORAL_DIAGNOSES          # default full
    assert am.enabled_diagnoses({'ANALYTICS_MODE': 'full'}) == am.BEHAVIORAL_DIAGNOSES
    assert am.enabled_diagnoses({'ANALYTICS_MODE': 'bkt_language'}) == {'language'}
    assert am.enabled_diagnoses({'ANALYTICS_MODE': 'BKT'}) == frozenset()
    assert am.enabled_diagnoses({'ANALYTICS_MODE': 'bkt', 'ENABLED_DIAGNOSES': 'language,stress'}) \
        == {'language', 'stress'}
    assert am.enabled_diagnoses({'ENABLED_DIAGNOSES': 'none'}) == frozenset()


@pytest.mark.parametrize('env', [{'ANALYTICS_MODE': 'behaviour'},
                                 {'ENABLED_DIAGNOSES': 'language,telepathy'}])
def test_unknown_values_are_refused(env):
    with pytest.raises(ValueError):
        am.enabled_diagnoses(env)


def test_server_refuses_to_start_with_an_unknown_mode(monkeypatch):
    from fastapi.testclient import TestClient
    from server.main import app
    monkeypatch.setenv('ANALYTICS_MODE', 'behaviour')
    with pytest.raises(ValueError):
        with TestClient(app):
            pass


def test_health_reports_the_mode(mode):
    from fastapi.testclient import TestClient
    from server.main import app
    mode('bkt_language')
    with TestClient(app) as client:
        body = client.get('/health').json()
    assert body['analyticsMode'] == 'bkt_language'
    assert body['enabledDiagnoses'] == ['language']


#--- which diagnoses run ---------------------------------------------------------

def _everything_flagged(df, thresholds=None):
    names = sorted(am.BEHAVIORAL_DIAGNOSES)
    values = {flag: True for flag in am.DIAG_FLAGS.values()}
    values.update({'stress_ratio': 0.9, 'language': -1.0})
    values['diagnoses'] = names
    return pd.Series(values)


@pytest.mark.parametrize('mode_name, expected', [
    ('full', sorted(am.BEHAVIORAL_DIAGNOSES)),
    ('bkt_language', ['language']),
    ('bkt', []),
])
def test_diagnosis_stores_only_enabled_diagnoses(analytics, mode, monkeypatch, mode_name, expected):
    mode(mode_name)
    monkeypatch.setattr(engine_module, 'diagnosis', _everything_flagged)
    ds = analytics.data_service
    ds.add_student('S1')
    q = ds.list_questions()[0]
    analytics.process_responses('S1', [('m1', '', q.id, None, True, False, 10.0, 0, 0, None)])
    result = analytics.bd_engine.diagnose_student('S1', force=True)
    assert sorted(ds.get_stored_diagnoses('S1')) == expected
    if mode_name == 'bkt':
        assert result is None                       # the behavioral run is skipped
        assert ds.get_diagnoses_history('S1') == []
    else:
        flagged = sorted(n for n, flag in am.DIAG_FLAGS.items() if result[flag])
        assert flagged == expected


def test_stored_diagnoses_of_a_disabled_diagnosis_are_ignored_not_deleted(analytics, mode):
    ds = analytics.data_service
    ds.add_student('S1')
    ds.add_diagnosis('S1', ['stress', 'language', 'processing_speed'])
    ds.create_treatment('S1', 'processing_speed', 'time_pressure_index', '<=', 2)
    ds.create_treatment('S1', 'KC-1', 'bloom_taxonomy_level', 'in', ['Remember'])  # content gap

    mode('bkt')
    assert ds.get_diagnoses('S1') == []
    assert [r['diagnosis_id'] for r in ds.get_treatments('S1')] == ['KC-1']
    mode('bkt_language')
    assert ds.get_diagnoses('S1') == ['language']
    mode('full')
    assert sorted(ds.get_diagnoses('S1')) == ['language', 'processing_speed', 'stress']
    assert len(ds.get_treatments('S1')) == 2


def test_disabled_diagnoses_drive_no_pre_hints_or_treatment_plan(analytics, mode):
    from services.Entities import PreHint
    ds = analytics.data_service
    ds.add_student('S1')
    ds.add_diagnosis('S1', ['stress', 'flexibility'])
    ds.add_pre_hint(PreHint(hint_id='h-flex', diagnosis='flexibility', hint_type='pre',
                            hint_text='switch'))
    mode('full')
    questions, pre_hints, _ = analytics.match_service.set_match('S1')
    assert [h.hint_id for h in pre_hints] == ['h-flex']          # control
    mode('bkt')
    questions, pre_hints, _ = analytics.match_service.set_match('S1')
    assert pre_hints == []
    assert all(not item.get('pre_hint_ids') for item in questions)
    plan = analytics.treatment_service.set_treatment_plan('S1')
    assert all(row['diagnosis_id'] not in am.BEHAVIORAL_DIAGNOSES for row in plan or [])


#--- questions without derived values -------------------------------------------

UNENRICHED = ('difficulty_level', 'p_t', 'p_s', 'p_g', 'cognitive_load',
              'cognitive_load_index', 'time_pressure_index', 'language_level',
              'reasoning_level', 'bloom_taxonomy_level')


def _strip(question):
    for name in UNENRICHED:
        setattr(question.attrs, name, None)


def test_neutral_defaults():
    assert fill_difficulties([0.2, None, 0.8, float('nan')]) == [0.2, 0.5, 0.8, 0.5]
    assert fill_difficulties([0.2, None, 0.4, 0.9]) == [0.2, 0.4, 0.4, 0.9]
    assert fill_difficulties([None, None]) == [0.5, 0.5]

    class Q:
        p_g, p_s, p_t = None, 0.05, None
    assert bkt_params(Q) == (0.3, 0.05, 0.017)


@pytest.mark.parametrize('mode_name', ['full', 'bkt_language', 'bkt'])
@pytest.mark.parametrize('how_many', ['all', 'half'])
def test_unenriched_questions_are_served_answered_and_update_mastery(analytics, mode, mode_name, how_many):
    """Before: MAB.py `(1-np.mean(priors))*difficulty*learning` raised
    TypeError for a None difficulty, so the match failed (#30 review)."""
    mode(mode_name)
    ds = analytics.data_service
    questions = ds.list_questions()
    for q in questions if how_many == 'all' else questions[::2]:
        _strip(q)
    ds.add_student('S1')
    for m in range(3):
        items, _, _ = analytics.match_service.set_match('S1')
        assert items, 'a match was served'
        answers = []
        for item in items:
            q = item['q']
            option = next(o for o in q.options if o.is_correct)
            answers.append({'questionId': q.id, 'optionId': option.option_id,
                            'responseTimeSeconds': 20.0})
        result = analytics._complete_player('S1', f'm{m}', answers)
    priors = ds.get_priors('S1')
    assert priors and all(0.0 < v < 1.0 for v in priors.values())
    assert any(v > 0.5 for v in result['updatedPriors'].values())
