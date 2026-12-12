"""
models/burden_state.py: the state layer over the burden engine.

The inputs below are small made-up numbers chosen so the answers can be worked out by hand. They test
the arithmetic, the plausibility bound and the sensitivity ranking, not India.
"""

from __future__ import annotations

import pytest

from models import burden_engine as B
from models import burden_state as S

F = B.Dist("fixed", 0)


def fixed(x):
    return B.Dist("fixed", x)


def state(name="S", conc=None, intake=None, hbsag=0.03, pop=1_000_000, total=None,
          potency=B.AFLATOXIN_B1_JECFA_1998):
    return S.StateInputs(
        state=name, population=pop,
        foods=[("maize", "aflatoxin_b1", conc or fixed(10.0), intake or fixed(100.0))],
        body_weight_kg=fixed(60.0), hbsag_prevalence=fixed(hbsag),
        total_liver_cancer_cases=total, potency=potency)


def test_state_estimate_matches_hand_calculation():
    # exposure = 10 ng/g x 100 g / 60 kg = 16.667; incidence = e x (0.3 x 0.03 + 0.01 x 0.97)
    e = 10 * 100 / 60
    incidence = e * (0.3 * 0.03 + 0.01 * 0.97)
    r = S.state_burden([state()], draws=50)[0]
    assert r["status"] == "estimated"
    assert r["exposure_median_ng_per_kg_bw_day"] == pytest.approx(e)
    assert r["incidence_median_per_100k"] == pytest.approx(incidence)
    assert r["cases_median"] == pytest.approx(incidence * 1_000_000 / 100_000)
    assert r["margin_of_exposure_median"] == pytest.approx(400 / e)
    assert r["moe_concern"] is True                      # 24 is far below 10,000


def test_more_hepatitis_b_means_more_cases():
    low, high = S.state_burden([state(hbsag=0.01), state(hbsag=0.10)], draws=50)
    assert high["cases_median"] > low["cases_median"]


def test_state_without_inputs_is_skipped_not_guessed():
    empty = S.StateInputs("Empty", 1e6, [], fixed(60.0), fixed(0.03))
    r = S.state_burden([empty])[0]
    assert r["status"] == "skipped" and "cases_median" not in r


def test_results_are_reproducible_for_a_seed():
    s = state(conc=B.Dist("lognormal", 5.0, 3.0))
    a = S.state_burden([s], draws=300, seed=1)[0]["cases_median"]
    b = S.state_burden([s], draws=300, seed=1)[0]["cases_median"]
    assert a == b


@pytest.mark.parametrize("median, p97, total, status", [
    (10, 20, 100, "ok"),
    (60, 140, 100, "upper_exceeds"),
    (150, 200, 100, "median_exceeds"),
])
def test_plausibility_bound(median, p97, total, status):
    p = S.plausibility(median, p97, total)
    assert p["status"] == status
    assert p["attributable_fraction"] == pytest.approx(median / total)


def test_plausibility_without_a_total_says_the_bound_was_not_checked():
    assert S.plausibility(10, 20, None)["status"] == "no_bound"


def test_plausibility_rejects_a_nonpositive_total():
    with pytest.raises(ValueError):
        S.plausibility(1, 2, 0)


def test_implausible_state_is_flagged_end_to_end():
    r = S.state_burden([state(total=1.0)], draws=50)[0]          # about 3 cases against a total of 1
    assert r["plausibility"]["status"] == "median_exceeds"


def test_consistency_against_published_range_and_global_total():
    ok = S.consistency(5_000, 1_000, 20_000, global_total=13_996)
    assert ok["inside_published_range"] and ok["below_global_total"]
    assert ok["share_of_global"] == pytest.approx(5_000 / 13_996)
    assert not S.consistency(50_000, 1_000, 20_000)["inside_published_range"]
    with pytest.raises(ValueError):
        S.consistency(1, 5, 2)


@pytest.mark.parametrize("d", [
    B.Dist("uniform", 2.0, 6.0),
    B.Dist("lognormal", 5.0, 4.0),
    B.Dist("triangular", 0.02, 0.05, 0.03),
])
def test_narrow_keeps_the_centre_and_shrinks_the_spread(d):
    n = S.narrow(d, 0.5)
    import random
    rng = random.Random(0)
    spread = lambda x: max(x.draw(rng) for _ in range(2000)) - min(x.draw(rng) for _ in range(2000))
    assert spread(n) < spread(d)


def test_narrow_leaves_fixed_values_alone_and_rejects_bad_factors():
    assert S.narrow(fixed(3.0)) == fixed(3.0)
    with pytest.raises(ValueError):
        S.narrow(fixed(3.0), 0)


def test_sensitivity_ranks_the_uncertain_input_first():
    s = state(conc=B.Dist("lognormal", 5.0, 4.0))              # only concentration varies
    rows = S.sensitivity(s, draws=800)
    assert rows[0]["input"] == "concentration"
    assert rows[0]["width_reduction"] > 0.2
    assert all(r["width_reduction"] == pytest.approx(0.0) for r in rows[1:])


def test_sensitivity_sees_potency_uncertainty_when_the_potency_has_a_range():
    s = state(potency=B.AFLATOXIN_B1_JECFA_2016, hbsag=0.03)    # only potency varies
    rows = {r["input"]: r["width_reduction"] for r in S.sensitivity(s, draws=800)}
    assert rows["potency"] > 0.2 and rows["concentration"] == pytest.approx(0.0)
