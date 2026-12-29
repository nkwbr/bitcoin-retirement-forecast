"""Selectable price projections (pure) — one registry, one entry point.

Every projection starts from the SAME anchor as the Bear power law
(``AggregationResult``: ``anchor_year`` / ``anchor_price`` = mean of the last 12
closes), so all of them are re-anchored whenever a new monthly close lands. Each
returns a ``PriceEngineResult``: the sole engine -> flow join stays
``nominal_price``.

- ``power_law``: the historical engine (``PriceEngine``), untouched.
- ``gold_share``: Bitcoin's share of gold's market value follows a logistic curve
  from its share at the anchor to a frozen cap.
- ``vaneck_bear``: constant growth, VanEck's published bear case.
- ``real_stagnation``: the price only keeps up with the user's inflation rate.
- ``average``: year-by-year geometric mean of all the projections above.

Pure stage: stdlib (math, statistics, dataclasses) + domain.* only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import exp, log
from statistics import geometric_mean

from domain.constants import (
    BEAR_CONSTANTS,
    PROJECTION_CONSTANTS,
    BearConstants,
    ProjectionConstants,
)
from domain.errors import UnknownProjectionError
from domain.models import AggregationResult, PriceEngineResult, ProjectedYear
from domain.price_engine import PriceEngine

DEFAULT_PROJECTION = "power_law"
AVERAGE_PROJECTION = "average"

# How ``average`` combines the prices of one year. Geometric, so that the highest
# curve does not dominate; swap for ``statistics.fmean`` to get an arithmetic mean.
AVERAGE_OF = geometric_mean


@dataclass(frozen=True)
class ProjectionInfo:
    """Display metadata of one selectable projection (served to the dashboard)."""

    id: str
    label: str
    summary: str


PROJECTIONS: tuple[ProjectionInfo, ...] = (
    ProjectionInfo("power_law", "Power law (bear)",
                   "Power law · MM4 Dynamic · Sigmoid"),
    ProjectionInfo("gold_share", "Gold share (bear)",
                   f"Capped at {PROJECTION_CONSTANTS.GOLD_SHARE_CAP:.0%} of gold's value · "
                   f"Gold +{PROJECTION_CONSTANTS.GOLD_GROWTH:.0%}/yr"),
    ProjectionInfo("vaneck_bear", "VanEck bear",
                   f"Constant growth · +{PROJECTION_CONSTANTS.VANECK_BEAR_GROWTH:.0%}/yr"),
    ProjectionInfo("real_stagnation", "Real stagnation",
                   "Price follows your inflation rate"),
    ProjectionInfo(AVERAGE_PROJECTION, "Average of all projections",
                   "Geometric mean of the other projections, year by year"),
)


def btc_supply(year: int, constants: ProjectionConstants = PROJECTION_CONSTANTS) -> float:
    """Issued BTC at the end of ``year``, from the protocol's halving schedule."""
    c = constants
    height = c.BLOCK_HEIGHT_REF + (year - c.REFERENCE_YEAR) * c.BLOCKS_PER_YEAR
    supply, subsidy = 0.0, c.INITIAL_SUBSIDY
    while height > 0 and subsidy >= 1e-8:   # below 1 satoshi, no more issuance
        supply += min(height, c.HALVING_INTERVAL) * subsidy
        height -= c.HALVING_INTERVAL
        subsidy /= 2
    return supply


def gold_share_price(
    year: int,
    anchor_year: int,
    anchor_price: float,
    constants: ProjectionConstants = PROJECTION_CONSTANTS,
) -> float:
    """Price implied by Bitcoin's share of gold's market value.

    The logistic share starts at the anchor's own share and covers
    ``GOLD_SHARE_REACHED`` of the cap in ``GOLD_SHARE_CAP_YEAR``. If the anchor is
    already at or above that level (or the cap year has passed), the share is held
    constant: it never jumps, and Bitcoin gains nothing more against gold.
    """
    c = constants

    def gold_value(y: int) -> float:
        return c.GOLD_MARKET_VALUE * (1 + c.GOLD_GROWTH) ** (y - c.REFERENCE_YEAR)

    cap = c.GOLD_SHARE_CAP
    start = anchor_price * btc_supply(anchor_year, c) / gold_value(anchor_year)
    span = c.GOLD_SHARE_CAP_YEAR - anchor_year
    if start >= cap * c.GOLD_SHARE_REACHED or span <= 0:
        share = start
    else:
        odds = (cap - start) / start
        k = log(c.GOLD_SHARE_REACHED / (1 - c.GOLD_SHARE_REACHED) * odds) / span
        share = cap / (1 + odds * exp(-k * (year - anchor_year)))
    return share * gold_value(year) / btc_supply(year, c)


def project(
    projection_id: str,
    agg: AggregationResult,
    inflation_rate: float,
    bear: BearConstants = BEAR_CONSTANTS,
    constants: ProjectionConstants = PROJECTION_CONSTANTS,
) -> PriceEngineResult:
    """Run the selected projection from the aggregation anchor to ``HORIZON``."""
    if projection_id == "power_law":
        return PriceEngine(bear).project(agg)

    def constant_growth(rate: float) -> Callable[[int], float]:
        return lambda year: agg.anchor_price * (1 + rate) ** (year - agg.anchor_year)

    if projection_id == "gold_share":
        price_at: Callable[[int], float] = lambda year: gold_share_price(
            year, agg.anchor_year, agg.anchor_price, constants
        )
    elif projection_id == "vaneck_bear":
        price_at = constant_growth(constants.VANECK_BEAR_GROWTH)
    elif projection_id == "real_stagnation":
        price_at = constant_growth(inflation_rate)
    elif projection_id == AVERAGE_PROJECTION:
        others = [
            {p.year: p.nominal_price
             for p in project(info.id, agg, inflation_rate, bear, constants).series}
            for info in PROJECTIONS if info.id != AVERAGE_PROJECTION
        ]
        price_at = lambda year: AVERAGE_OF([prices[year] for prices in others])
    else:
        raise UnknownProjectionError(projection_id)

    series = [ProjectedYear(agg.anchor_year, None, agg.anchor_price)]
    for year in range(agg.anchor_year + 1, bear.HORIZON + 1):
        nominal = price_at(year)
        series.append(ProjectedYear(year, nominal / series[-1].nominal_price - 1, nominal))
    return PriceEngineResult(agg.anchor_year, agg.anchor_price, tuple(series))
