"""SQLite connection and idempotent schema initialisation (ST7 §3.1, §7).

The DDL is the verbatim schema of the Infra spec. ``init_schema`` is safe to
re-run: every statement uses ``CREATE TABLE IF NOT EXISTS``.
"""

from __future__ import annotations

import csv
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

# Verbatim DDL — ST7 §3.1. No migration mechanism: only add tables (IF NOT EXISTS).
SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS monthly_close (
    month      TEXT PRIMARY KEY,                 -- 'YYYY-MM' (mois civil clos)
    price      REAL NOT NULL,                    -- clôture mensuelle USD (IEEE-754 double)
    origin     TEXT NOT NULL CHECK (origin IN ('real','interpolated')),
    updated_at TEXT NOT NULL                     -- horodatage ISO 8601 UTC
);

CREATE TABLE IF NOT EXISTS daily_close (         -- mesure des krachs uniquement (SF9 §4.6)
    day   TEXT PRIMARY KEY,                      -- 'YYYY-MM-DD' (jour civil clos, UTC)
    price REAL NOT NULL                          -- clôture quotidienne USD
);

CREATE TABLE IF NOT EXISTS app_meta (            -- last_sync_date
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS forecast_params (     -- profil unique persisté (pas de multi-profil V1)
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def get_connection(db_path: Path | str) -> sqlite3.Connection:
    """Open a SQLite connection with row access by column name."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_schema(db_path: Path | str) -> None:
    """Create the schema if needed. Idempotent — safe to call on every launch."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_DDL)
        conn.commit()
    finally:
        conn.close()


class SeedResult(NamedTuple):
    """Rows changed by ``seed_from_csv``."""

    inserted: int
    corrected: int


def seed_from_csv(db_path: Path | str, csv_path: Path | str) -> SeedResult:
    """Apply the published seed ``csv_path`` (header ``month,price``).

    The published seed is authoritative: for each of its months, an absent row
    is inserted and a stored row that differs is replaced, even a ``real`` one.
    Identical rows are not written (``updated_at`` included) and months outside
    the CSV are never touched. The "``real`` is frozen" rule of the CoinGecko
    sync is unaffected — it lives in ``MonthlyCloseDAO.upsert_monthly_close``.
    All changes are applied in one transaction.
    """
    now = datetime.now(timezone.utc).isoformat()
    with open(csv_path, newline="") as f:
        seed = [(row["month"], float(row["price"])) for row in csv.DictReader(f)]

    inserted = corrected = 0
    conn = get_connection(db_path)
    try:
        with conn:
            for month, price in seed:
                inserted += conn.execute(
                    "INSERT OR IGNORE INTO monthly_close (month, price, origin, updated_at)"
                    " VALUES (?, ?, 'real', ?)",
                    (month, price, now),
                ).rowcount
                corrected += conn.execute(
                    "UPDATE monthly_close SET price = ?, origin = 'real', updated_at = ?"
                    " WHERE month = ? AND (price <> ? OR origin <> 'real')",
                    (price, now, month, price),
                ).rowcount
        return SeedResult(inserted, corrected)
    finally:
        conn.close()


def seed_cycle_extremes(db_path: Path | str, csv_path: Path | str) -> None:
    """Apply the published peaks and troughs (header ``day,price``); they overwrite stored days."""
    with open(csv_path, newline="") as f:
        rows = [(row["day"], float(row["price"])) for row in csv.DictReader(f)]
    conn = get_connection(db_path)
    try:
        with conn:
            conn.executemany(
                "INSERT INTO daily_close (day, price) VALUES (?, ?)"
                " ON CONFLICT(day) DO UPDATE SET price = excluded.price",
                rows,
            )
    finally:
        conn.close()
