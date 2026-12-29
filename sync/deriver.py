"""Monthly-close derivation (Synchro v1.3 §4.2, §4.4, §4.5).

CoinGecko dates its daily points at 00:00 UTC: the point of day D is the close
of day D-1. The close of month M is therefore the point dated the 1st of month
M+1 at 00:00 UTC — NOT the last point dated inside M, which is the close of
the day before last (deliberate deviation from §4.4, see CLAUDE.md).
UTC everywhere — never a naive datetime (ST7 §9).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

DAY_MS = 86_400_000


class MonthlyCloseDeriver:
    """Derives monthly closes from the raw daily price series."""

    def derive_daily(self, prices: list[list[float]]) -> dict[str, float]:
        """Map the raw series to ``{'YYYY-MM-DD': close}``, closed days only (SF9 §4.6)."""
        closes: dict[str, float] = {}
        for timestamp_ms, price in prices:
            if timestamp_ms % DAY_MS != 0:
                continue   # current price: the day is still open
            point = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
            closes[(point - timedelta(days=1)).date().isoformat()] = price
        return closes

    def derive(self, prices: list[list[float]]) -> dict[str, float]:
        """Map ``[[ts_ms, price], ...]`` to ``{'YYYY-MM': close_price}``.

        Only points dated the 1st of a month at exactly 00:00 UTC are closes.
        If that point is missing the month is not derived: falling back on an
        earlier point would freeze a wrong ``real`` close. The current price
        (last point of the response, dated at the time of the call) is never
        at exactly 00:00, hence ignored — and so is the open month.
        """
        closes: dict[str, float] = {}
        for timestamp_ms, price in prices:
            if timestamp_ms % DAY_MS != 0:
                continue
            point = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
            if point.day != 1:
                continue
            closed_day = point - timedelta(days=1)
            closes[f"{closed_day.year:04d}-{closed_day.month:02d}"] = price
        return dict(sorted(closes.items()))
