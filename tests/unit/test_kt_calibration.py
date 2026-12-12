"""calibrate_priors over the first response window, with similar skills."""
import pytest

from services.Data_service import Data_Service
from services.knowledge_tracing.knowledge_tracing_engine import knowledge_tracing_engine
from services.Interfaces import SigletonMeta
from services.storage.memory import InMemoryRepository


def _setup(errors, priors):
    SigletonMeta._instances.clear()  # Data_Service is a singleton
    ds = Data_Service(repository=InMemoryRepository())
    ds.add_student('S1')
    ds.add_skill('KC-A', ['KC-SIM'])
    ds.add_skill('KC-SIM', [])
    for skill, value in priors.items():
        ds.update_priors('S1', skill, value)
    for i in range(len(errors)):
        ds.add_question(q_id=f'q{i}', skill_cluster_id='KC-A', unit_id='U1')
    ds.update_responses('S1', [
        ('m1', '', f'q{i}', 1, bool(err), False, 10.0, 0, 0, None)
        for i, err in enumerate(errors)])
    return ds, knowledge_tracing_engine(ds, calibration_window=10)


def test_correct_answers_raise_direct_skill_by_ten_percent_each():
    ds, kt = _setup([False, False], {'KC-A': 0.5, 'KC-SIM': 0.5})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-A'] == pytest.approx(0.5 * 1.1 * 1.1)


def test_wrong_answers_lower_direct_skill_and_clamp():
    ds, kt = _setup([True] * 10, {'KC-A': 0.5, 'KC-SIM': 0.5})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-A'] == pytest.approx(0.5 * 0.9 ** 10)

    ds, kt = _setup([False] * 10, {'KC-A': 0.9, 'KC-SIM': 0.5})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-A'] == 0.99


def test_only_the_first_window_is_used():
    ds, kt = _setup([False] * 10 + [True] * 5, {'KC-A': 0.5, 'KC-SIM': 0.5})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-A'] == 0.99  # 10 correct, the 5 wrong ignored


def test_similar_skill_moves_in_the_same_direction():
    ds, kt = _setup([False], {'KC-A': 0.5, 'KC-SIM': 0.5})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-SIM'] > 0.5

    ds, kt = _setup([True], {'KC-A': 0.5, 'KC-SIM': 0.5})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-SIM'] < 0.5


def test_similar_skill_update_as_implemented_copies_the_direct_prior():
    """Current behavior: the similar skill becomes (direct skill's prior
    before this answer) x 1.05 / 0.95, overwriting its own prior. The
    inline comment says 'apply proportional change'. See the xfail below."""
    ds, kt = _setup([False], {'KC-A': 0.8, 'KC-SIM': 0.2})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-SIM'] == pytest.approx(0.8 * 1.05)


@pytest.mark.xfail(strict=True, reason=(
    'calibrate_priors scales the similar skill from the DIRECT skill prior, '
    'not its own; flip once the intended rule is confirmed'))
def test_similar_skill_should_scale_its_own_prior():
    ds, kt = _setup([False], {'KC-A': 0.8, 'KC-SIM': 0.2})
    kt.calibrate_priors('S1')
    assert ds.get_priors('S1')['KC-SIM'] == pytest.approx(0.2 * 1.05)
