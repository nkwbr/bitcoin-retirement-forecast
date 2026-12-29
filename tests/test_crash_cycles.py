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
from domain.models import MonthlyClose, PriceEngineResult, ProjectedYear
from domain.projections import PROJECTIONS
from storage.db import init_schema, seed_from_csv
from web.app import PROJECT_ROOT, create_app

SEED = PROJECT_ROOT / "data" / "seed_monthly_closes.csv"


def _close(month: str, price: float) -> MonthlyClose:
    return MonthlyClose(datetime.date(int(month[:4]), int(month[5:]), 1), price, "real")


def _seed() -> list[MonthlyClose]:
    with SEED.open() as f:
        return [_close(r["month"], float(r["price"])) for r in csv.DictReader(f)]


def _flat(first: int = 2026, last: int = 2040, price: float = 100.0) -> PriceEngineResult:
    points = tuple(ProjectedYear(y, None if y == first else 0.0, price)
                   for y in range(first, last + 1))
    return PriceEngineResult(first, price, points)


def test_measured_drawdowns_from_the_seed():
    history = cycle_drawdowns(_seed())
    assert [h.start_year for h in history] == [2009, 2013, 2017, 2021, 2025]
    assert [round(h.drawdown, 3) for h in history[:4]] == [0.817, 0.806, 0.755, 0.731]
    assert [h.complete for h in history] == [True, True, True, True, False]
    assert [h.trough for h in history[:4]] == ["2011-11", "2015-01", "2019-01", "2022-12"]


def test_window_completes_with_its_last_december():
    closes = [_close("2021-01", 100.0), _close("2024-11", 50.0)]
    assert not cycle_drawdowns(closes)[0].complete
    assert cycle_drawdowns(closes + [_close("2024-12", 60.0)])[0].complete


def test_window_without_its_start_is_not_complete():
    history = cycle_drawdowns([c for c in _seed() if c.month.year >= 2020])
    assert [h.complete for h in history] == [False, True, False]
    late = cycle_drawdowns([c for c in _seed() if c.month.year >= 2012])
    assert not late[0].complete   # 2009-2012 is only accepted when prices start by 2010


def test_extrapolation_is_every_four_years_and_shallower_each_time():
    projected = crash_outlook(_seed(), 2026, 2072).projected
    assert [c.year for c in projected] == list(range(2030, 2071, 4))
    depths = [c.drawdown for c in projected]
    assert depths == sorted(depths, reverse=True)
    assert math.isclose(depths[0], 0.675, abs_tol=0.001)
    # Log-linear: constant ratio from one cycle to the next.
    assert math.isclose(depths[1] / depths[0], depths[-1] / depths[-2], rel_tol=1e-9)


def test_running_cycle_does_not_change_the_extrapolation():
    crashed = _seed() + [_close("2026-06", 10_000.0)]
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
        crash_outlook([c for c in _seed() if c.month.year >= 2021], 2026, 2072)


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "forecast.db"
    init_schema(db_path)
    seed_from_csv(db_path, SEED)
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
    csv_path = tmp_path / "short.csv"
    rows = SEED.read_text().splitlines()
    csv_path.write_text("\n".join([rows[0]] + [r for r in rows[1:] if "2020-" <= r.split(",")[0]]) + "\n")
    db_path = tmp_path / "forecast.db"
    init_schema(db_path)
    seed_from_csv(db_path, csv_path)
    client = create_app(AppConfig(db_path=db_path)).test_client()
    plain = client.get("/api/forecast")
    assert plain.status_code == 200 and plain.get_json()["crash_outlook"] is None
    refused = client.get("/api/forecast?crash=1")
    assert refused.status_code == 503
    assert refused.get_json()["error"] == "INSUFFICIENT_CRASH_HISTORY"
