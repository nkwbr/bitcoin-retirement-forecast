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
from domain.models import DailyClose, PriceEngineResult, ProjectedYear
from domain.projections import PROJECTIONS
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


def test_window_completes_with_its_last_december():
    closes = [_close("2021-01-01", 100.0), _close("2024-12-30", 50.0)]
    assert not cycle_drawdowns(closes)[0].complete
    assert cycle_drawdowns(closes + [_close("2024-12-31", 60.0)])[0].complete


def test_extrapolation_is_every_four_years_and_shallower_each_time():
    projected = crash_outlook(_seed(), 2026, 2072).projected
    assert [c.year for c in projected] == list(range(2030, 2071, 4))
    depths = [c.drawdown for c in projected]
    assert depths == sorted(depths, reverse=True)
    assert math.isclose(depths[0], 0.688, abs_tol=0.001)
    # Log-linear: constant ratio from one cycle to the next.
    assert math.isclose(depths[1] / depths[0], depths[-1] / depths[-2], rel_tol=1e-9)


def test_running_cycle_does_not_change_the_extrapolation():
    crashed = _seed() + [_close("2026-06-01", 10_000.0)]
    assert (crash_outlook(crashed, 2026, 2072).projected
            == crash_outlook(_seed(), 2026, 2072).projected)


def test_crash_of_the_anchor_year_is_not_applied_again():
    assert crash_outlook(_seed(), 2029, 2072).projected[0].year == 2030
    assert crash_outlook(_seed(), 2030, 2072).projected[0].year == 2034


def test_crash_then_recovery_to_the_trend():
    result = apply_crashes(_flat(), [ProjectedCrash(2030, 0.488)])
    price = {p.year: p.nominal_price for p in result.series}
    assert price[2029] == 100.0
    assert math.isclose(price[2030], 51.2)
    assert math.isclose(price[2031], 64.0)
    assert math.isclose(price[2032], 80.0)
    assert price[2033] == 100.0
    for prev, cur in zip(result.series, result.series[1:]):
        assert math.isclose(cur.nominal_price, prev.nominal_price * (1 + cur.arr_theo))


def test_two_completed_cycles_are_required():
    with pytest.raises(InsufficientCrashHistoryError):
        crash_outlook([c for c in _seed() if c.day.year >= 2021], 2026, 2072)


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "forecast.db"
    init_schema(db_path)
    seed_from_csv(db_path, SEED)
    seed_cycle_extremes(db_path, EXTREMES)
    return create_app(AppConfig(db_path=db_path)).test_client()


@pytest.mark.parametrize("projection", [p.id for p in PROJECTIONS])
def test_http_option_on_every_projection(client, projection):
    base = client.get(f"/api/forecast?projection={projection}").get_json()
    crash = client.get(f"/api/forecast?projection={projection}&crash=1").get_json()
    assert base["params"]["crash_cycles"] is False
    assert base["crash_outlook"] == crash["crash_outlook"]
    assert crash["params"]["crash_cycles"] is True
    depth = {c["year"]: c["drawdown"] for c in crash["crash_outlook"]["projected"]}
    before = {p["year"]: p["nominal_price"] for p in base["series"]}
    after = {p["year"]: p["nominal_price"] for p in crash["series"]}
    for year in before:
        assert after[year] <= before[year] * (1 + 1e-12)
        if year in depth:
            assert math.isclose(after[year], before[year] * (1 - depth[year]))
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
    assert {c.drawdown for c in crash_outlook(closes, 2026, 2072).projected} == {0.95}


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
