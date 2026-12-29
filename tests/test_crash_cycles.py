"""4-year crash cycles: measured drawdowns, extrapolation, effect on any projection."""

from __future__ import annotations

import csv
import datetime
import math

import pytest

from config.app_config import AppConfig
from domain.crash_cycles import (
    ProjectedCrash,
    apply_crashes,
    crash_outlook,
    cycle_drawdowns,
)
from domain.errors import InsufficientCrashHistoryError
from domain.models import DailyClose, MonthlyClose, PriceEngineResult, ProjectedYear
from domain.aggregation import Aggregator
from domain.projections import PROJECTIONS, project
from storage.dao import DailyCloseDAO
from storage.db import get_connection, init_schema, seed_cycle_extremes, seed_from_csv
from web.app import PROJECT_ROOT, create_app

SEED = PROJECT_ROOT / "data" / "seed_monthly_closes.csv"
EXTREMES = PROJECT_ROOT / "data" / "seed_cycle_extremes.csv"


def _close(day: str, price: float) -> DailyClose:
    return DailyClose(datetime.date.fromisoformat(day), price)


def _seed() -> list[DailyClose]:
    with EXTREMES.open() as f:
        return [_close(r["day"], float(r["price"])) for r in csv.DictReader(f)]


def _monthly() -> list[MonthlyClose]:
    with SEED.open() as f:
        return [MonthlyClose(datetime.date.fromisoformat(r["month"][:7] + "-01"), float(r["price"]), "real")
                for r in csv.DictReader(f)]


def _outlook(daily=None, anchor_year=2026):
    return crash_outlook(daily or _seed(), _monthly(), anchor_year, 2072)


def _flat(first: int = 2026, last: int = 2040, price: float = 100.0) -> PriceEngineResult:
    points = tuple(ProjectedYear(y, None if y == first else 0.0, price)
                   for y in range(first, last + 1))
    return PriceEngineResult(first, price, points)


def test_measured_drawdowns_from_the_seed():
    history = cycle_drawdowns(_seed())
    assert [h.start_year for h in history] == [2009, 2013, 2017, 2021, 2025]
    assert [round(h.drawdown, 3) for h in history[:4]] == [0.927, 0.845, 0.838, 0.767]
    assert [h.complete for h in history] == [True, True, True, True, False]
    assert [h.trough for h in history[:4]] == ["2011-11-18", "2015-01-14", "2018-12-15", "2022-11-09"]


def test_falls_below_the_average_of_the_12_months_before():
    history = cycle_drawdowns(_seed(), _monthly())
    assert [round(h.below_average, 3) for h in history[:4]] == [0.586, 0.649, 0.602, 0.531]
    assert history[3].trough_price == 15758.29128


def test_average_needs_the_12_months_before_the_trough():
    closes = [_close("2022-01-10", 100.0), _close("2023-01-15", 40.0)]
    months = [MonthlyClose(datetime.date(2022, m, 1), 80.0, "real") for m in range(1, 13)]
    assert cycle_drawdowns(closes, months)[0].below_average == 0.5
    assert cycle_drawdowns(closes, months[1:])[0].below_average is None


def test_cycle_without_average_is_left_out_of_the_fit():
    months = [m for m in _monthly() if m.month.year >= 2012]   # 2011 trough not measurable
    history = [h for h in cycle_drawdowns(_seed(), months) if h.below_average is not None]
    assert [h.start_year for h in history] == [2013, 2017, 2021, 2025]
    assert crash_outlook(_seed(), months, 2026, 2072).projected != _outlook().projected


def test_window_completes_with_its_last_december():
    closes = [_close("2021-01-01", 100.0), _close("2024-12-30", 50.0)]
    assert not cycle_drawdowns(closes)[0].complete
    assert cycle_drawdowns(closes + [_close("2024-12-31", 60.0)])[0].complete


def test_extrapolation_is_every_four_years_and_shallower_each_time():
    projected = _outlook().projected
    assert [c.year for c in projected] == list(range(2030, 2071, 4))
    depths = [c.drawdown for c in projected]
    assert depths == sorted(depths, reverse=True)
    assert math.isclose(depths[0], 0.688, abs_tol=0.001)
    below = [c.below_average for c in projected]
    assert below == sorted(below, reverse=True)
    assert [round(b, 3) for b in (below[0], below[1], below[2], below[-1])] == [0.518, 0.498, 0.48, 0.355]
    # Log-linear: constant ratio from one cycle to the next.
    assert math.isclose(depths[1] / depths[0], depths[-1] / depths[-2], rel_tol=1e-9)


def test_running_cycle_does_not_change_the_extrapolation():
    crashed = _seed() + [_close("2026-06-01", 10_000.0)]
    assert _outlook(crashed).projected == _outlook().projected
    assert _outlook(crashed).floor == 10_000.0   # but its trough is the floor


def test_crash_of_the_anchor_year_is_not_applied_again():
    assert _outlook(anchor_year=2029).projected[0].year == 2030
    assert _outlook(anchor_year=2030).projected[0].year == 2034


def test_crash_then_recovery_to_the_trend():
    result = apply_crashes(_flat(), [ProjectedCrash(2030, 0.7, 0.488)])
    price = {p.year: p.nominal_price for p in result.series}
    assert price[2029] == 100.0
    assert math.isclose(price[2030], 51.2)
    assert math.isclose(price[2031], 64.0)
    assert math.isclose(price[2032], 80.0)
    assert price[2033] == 100.0
    for prev, cur in zip(result.series, result.series[1:]):
        assert math.isclose(cur.nominal_price, prev.nominal_price * (1 + cur.arr_theo))


def test_trough_never_goes_under_the_previous_one():
    crashes = [ProjectedCrash(2030, 0.7, 0.5), ProjectedCrash(2034, 0.7, 0.6)]
    price = {p.year: p.nominal_price for p in apply_crashes(_flat(), crashes, 27.0).series}
    assert math.isclose(price[2030], 50.0)
    assert math.isclose(price[2034], 50.0)   # 40 without the floor set in 2030
    price = {p.year: p.nominal_price for p in apply_crashes(_flat(), crashes, 72.9).series}
    assert [round(price[y], 6) for y in range(2030, 2034)] == [72.9, 81.0, 90.0, 100.0]


def test_no_crash_when_the_trend_is_under_the_floor():
    result = apply_crashes(_flat(), [ProjectedCrash(2030, 0.7, 0.5)], 150.0)
    assert [p.nominal_price for p in result.series] == [100.0] * 15


@pytest.mark.parametrize("day, price, floor", [
    ("2029-07-01", 90_000.0, 43_018.0),    # dip before the trough year
    ("2030-01-20", 140_000.0, 43_018.0),   # trough year, but above the average
    ("2030-11-20", 60_000.0, 60_000.0),    # an actual trough
])
def test_a_mere_dip_is_not_a_floor(day, price, floor):
    daily = _seed() + [_close("2026-12-05", 43_018.0), _close("2029-01-01", 150_000.0),
                       _close(day, price), _close("2030-12-31", 148_000.0)]
    months = _monthly() + [MonthlyClose(datetime.date(y, m, 1), 100_000.0, "real")
                           for y in (2028, 2029, 2030) for m in range(1, 13)]
    assert crash_outlook(daily, months, 2030, 2072).floor == floor


def test_2030_lows_with_5_percent_inflation():
    months = _monthly() + [
        MonthlyClose(datetime.date(2026, m, 1), p, "real")
        for m, p in ((6, 60152.36), (7, 64743.34), (8, 77658.23), (9, 83640.10),
                     (10, 77275.05), (11, 59962.54))]
    agg = Aggregator().aggregate(months)
    outlook = crash_outlook(_seed() + [_close("2026-12-05", 43_018.0)], months, 2026, 2072)
    lows = {}
    for p in PROJECTIONS:
        result = apply_crashes(project(p.id, agg, 0.05), outlook.projected, outlook.floor)
        price = {y.year: y.nominal_price for y in result.series}
        troughs = [price[c.year] for c in outlook.projected]
        lowest = [43_018.0] + troughs
        assert all(b >= a * (1 - 1e-12) for a, b in zip(lowest, lowest[1:]))
        lows[p.id] = round(troughs[0] / 1000, 1)
    assert lows == {"power_law": 51.6, "gold_share": 46.2, "vaneck_bear": 43.0,
                    "real_stagnation": 43.0, "average": 44.4}


def test_two_completed_cycles_are_required():
    with pytest.raises(InsufficientCrashHistoryError):
        _outlook([c for c in _seed() if c.day.year >= 2021])


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "forecast.db"
    init_schema(db_path)
    seed_from_csv(db_path, SEED)
    seed_cycle_extremes(db_path, EXTREMES)
    conn = get_connection(db_path)
    DailyCloseDAO(conn).add_missing({"2026-12-05": 43_018.0})
    conn.close()
    return create_app(AppConfig(db_path=db_path)).test_client()


@pytest.mark.parametrize("projection", [p.id for p in PROJECTIONS])
def test_http_option_on_every_projection(client, projection):
    base = client.get(f"/api/forecast?projection={projection}").get_json()
    crash = client.get(f"/api/forecast?projection={projection}&crash=1").get_json()
    assert base["params"]["crash_cycles"] is False
    assert base["crash_outlook"] == crash["crash_outlook"]
    assert crash["params"]["crash_cycles"] is True
    depth = {c["year"]: c["below_average"] for c in crash["crash_outlook"]["projected"]}
    low = crash["crash_outlook"]["floor"]
    assert low == 43_018.0
    before = {p["year"]: p["nominal_price"] for p in base["series"]}
    after = {p["year"]: p["nominal_price"] for p in crash["series"]}
    for year in before:
        assert after[year] <= before[year] * (1 + 1e-12)
        if year in depth:
            expected = min(before[year], max(before[year] * (1 - depth[year]), low))
            assert math.isclose(after[year], expected)
            assert after[year] >= low * (1 - 1e-12)   # every trend stays above the last low here
            low = after[year]
        elif year <= 2029:
            assert math.isclose(after[year], before[year])


def test_http_short_crash_history(tmp_path):
    db_path = tmp_path / "forecast.db"
    init_schema(db_path)
    seed_from_csv(db_path, SEED)   # monthly closes only: no cycle can be measured
    client = create_app(AppConfig(db_path=db_path)).test_client()
    plain = client.get("/api/forecast")
    assert plain.status_code == 200 and plain.get_json()["crash_outlook"] is None
    refused = client.get("/api/forecast?crash=1")
    assert refused.status_code == 503
    assert refused.get_json()["error"] == "INSUFFICIENT_CRASH_HISTORY"


def test_published_extremes_overwrite_synced_days(tmp_path):
    db_path = tmp_path / "forecast.db"
    init_schema(db_path)
    conn = get_connection(db_path)
    DailyCloseDAO(conn).add_missing({"2025-10-06": 1.0, "2026-12-05": 43_018.0})
    seed_cycle_extremes(db_path, EXTREMES)
    stored = {c.day.isoformat(): c.price for c in DailyCloseDAO(conn).get_daily_closes()}
    conn.close()
    assert stored["2025-10-06"] == 124824.4537 and stored["2026-12-05"] == 43_018.0
    assert len(stored) == 11


def test_projected_depth_is_capped():
    # A cycle much deeper than the previous one reverses the slope.
    closes = [_close("2017-01-01", 100.0), _close("2018-01-01", 80.0),
              _close("2021-01-01", 100.0), _close("2022-01-01", 10.0), _close("2024-12-31", 50.0)]
    months = [MonthlyClose(datetime.date(y, m, 1), 90.0, "real") for y in (2017, 2021) for m in range(1, 13)]
    projected = crash_outlook(closes, months, 2026, 2072).projected
    assert {(c.drawdown, c.below_average) for c in projected} == {(0.95, 0.95)}


def test_launch_stores_published_and_synced_daily_closes(tmp_path, monkeypatch):
    import run

    day_ms = 86_400_000
    end = 1_796_515_200_000   # 2026-12-06 00:00 UTC: close of December 5
    prices = [[end - i * day_ms, 60_000.0 if i else 43_018.0] for i in range(364, -1, -1)]
    config = AppConfig(db_path=tmp_path / "forecast.db")
    monkeypatch.setattr(run.AppConfig, "load", lambda: config)
    monkeypatch.setattr("sync.client.CoinGeckoClient.fetch_market_chart",
                        lambda self, days: {"prices": prices})
    monkeypatch.setattr("sync.validator.ResponseValidator.validate", lambda self, payload, now: ())
    server = type("Server", (), {"run": lambda self: None})()
    monkeypatch.setattr(run, "create_server_with_fallback", lambda *a: (server, 8000))
    monkeypatch.setattr(run, "open_browser_when_ready", lambda url: None)
    run.main()

    conn = get_connection(config.db_path)
    history = cycle_drawdowns(DailyCloseDAO(conn).get_daily_closes())
    conn.close()
    assert [round(h.drawdown, 3) for h in history] == [0.927, 0.845, 0.838, 0.767, 0.655]
    assert history[-1].trough == "2026-12-05" and not history[-1].complete
