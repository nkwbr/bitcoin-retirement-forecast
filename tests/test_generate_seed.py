"""Seed generator tests — the Coin Metrics API is always simulated, no network."""

from __future__ import annotations

import csv
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from scripts import generate_seed

SEED_CSV = Path(__file__).resolve().parent.parent / "data" / "seed_monthly_closes.csv"

# Closed months at this date: 2010-07, 2010-08, 2010-09.
NOW = datetime(2010, 10, 5, tzinfo=timezone.utc)


def _rows(start=date(2010, 7, 18), end=date(2010, 10, 4), skip=(), prices=None):
    """Daily API rows; the default price is the day's rank (1, 2, 3...)."""
    prices = prices or {}
    rows = []
    for i in range((end - start).days + 1):
        day = (start + timedelta(days=i)).isoformat()
        if day not in skip:
            rows.append({
                "asset": "btc",
                "time": f"{day}T00:00:00.000000000Z",
                "PriceUSD": prices.get(day, str(i + 1)),
            })
    return rows


class _FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self._status = status

    def raise_for_status(self):
        if self._status >= 400:
            raise requests.HTTPError(f"HTTP {self._status}")

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeApi:
    """Serves ``pages`` in order, chained by ``next_page_token``; records calls."""

    def __init__(self, *pages):
        self._pages = pages
        self.calls = []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params), "timeout": timeout})
        index = int(params.get("next_page_token", 0))
        payload = {"data": self._pages[index]}
        if index + 1 < len(self._pages):
            payload["next_page_token"] = str(index + 1)
        return _FakeResponse(payload)


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Run the script on a fake API; return ``(exit_code, out_path)``."""
    out = tmp_path / "seed.csv"

    def _run(api, now=NOW):
        monkeypatch.setattr(generate_seed.requests, "get", api)
        return generate_seed.main(out, now=now), out

    return _run


def _assert_failed_without_writing(result, capsys, expected):
    code, out = result
    assert code != 0
    assert not out.exists()
    assert list(out.parent.iterdir()) == []
    assert expected in capsys.readouterr().err


def test_close_is_the_last_calendar_day_and_current_month_is_excluded(run):
    api = _FakeApi(_rows(prices={"2010-08-31": "0.123456789012"}))
    code, out = run(api)

    assert code == 0
    # csv.writer line endings and .10g price format are part of the file format.
    assert out.read_bytes() == (
        b"month,price\r\n2010-07,14\r\n2010-08,0.123456789\r\n2010-09,75\r\n"
    )
    extremes = out.with_name(generate_seed.EXTREMES_NAME)
    assert set(out.parent.iterdir()) == {out, extremes}
    assert extremes.read_text().splitlines()[0] == "day,price"


def test_request_is_keyless_with_expected_params_and_timeout(run):
    api = _FakeApi(_rows())
    run(api)

    (call,) = api.calls
    assert call["url"] == "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
    assert call["params"]["assets"] == "btc"
    assert call["params"]["metrics"] == "PriceUSD"
    assert call["params"]["frequency"] == "1d"
    assert "api_key" not in call["params"]
    assert call["timeout"] is not None


def test_pagination_is_followed_to_the_end(run):
    rows = _rows()
    single_code, out = run(_FakeApi(rows))
    single = out.read_bytes()

    api = _FakeApi(rows[:20], rows[20:50], rows[50:])
    code, out = run(api)

    assert (single_code, code) == (0, 0)
    assert out.read_bytes() == single
    assert [c["params"].get("next_page_token") for c in api.calls] == [None, "1", "2"]


def test_looping_pagination_fails(run, capsys):
    def api(url, params=None, timeout=None):
        return _FakeResponse({"data": _rows(), "next_page_token": "same"})

    _assert_failed_without_writing(run(api), capsys, "looping")


def test_missing_last_closed_month_fails(run, capsys):
    api = _FakeApi(_rows(end=date(2010, 8, 31)))
    _assert_failed_without_writing(run(api), capsys, "missing closed month(s): 2010-09")


def test_incomplete_last_month_fails(run, capsys):
    api = _FakeApi(_rows(end=date(2010, 9, 23)))
    _assert_failed_without_writing(run(api), capsys, "missing last day of month: 2010-09-30")


def test_month_without_its_last_day_fails(run, capsys):
    api = _FakeApi(_rows(skip={"2010-08-31"}))
    _assert_failed_without_writing(run(api), capsys, "missing last day of month: 2010-08-31")


def test_null_price_on_last_day_fails(run, capsys):
    api = _FakeApi(_rows(prices={"2010-08-31": None}))
    _assert_failed_without_writing(run(api), capsys, "missing last day of month: 2010-08-31")


def test_gap_in_the_series_fails(run, capsys):
    august = {date(2010, 8, d).isoformat() for d in range(1, 32)}
    api = _FakeApi(_rows(skip=august))
    _assert_failed_without_writing(run(api), capsys, "missing closed month(s): 2010-08")


def test_truncated_history_fails(run, capsys):
    api = _FakeApi(_rows(start=date(2010, 8, 1)))
    _assert_failed_without_writing(run(api), capsys, "series starts in 2010-08")


@pytest.mark.parametrize("price", ["0", "-1", "nan", "inf", "abc"])
def test_invalid_close_fails(run, capsys, price):
    api = _FakeApi(_rows(prices={"2010-08-31": price}))
    _assert_failed_without_writing(run(api), capsys, "invalid price on 2010-08-31")


@pytest.mark.parametrize("response", [
    requests.ConnectionError("down"),
    _FakeResponse({}, status=500),
    _FakeResponse(ValueError("not json")),
    _FakeResponse({"error": "bad"}),
    _FakeResponse([]),
    _FakeResponse({"data": []}),
])
def test_api_failure_fails(run, capsys, response):
    def api(url, params=None, timeout=None):
        if isinstance(response, Exception):
            raise response
        return response

    _assert_failed_without_writing(run(api), capsys, "ERROR:")


def test_failure_on_a_later_page_fails(run, capsys):
    rows = _rows()

    def api(url, params=None, timeout=None):
        if "next_page_token" in params:
            return _FakeResponse({}, status=503)
        return _FakeResponse({"data": rows, "next_page_token": "1"})

    _assert_failed_without_writing(run(api), capsys, "request failed")


def test_missing_mid_month_day_only_warns_with_dates(run, capsys):
    code, out = run(_FakeApi(_rows(skip={"2010-08-10", "2010-09-02"})))
    err = capsys.readouterr().err

    assert code == 0
    assert out.exists()
    assert "WARNING: 2 missing mid-month day(s)" in err
    assert "2010-08-10, 2010-09-02" in err


def test_failure_leaves_an_existing_csv_untouched(run, tmp_path):
    (tmp_path / "seed.csv").write_bytes(b"previous")
    code, out = run(_FakeApi(_rows(skip={"2010-08-31"})))

    assert code != 0
    assert out.read_bytes() == b"previous"


def test_failed_replace_leaves_no_partial_or_temporary_file(run, tmp_path, monkeypatch):
    (tmp_path / "seed.csv").write_bytes(b"previous")

    def broken_replace(src, dst):
        raise OSError("disk error")

    monkeypatch.setattr(os, "replace", broken_replace)
    code, out = run(_FakeApi(_rows()))

    assert code != 0
    assert out.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [out]


def test_versioned_seed_holds_the_corrected_may_2026_close():
    with open(SEED_CSV, newline="") as f:
        closes = {row["month"]: row["price"] for row in csv.DictReader(f)}

    assert min(closes) == "2010-07"
    assert closes["2026-05"] == "73599.56074"


def test_cycle_extremes_keep_the_deepest_fall_and_the_running_peak():
    daily = {
        "2017-01-01": "50", "2017-12-16": "100", "2018-12-15": "20", "2020-12-31": "150",
        "2025-01-01": "90", "2025-10-06": "120", "2026-02-05": "60", "2027-01-01": "130",
    }
    assert generate_seed.derive_cycle_extremes(daily) == {
        "2017-12-16": 100.0, "2018-12-15": 20.0,
        "2025-10-06": 120.0, "2026-02-05": 60.0, "2027-01-01": 130.0,
    }
