"""Generate data/seed_monthly_closes.csv and data/seed_cycle_extremes.csv from the Coin Metrics Community API.

Monthly close = ``PriceUSD`` dated the last calendar day (UTC) of a CLOSED
month. Cycle extremes = peak and trough of the deepest fall of each 4-year window,
plus the highest close of the running window. Every check runs before the output file is touched: on any failure the
script exits with a non-zero code and leaves the existing monthly CSV untouched.

Source: Coin Metrics Community Data (keyless, CC BY-NC 4.0).
Usage: python scripts/generate_seed.py [output_path]
"""

from __future__ import annotations

import calendar
import csv
import math
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

API_URL = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
OUT = "data/seed_monthly_closes.csv"
EXTREMES_NAME = "seed_cycle_extremes.csv"   # written next to the monthly seed
CYCLE_START_REF, CYCLE_YEARS = 2009, 4      # windows 2009-2012, 2013-2016, ...

TIMEOUT = (5, 30)  # (connect, read) — requests has no default timeout
PAGE_SIZE = 10_000
FIRST_MONTH = "2010-07"  # first month of the Coin Metrics BTC price history


class SeedError(Exception):
    """The seed cannot be generated safely; nothing must be written."""


def fetch_daily_prices() -> dict[str, str | None]:
    """Return every daily ``{'YYYY-MM-DD': raw PriceUSD}``, following pagination."""
    params = {
        "assets": "btc",
        "metrics": "PriceUSD",
        "frequency": "1d",
        "paging_from": "start",  # the API pages from the end by default
        "page_size": PAGE_SIZE,
    }
    daily: dict[str, str | None] = {}
    seen_tokens: set[str] = set()
    while True:
        try:
            response = requests.get(API_URL, params=params, timeout=TIMEOUT)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise SeedError(f"Coin Metrics API request failed: {exc}") from exc

        try:
            for row in payload["data"]:
                day = date.fromisoformat(row["time"][:10]).isoformat()
                daily[day] = row.get("PriceUSD")
            token = payload.get("next_page_token")
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise SeedError(f"unexpected Coin Metrics API response: {exc!r}") from exc

        if not token:
            return daily
        if token in seen_tokens:
            raise SeedError("Coin Metrics API pagination is looping")
        seen_tokens.add(token)
        params = {**params, "next_page_token": token}


def _closed_months(now: datetime) -> list[str]:
    """Return every month from ``FIRST_MONTH`` to the last closed month (UTC)."""
    year, month = (int(part) for part in FIRST_MONTH.split("-"))
    months = []
    while (year, month) < (now.year, now.month):
        months.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _last_day(month: str) -> str:
    year, month_num = (int(part) for part in month.split("-"))
    return f"{month}-{calendar.monthrange(year, month_num)[1]:02d}"


def _parse_price(day: str, raw: str) -> float:
    try:
        price = float(raw)
    except (TypeError, ValueError):
        raise SeedError(f"invalid price on {day}: {raw!r}") from None
    if not math.isfinite(price) or price <= 0:
        raise SeedError(f"invalid price on {day}: {raw!r}")
    return price


def derive_monthly_closes(daily: dict[str, str | None], now: datetime) -> dict[str, float]:
    """Return ``{'YYYY-MM': close}`` for every closed month, or raise ``SeedError``.

    A null price counts as a missing day.
    """
    days = {day for day, raw in daily.items() if raw is not None}
    if not days:
        raise SeedError("Coin Metrics API returned no price")

    first_month = min(days)[:7]
    if first_month != FIRST_MONTH:
        raise SeedError(f"series starts in {first_month}, expected {FIRST_MONTH}")

    expected = _closed_months(now)
    present = {day[:7] for day in days}
    missing = [month for month in expected if month not in present]
    if missing:
        raise SeedError(f"missing closed month(s): {', '.join(missing)}")

    incomplete = [_last_day(month) for month in expected if _last_day(month) not in days]
    if incomplete:
        raise SeedError(f"missing last day of month: {', '.join(incomplete)}")

    return {month: _parse_price(_last_day(month), daily[_last_day(month)]) for month in expected}


def find_missing_days(daily: dict[str, str | None], last_day: str) -> list[str]:
    """Return days without a price between the first priced day and ``last_day``."""
    days = {day for day, raw in daily.items() if raw is not None}
    current, end = date.fromisoformat(min(days)), date.fromisoformat(last_day)
    missing = []
    while current <= end:
        if current.isoformat() not in days:
            missing.append(current.isoformat())
        current += timedelta(days=1)
    return missing


def derive_cycle_extremes(daily: dict[str, str | None]) -> dict[str, float]:
    """Return the ``{'YYYY-MM-DD': close}`` needed to measure each window's deepest fall."""
    windows: dict[int, list[tuple[str, float]]] = {}
    for day in sorted(day for day, raw in daily.items() if raw is not None):
        index = (int(day[:4]) - CYCLE_START_REF) // CYCLE_YEARS
        windows.setdefault(index, []).append((day, _parse_price(day, daily[day])))

    extremes: dict[str, float] = {}
    for index, series in windows.items():
        peak = series[0]
        worst, pair = 0.0, (peak, peak)
        for point in series:
            if point[1] > peak[1]:
                peak = point
            fall = 1 - point[1] / peak[1]
            if fall > worst:
                worst, pair = fall, (peak, point)
        extremes.update(pair)
        if index == max(windows):
            extremes[peak[0]] = peak[1]   # a later low must be measured from this peak
    return dict(sorted(extremes.items()))


def write_csv(closes: dict[str, float], out_path: Path | str, key: str = "month") -> None:
    """Write the CSV atomically: temporary file in the same folder, then replace."""
    out_path = Path(out_path)
    fd, tmp_name = tempfile.mkstemp(
        dir=out_path.parent, prefix=f".{out_path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([key, "price"])
            for month, price in closes.items():
                writer.writerow([month, f"{price:.10g}"])
        # mkstemp creates the file as 0600: keep the mode a plain open() would give.
        if out_path.exists():
            mode = out_path.stat().st_mode & 0o777
        else:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, out_path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def main(out_path: Path | str = OUT, now: datetime | None = None) -> int:
    """Generate the seed; return the process exit code."""
    now = now if now is not None else datetime.now(timezone.utc)
    print(f"Fetching {API_URL} ...", file=sys.stderr)
    try:
        daily = fetch_daily_prices()
        closes = derive_monthly_closes(daily, now)
        months = list(closes)
        missing_days = find_missing_days(daily, _last_day(months[-1]))
        if missing_days:
            print(
                f"WARNING: {len(missing_days)} missing mid-month day(s), closes unaffected: "
                f"{', '.join(missing_days)}",
                file=sys.stderr,
            )
        extremes = derive_cycle_extremes(daily)
        # Extremes first: if this fails, the monthly seed is still untouched.
        write_csv(extremes, Path(out_path).with_name(EXTREMES_NAME), key="day")
        write_csv(closes, out_path)
    except (SeedError, OSError) as exc:
        print(f"ERROR: {exc} - CSV not written", file=sys.stderr)
        return 1

    print(f"OK: {len(months)} months, {months[0]} -> {months[-1]}, {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else OUT))
