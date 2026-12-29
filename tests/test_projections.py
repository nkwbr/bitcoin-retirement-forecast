"""Selectable projections: anchoring, formulas, edge cases and HTTP selection."""

from __future__ import annotations

import datetime
import math

import pytest

from config.app_config import AppConfig
from domain.constants import PROJECTION_CONSTANTS, ProjectionConstants
from domain.errors import UnknownProjectionError
from domain.models import AggregationResult
from domain.price_engine import PriceEngine
from domain.projections import (
    DEFAULT_PROJECTION,
    PROJECTIONS,
    btc_supply,
    gold_share_price,
    project,
)
from storage.db import init_schema, seed_from_csv
from web.app import PROJECT_ROOT, create_app

IDS = [p.id for p in PROJECTIONS]


def _agg(price: float = 73000.0, year: int = 2026) -> AggregationResult:
    return AggregationResult(
        anchor_year=year, anchor_price=price, mm_anchor=0.38, rolling_annual_avg=price,
        arr_series=(), mm_window_start=datetime.date(2023, 12, 1), annual_history=(),
    )


def _prices(projection: str, agg: AggregationResult, inflation: float = 0.05) -> dict[int, float]:
    return {p.year: p.nominal_price for p in project(projection, agg, inflation).series}


def _share(price: float, year: int) -> float:
    c = PROJECTION_CONSTANTS
    gold = c.GOLD_MARKET_VALUE * (1 + c.GOLD_GROWTH) ** (year - c.REFERENCE_YEAR)
    return price * btc_supply(year) / gold


def test_projection_constants():
    c = ProjectionConstants()
    assert (c.REFERENCE_YEAR, c.GOLD_MARKET_VALUE, c.GOLD_GROWTH) == (2026, 26.32e12, 0.03)
    assert (c.GOLD_SHARE_CAP, c.GOLD_SHARE_REACHED, c.GOLD_SHARE_CAP_YEAR) == (0.10, 0.95, 2050)
    assert c.VANECK_BEAR_GROWTH == 0.02


def test_registry():
    assert IDS == ["power_law", "gold_share", "vaneck_bear", "real_stagnation",
                   "average"]
    assert DEFAULT_PROJECTION == "power_law"


@pytest.mark.parametrize("projection", IDS)
@pytest.mark.parametrize("agg", [_agg(), _agg(price=95000.0, year=2027)])
def test_every_projection_starts_from_the_monthly_anchor(projection, agg):
    result = project(projection, agg, 0.05)
    first = result.series[0]
    assert (first.year, first.arr_theo, first.nominal_price) == (
        agg.anchor_year, None, agg.anchor_price)
    assert [p.year for p in result.series] == list(range(agg.anchor_year, 2073))
    for prev, cur in zip(result.series, result.series[1:]):
        assert math.isclose(cur.nominal_price, prev.nominal_price * (1 + cur.arr_theo),
                            rel_tol=1e-12)


def test_power_law_is_the_untouched_engine():
    assert project("power_law", _agg(), 0.05) == PriceEngine().project(_agg())


def test_constant_growth_projections():
    assert math.isclose(_prices("vaneck_bear", _agg())[2050], 73000 * 1.02**24)
    stagnation = _prices("real_stagnation", _agg(), inflation=0.05)
    assert math.isclose(stagnation[2050] / 1.05**24, 73000)


def test_average_is_the_geometric_mean_of_the_four_others():
    others = [_prices(i, _agg()) for i in IDS if i != "average"]
    assert len(others) == 4
    average = _prices("average", _agg())
    for year in range(2027, 2073):
        expected = math.prod(prices[year] for prices in others) ** 0.25
        assert math.isclose(average[year], expected, rel_tol=1e-9)


def test_btc_supply_follows_the_halvings():
    assert math.isclose(btc_supply(2026), 20_127_540.6, abs_tol=1)
    supplies = [btc_supply(y) for y in range(2024, 2073)]
    assert supplies == sorted(supplies)
    assert 20_900_000 < supplies[-1] < 21_000_000


def test_gold_share_starts_at_anchor_and_reaches_95_percent_of_cap():
    assert math.isclose(gold_share_price(2026, 2026, 73000.0), 73000.0)
    prices = _prices("gold_share", _agg())
    assert math.isclose(_share(prices[2050], 2050), 0.095, rel_tol=1e-9)
    assert all(_share(price, year) < 0.10 for year, price in prices.items())


@pytest.mark.parametrize("price", [125_000.0, 200_000.0])
def test_gold_share_already_near_or_above_cap_stays_constant(price):
    start = _share(price, 2026)
    assert start >= 0.095
    for year, nominal in _prices("gold_share", _agg(price)).items():
        assert math.isclose(_share(nominal, year), start, rel_tol=1e-9)


def test_gold_share_after_cap_year_stays_constant():
    prices = _prices("gold_share", _agg(73000.0, year=2050))
    assert len(prices) == 23
    for year, nominal in prices.items():
        assert math.isclose(_share(nominal, year), _share(73000.0, 2050), rel_tol=1e-9)


@pytest.mark.parametrize("rate, accepted", [
    (-0.99999999, False), (-0.9999, True), (10.0, True), (10.1, False),
])
def test_extreme_inflation_is_refused_or_computable(client, rate, accepted):
    body = {"initial_stack": 1, "monthly_expenses": 1000, "inflation_rate": rate,
            "spending_growth_rate": 0, "btc_spending_start_year": 2035}
    assert client.post("/api/params", json=body).status_code == (200 if accepted else 422)
    if accepted:
        for projection in IDS:
            assert client.get(f"/api/forecast?projection={projection}").status_code == 200


def test_unknown_projection():
    with pytest.raises(UnknownProjectionError):
        project("rainbow", _agg(), 0.05)


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "forecast.db"
    init_schema(db_path)
    seed_from_csv(db_path, PROJECT_ROOT / "data" / "seed_monthly_closes.csv")
    return create_app(AppConfig(db_path=db_path)).test_client()


def test_http_selection(client):
    default = client.get("/api/forecast").get_json()
    assert default["params"]["projection"] == "power_law"
    assert [p["id"] for p in default["projections"]] == IDS
    for projection in IDS:
        body = client.get(f"/api/forecast?projection={projection}").get_json()
        assert body["params"]["projection"] == projection
        assert body["params"]["anchor_year"] == default["params"]["anchor_year"]
        same = body["series"] == default["series"]
        assert same is (projection == "power_law")


def test_http_unknown_projection_is_a_400(client):
    resp = client.get("/api/forecast?projection=rainbow")
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "UNKNOWN_PROJECTION"
