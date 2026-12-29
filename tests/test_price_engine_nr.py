"""TF1 — engine non-regression gate (Plan de tests v1.0 §2.1 MOT-NR-001..004).

Reproduces the fixed-point oracle ``moteur_pointfixe.json`` (K37:K83 / L37:L83 of
the pilot) at the plan §6 tolerances: prices rounded to the cent then exact
equality, doubled by a relative 1e-9 diagnostic guard; ARR relative ≤ 1e-9.

The pilot was built with BEAR_DISCOUNT = 0.60; the shipped value is now 0.30. The
oracle therefore runs with the pilot's discount: it guards the FORMULA, while
``test_shipped_discount`` guards the shipped calibration.
"""

import json
import math
from datetime import date
from pathlib import Path

from domain.constants import BearConstants
from domain.models import AggregationResult
from domain.price_engine import PriceEngine

_ORACLE = json.loads(
    (Path(__file__).parent / "fixtures" / "moteur_pointfixe.json").read_text()
)

_PILOT = BearConstants(BEAR_DISCOUNT=0.60)


def assert_usd_cent(computed: float, oracle: float):
    # Plan §6: round to cent + exact equality, doubled by a 1e-9 relative guard.
    assert round(computed, 2) == round(oracle, 2)
    assert abs(computed - oracle) / abs(oracle) <= 1e-9


def assert_rel(computed: float, oracle: float):
    # Plan §6: rates (ARR) — relative tolerance ≤ 1e-9.
    assert abs(computed - oracle) / abs(oracle) <= 1e-9


def _injection() -> AggregationResult:
    # anchor_year/anchor_price/mm_anchor are the only fields project() consumes;
    # diagnostic fields carry neutral, non-read values.
    inj = _ORACLE["injection"]
    return AggregationResult(
        anchor_year=inj["anchor_year"],
        anchor_price=float(inj["anchor_price"]),
        mm_anchor=inj["mm_anchor"],
        rolling_annual_avg=float(inj["anchor_price"]),
        arr_series=(),
        mm_window_start=date(2019, 1, 1),
        annual_history=(),
    )


def _series_by_year():
    result = PriceEngine(_PILOT).project(_injection())
    return {p.year: p for p in result.series}


def test_mot_nr_003_anchor():
    series = PriceEngine(_PILOT).project(_injection()).series
    anchor = series[0]
    assert anchor.year == 2025
    assert anchor.arr_theo is None
    assert anchor.nominal_price == 101700.0


def test_mot_nr_001_arr_theo():
    by_year = _series_by_year()
    count = 0
    for row in _ORACLE["oracle"]:
        assert_rel(by_year[row["year"]].arr_theo, row["arr_theo"])
        count += 1
    assert count == 47


def test_mot_nr_002_nominal_price():
    by_year = _series_by_year()
    count = 0
    for row in _ORACLE["oracle"]:
        assert_usd_cent(by_year[row["year"]].nominal_price, row["nominal_price"])
        count += 1
    assert count == 47


def test_mot_nr_004_sigmoid_diagnostics():
    engine = PriceEngine(_PILOT)
    assert engine.sigmoid_midpoint == 2040.5
    assert engine.sigmoid_k == math.log(19) / 14.5


def test_shipped_discount():
    # 2026 by hand: alpha = 5/6, base = blend of mm_anchor and the power law,
    # x 0.30, then the sigmoid towards 3%.
    base = 5 / 6 * _ORACLE["injection"]["mm_anchor"] + 1 / 6 * ((18 / 17) ** 5.7675 - 1)
    s = 1 / (1 + math.exp(math.log(19) / 14.5 * 14.5))
    expected = base * 0.30 * (1 - s) + 0.03 * s
    by_year = {p.year: p for p in PriceEngine().project(_injection()).series}
    assert_rel(by_year[2026].arr_theo, expected)
    # Lower than the pilot every year until both sit on the plateau.
    pilot = _series_by_year()
    assert all(by_year[y].nominal_price < pilot[y].nominal_price for y in range(2026, 2073))
