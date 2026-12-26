"""Targeted May 2026 correction — temporary databases only."""

from __future__ import annotations

import logging

import pytest
import requests

import run
from config.app_config import AppConfig
from storage.db import correct_may_2026_close, get_connection, init_schema

OLD = "2026-06-01T00:00:00+00:00"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    init_schema(path)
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
        return [tuple(row) for row in rows]
    finally:
        conn.close()


@pytest.mark.parametrize("wrong", [76619.86661, 76619.8666090415])
def test_wrong_value_is_corrected_and_other_months_are_untouched(db_path, wrong):
    _insert(db_path, "2026-04", 76299.61613)
    _insert(db_path, "2026-05", wrong)
    # Same price on another month: the correction targets 2026-05 only.
    _insert(db_path, "2026-06", 76619.86661)

    assert correct_may_2026_close(db_path) is True

    april, may, june = _dump(db_path)
    assert april == ("2026-04", 76299.61613, "real", OLD)
    assert may[:3] == ("2026-05", 73599.56074, "real")
    assert may[3] != OLD
    assert june == ("2026-06", 76619.86661, "real", OLD)


@pytest.mark.parametrize("price", [73599.56074, 73731.48, 76619.80, 76619.90])
def test_any_other_value_is_left_intact(db_path, price):
    _insert(db_path, "2026-05", price)
    before = _dump(db_path)

    assert correct_may_2026_close(db_path) is False
    assert _dump(db_path) == before


def test_second_run_has_no_effect(db_path):
    _insert(db_path, "2026-05", 76619.86661)
    assert correct_may_2026_close(db_path) is True
    after_first = _dump(db_path)

    assert correct_may_2026_close(db_path) is False
    assert _dump(db_path) == after_first


def test_empty_database_is_a_no_op(db_path):
    assert correct_may_2026_close(db_path) is False
    assert _dump(db_path) == []


def test_launch_corrects_the_row_and_logs_only_once(db_path, monkeypatch, caplog):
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
    assert "Corrected the May 2026 monthly close" in caplog.text
    assert dict((row[0], row[1]) for row in _dump(db_path))["2026-05"] == 73599.56074

    caplog.clear()
    run.main()
    assert "Corrected the May 2026 monthly close" not in caplog.text
