"""Optional 4-year crash cycles applied on top of any projection (pure).

Three steps:

1. ``cycle_drawdowns``: deepest peak-to-trough fall of the daily closes inside
   each 4-year window (2009-2012, 2013-2016, ...). Projected
   crashes sit in the second year of each window; measured troughs may fall
   elsewhere (2011, January 2015). Also measures ``below_average``: how far the
   trough is under the mean of the 12 monthly closes before its month.
2. ``crash_outlook``: log-linear fit of the COMPLETED cycles only (those with a
   known ``below_average``), extended to
   the future ones, once per measure. The running cycle is reported but not
   fitted (its trough may still be ahead).
3. ``apply_crashes``: the projection is a yearly average without peaks, so the
   fall applied is ``below_average``; the peak-to-trough ``drawdown`` is only
   displayed. A trough never goes under the previous one (``floor``), as in every
   known cycle, unless the trend itself is lower: then there is no crash. The
   price climbs back over ``CRASH_RECOVERY_YEARS`` (constant growth of the ratio)
   and never exceeds the trend.

A crash falling in the anchor year or earlier is never applied: it is already in
the anchor price (mean of the last 12 closes).

Pure stage: stdlib + domain.* only.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from math import exp, log

from domain.constants import CRASH_CONSTANTS, CrashConstants
from domain.errors import InsufficientCrashHistoryError
from domain.models import DailyClose, MonthlyClose, PriceEngineResult, ProjectedYear


@dataclass(frozen=True)
class CycleDrawdown:
    """Deepest fall of the daily closes inside one 4-year window."""

    start_year: int
    drawdown: float     # 0.75 = -75%
    complete: bool      # False while the window is still running
    trough: str         # 'YYYY-MM-DD' of the deepest close
    trough_price: float
    below_average: float | None   # fall under the mean of the 12 months before


@dataclass(frozen=True)
class ProjectedCrash:
    """One future crash: trough year and extrapolated depths."""

    year: int
    drawdown: float        # peak to trough, displayed
    below_average: float   # applied to the projection


@dataclass(frozen=True)
class CrashOutlook:
    """Past cycles and the crashes extrapolated from them (served to the UI)."""

    history: tuple[CycleDrawdown, ...]
    projected: tuple[ProjectedCrash, ...]
    floor: float | None   # price of the last known trough


def _window_start(year: int, c: CrashConstants) -> int:
    first = c.TROUGH_YEAR_REF - 1
    return first + (year - first) // c.CYCLE_YEARS * c.CYCLE_YEARS


def _below_average(trough: date, price: float, monthly: dict[date, float]) -> float | None:
    """Fall under the mean of the 12 monthly closes before the trough's month."""
    last = trough.year * 12 + trough.month - 2   # month before the trough, 0-based count
    months = [date(m // 12, m % 12 + 1, 1) for m in range(last - 11, last + 1)]
    if any(m not in monthly for m in months):
        return None
    return 1 - price * 12 / sum(monthly[m] for m in months)


def cycle_drawdowns(
    daily: Sequence[DailyClose],
    monthly: Sequence[MonthlyClose] = (),
    constants: CrashConstants = CRASH_CONSTANTS,
) -> tuple[CycleDrawdown, ...]:
    """Deepest fall per window. Gaps are fine as long as peaks and troughs are present."""
    c = constants
    series = sorted(daily, key=lambda close: close.day)
    by_month = {m.month: m.price for m in monthly}
    peak: dict[int, float] = {}
    worst: dict[int, tuple[float, DailyClose]] = {}
    for close in series:
        start = _window_start(close.day.year, c)
        peak[start] = max(peak.get(start, close.price), close.price)
        fall = 1 - close.price / peak[start]
        if start not in worst or fall > worst[start][0]:
            worst[start] = (fall, close)
    if not series:
        return ()
    last = series[-1].day
    return tuple(
        CycleDrawdown(
            start,
            fall,
            last >= date(start + c.CYCLE_YEARS - 1, 12, 31),
            trough.day.isoformat(),
            trough.price,
            _below_average(trough.day, trough.price, by_month),
        )
        for start, (fall, trough) in sorted(worst.items())
    )


def _log_linear(points: Sequence[tuple[int, float]], cap: float) -> Callable[[int], float]:
    """Fit ``ln(value)`` on the window start; return the capped extrapolation."""
    mean_x = sum(x for x, _ in points) / len(points)
    mean_y = sum(log(v) for _, v in points) / len(points)
    slope = (sum((x - mean_x) * (log(v) - mean_y) for x, v in points)
             / sum((x - mean_x) ** 2 for x, _ in points))
    return lambda start: min(cap, exp(mean_y + slope * (start - mean_x)))


def crash_outlook(
    daily: Sequence[DailyClose],
    monthly: Sequence[MonthlyClose],
    anchor_year: int,
    horizon: int,
    constants: CrashConstants = CRASH_CONSTANTS,
) -> CrashOutlook:
    """Past crashes and those extrapolated for ``anchor_year + 1 .. horizon``."""
    c = constants
    history = cycle_drawdowns(daily, monthly, c)
    fitted = [h for h in history
              if h.complete and h.drawdown > 0 and (h.below_average or 0) > 0]
    if len(fitted) < 2:
        raise InsufficientCrashHistoryError(len(fitted))
    drawdown = _log_linear([(h.start_year, h.drawdown) for h in fitted], c.MAX_DRAWDOWN)
    below = _log_linear([(h.start_year, h.below_average) for h in fitted], c.MAX_DRAWDOWN)
    projected = tuple(
        ProjectedCrash(year, drawdown(year - 1), below(year - 1))
        for year in range(anchor_year + 1, horizon + 1)
        if (year - c.TROUGH_YEAR_REF) % c.CYCLE_YEARS == 0
    )
    # Windows start the year before their scheduled trough. In the running one, a
    # mere dip (before that year, or above the 12-month average) is not a trough yet.
    past = [h.trough_price for h in history
            if h.start_year + 1 <= anchor_year
            and (h.complete
                 or int(h.trough[:4]) > h.start_year
                 and (h.below_average is None or h.below_average > 0))]
    return CrashOutlook(history, projected, past[-1] if past else None)


def apply_crashes(
    price: PriceEngineResult,
    crashes: Sequence[ProjectedCrash],
    floor: float | None = None,
    constants: CrashConstants = CRASH_CONSTANTS,
) -> PriceEngineResult:
    """Return ``price`` with every crash and its recovery applied to the trend."""
    recovery = constants.CRASH_RECOVERY_YEARS
    trend = {p.year: p.nominal_price for p in price.series}
    lowest = floor or 0.0
    ratio: dict[int, float] = {}
    for crash in crashes:
        level = trend[crash.year]
        trough = min(level, max(level * (1 - crash.below_average), lowest))
        lowest = max(lowest, trough)
        for step in range(recovery):
            ratio[crash.year + step] = (trough / level) ** (1 - step / recovery)

    series = [price.series[0]]
    for point in price.series[1:]:
        nominal = point.nominal_price * ratio.get(point.year, 1.0)
        series.append(
            ProjectedYear(point.year, nominal / series[-1].nominal_price - 1, nominal)
        )
    return PriceEngineResult(price.anchor_year, price.anchor_price, tuple(series))
