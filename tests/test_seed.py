"""Published seed is authoritative at startup — temporary databases only."""

from __future__ import annotations

import logging

import pytest
import requests

import run
from config.app_config import AppConfig
from storage.dao import MonthlyCloseDAO
from storage.db import get_connection, init_schema, seed_from_csv

OLD = "2026-07-01T00:00:00+00:00"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    init_schema(path)
    return path


@pytest.fixture
def seed_csv(tmp_path):
    path = tmp_path / "seed.csv"
    path.write_bytes(
        b"month,price\r\n2026-04,76299.61613\r\n2026-05,73599.56074\r\n2026-06,58525.07536\r\n"
    )
    return path


def _insert(path, month, price, origin="real"):
    conn = get_connection(path)
    try:
        conn.execute("INSERT INTO monthly_close VALUES (?, ?, ?, ?)", (month, price, origin, OLD))
        conn.commit()
    finally:
        conn.close()


def _dump(path):
    conn = get_connection(path)
    try:
        rows = conn.execute("SELECT * FROM monthly_close ORDER BY month").fetchall()
        return {row["month"]: tuple(row)[1:] for row in rows}
    finally:
        conn.close()


def test_empty_database_is_filled(db_path, seed_csv):
    assert seed_from_csv(db_path, seed_csv) == (3, 0)
    assert {m: row[:2] for m, row in _dump(db_path).items()} == {
        "2026-04": (76299.61613, "real"),
        "2026-05": (73599.56074, "real"),
        "2026-06": (58525.07536, "real"),
    }


def test_wrong_real_row_from_the_old_sync_is_corrected(db_path, seed_csv):
    # January release case: June 2026 frozen with the close of 29 June.
    _insert(db_path, "2026-06", 60152.35872063589)

    assert seed_from_csv(db_path, seed_csv) == (2, 1)

    price, origin, updated_at = _dump(db_path)["2026-06"]
    assert (price, origin) == (58525.07536, "real")
    assert updated_at != OLD


def test_only_corrected_rows_get_a_new_updated_at(db_path, seed_csv):
    _insert(db_path, "2026-04", 76299.61613)
    _insert(db_path, "2026-05", 76619.86661)  # wrong close of the v1.0.0 seed
    _insert(db_path, "2026-06", 58525.07536)

    assert seed_from_csv(db_path, seed_csv) == (0, 1)

    rows = _dump(db_path)
    assert rows["2026-04"] == (76299.61613, "real", OLD)
    assert rows["2026-05"][:2] == (73599.56074, "real")
    assert rows["2026-05"][2] != OLD
    assert rows["2026-06"] == (58525.07536, "real", OLD)


def test_interpolated_row_becomes_real_even_at_the_same_price(db_path, seed_csv):
    _insert(db_path, "2026-05", 70000.0, "interpolated")
    _insert(db_path, "2026-06", 58525.07536, "interpolated")

    assert seed_from_csv(db_path, seed_csv) == (1, 2)
    rows = _dump(db_path)
    assert rows["2026-05"][:2] == (73599.56074, "real")
    assert rows["2026-06"][:2] == (58525.07536, "real")


def test_months_outside_the_csv_are_untouched(db_path, seed_csv):
    _insert(db_path, "2026-07", 64743.34)
    _insert(db_path, "2026-08", 70000.0, "interpolated")

    seed_from_csv(db_path, seed_csv)

    rows = _dump(db_path)
    assert rows["2026-07"] == (64743.34, "real", OLD)
    assert rows["2026-08"] == (70000.0, "interpolated", OLD)


def test_second_run_leaves_the_table_strictly_identical(db_path, seed_csv):
    _insert(db_path, "2026-05", 76619.86661)
    _insert(db_path, "2026-07", 64743.34)
    assert seed_from_csv(db_path, seed_csv) == (2, 1)
    after_first = _dump(db_path)

    assert seed_from_csv(db_path, seed_csv) == (0, 0)
    assert _dump(db_path) == after_first


def test_sync_still_cannot_overwrite_a_seeded_real_row(db_path, seed_csv):
    seed_from_csv(db_path, seed_csv)
    before = _dump(db_path)
    conn = get_connection(db_path)
    try:
        MonthlyCloseDAO(conn).upsert_monthly_close("2026-06", 1.0, "real", OLD)
    finally:
        conn.close()
    assert _dump(db_path) == before


def test_launch_logs_the_seed_only_when_something_changed(db_path, monkeypatch, caplog):
    """``run.main`` with the versioned CSV, no network and no real server."""

    class _FakeServer:
        def run(self):
            pass

    def no_network(*args, **kwargs):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(run.AppConfig, "load", lambda: AppConfig(db_path=db_path))
    monkeypatch.setattr(run, "create_server_with_fallback", lambda *a: (_FakeServer(), 8000))
    monkeypatch.setattr(run, "open_browser_when_ready", lambda url: None)
    monkeypatch.setattr("sync.client.requests.get", no_network)
    caplog.set_level(logging.INFO)
    _insert(db_path, "2026-05", 76619.86661)

    run.main()
    seed_logs = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Seed")]
    assert len(seed_logs) == 1
    assert seed_logs[0].endswith("monthly closes added, 1 corrected")
    assert _dump(db_path)["2026-05"][0] == 73599.56074
    after_first = _dump(db_path)

    caplog.clear()
    run.main()
    assert not [r for r in caplog.records if r.getMessage().startswith("Seed")]
    assert _dump(db_path) == after_first
