"""Optional 4-year crash cycles applied on top of any projection (pure).

Three steps:

1. ``cycle_drawdowns``: deepest peak-to-trough fall of the monthly closes inside
   each 4-year window (2009-2012, 2013-2016, ...). The first year of a window is
   the peak year; the cycle's trough falls in its second year.
2. ``projected_drawdowns``: log-linear fit of the COMPLETED cycles only, extended
   to the future ones. The running cycle is reported but not fitted (its trough
   may still be ahead); it enters the fit once its window is over.
3. ``apply_crashes``: the projection is a trend without peaks, so it stands for
   the pre-crash level. In a trough year the price is ``trend * (1 - drawdown)``,
   then it climbs back to the trend over ``CRASH_RECOVERY_YEARS`` (constant
   growth of the ratio). The price never exceeds the trend.

A crash falling in the anchor year or earlier is never applied: it is already in
the anchor price (mean of the last 12 closes).

Pure stage: stdlib + domain.* only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import exp, log

from domain.constants import CRASH_CONSTANTS, CrashConstants
from domain.errors import InsufficientCrashHistoryError
from domain.models import MonthlyClose, PriceEngineResult, ProjectedYear


@dataclass(frozen=True)
class CycleDrawdown:
    """Deepest fall of the monthly closes inside one 4-year window."""

    start_year: int
    drawdown: float     # 0.75 = -75%
    complete: bool      # False while the window is running, or if its start is missing
    trough: str         # 'YYYY-MM' of the deepest close


@dataclass(frozen=True)
class ProjectedCrash:
    """One future crash: trough year and extrapolated drawdown."""

    year: int
    drawdown: float


@dataclass(frozen=True)
class CrashOutlook:
    """Past cycles and the crashes extrapolated from them (served to the UI)."""

    history: tuple[CycleDrawdown, ...]
    projected: tuple[ProjectedCrash, ...]


def _window_start(year: int, c: CrashConstants) -> int:
    first = c.TROUGH_YEAR_REF - 1
    return first + (year - first) // c.CYCLE_YEARS * c.CYCLE_YEARS


def cycle_drawdowns(
    closes: Sequence[MonthlyClose], constants: CrashConstants = CRASH_CONSTANTS
) -> tuple[CycleDrawdown, ...]:
    c = constants
    series = sorted(closes, key=lambda m: m.month)
    peak: dict[int, float] = {}
    worst: dict[int, tuple[float, str]] = {}
    for close in series:
        start = _window_start(close.month.year, c)
        peak[start] = max(peak.get(start, close.price), close.price)
        fall = 1 - close.price / peak[start]
        if start not in worst or fall > worst[start][0]:
            worst[start] = (fall, close.month.strftime("%Y-%m"))
    if not series:
        return ()
    first, last = series[0].month, series[-1].month
    return tuple(
        CycleDrawdown(
            start,
            worst[start][0],
            (last.year, last.month) >= (start + c.CYCLE_YEARS - 1, 12)
            and ((first.year, first.month) <= (start, 1)
                 or (start == c.FIRST_CYCLE_YEAR and first.year <= start + 1)),
            worst[start][1],
        )
        for start in sorted(worst)
    )


def crash_outlook(
    closes: Sequence[MonthlyClose],
    anchor_year: int,
    horizon: int,
    constants: CrashConstants = CRASH_CONSTANTS,
) -> CrashOutlook:
    """Past drawdowns and those extrapolated for ``anchor_year + 1 .. horizon``."""
    c = constants
    history = cycle_drawdowns(closes, c)
    points = [(h.start_year, log(h.drawdown)) for h in history if h.complete and h.drawdown > 0]
    if len(points) < 2:
        raise InsufficientCrashHistoryError(len(points))
    mean_x = sum(x for x, _ in points) / len(points)
    mean_y = sum(y for _, y in points) / len(points)
    slope = (sum((x - mean_x) * (y - mean_y) for x, y in points)
             / sum((x - mean_x) ** 2 for x, _ in points))
    projected = tuple(
        ProjectedCrash(year, min(c.MAX_DRAWDOWN, exp(mean_y + slope * (year - 1 - mean_x))))
        for year in range(anchor_year + 1, horizon + 1)
        if (year - c.TROUGH_YEAR_REF) % c.CYCLE_YEARS == 0
    )
    return CrashOutlook(history, projected)


def apply_crashes(
    price: PriceEngineResult,
    crashes: Sequence[ProjectedCrash],
    constants: CrashConstants = CRASH_CONSTANTS,
) -> PriceEngineResult:
    """Return ``price`` with every crash and its recovery applied to the trend."""
    recovery = constants.CRASH_RECOVERY_YEARS
    ratio: dict[int, float] = {}
    for crash in crashes:
        for step in range(recovery):
            ratio[crash.year + step] = (1 - crash.drawdown) ** (1 - step / recovery)

    series = [price.series[0]]
    for point in price.series[1:]:
        nominal = point.nominal_price * ratio.get(point.year, 1.0)
        series.append(
            ProjectedYear(point.year, nominal / series[-1].nominal_price - 1, nominal)
        )
    return PriceEngineResult(price.anchor_year, price.anchor_price, tuple(series))
