"""Bear integrity constants of the price engine (Spec technique 8 §3.1).

Code constants, adjustable PER RELEASE ONLY — never exposed as a user setting
(Cadrage §4, Bear scenario integrity). Pure declarative module: stdlib only
(dataclasses, math), no logic, no I/O, no dependency on flask/sqlite3/requests/
pydantic/config (CLAUDE.md "Frontière config/ vs domain/").

NOT here by design:
- ``MM_WINDOW_YEARS`` — §3.1, Figure 2 and §1 place it in the Aggregation
  module (``domain/aggregation.py``); the engine only consumes the scalar
  ``mm_anchor``. Never an attribute of ``BearConstants``.
- ``midpoint`` (2040.5) and ``k`` — DERIVED values computed later by
  ``price_engine`` from SIGMOID_CALENDAR_ORIGIN, PLATEAU_YEAR and
  SIGMOID_CONSTANT. Never hard-coded.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class BearConstants:
    # Power-law slope on price (price = a × t^b).
    POWER_LAW_EXPONENT: float = 5.7675
    # Time origin t = year − 2008 — fixed calendar rail, never re-anchored.
    POWER_LAW_TIME_ORIGIN: int = 2008
    # Factor applied to the base ARR (Bear under-performance, −70%). The pilot
    # used 0.60, close to what BTC actually delivered over 2022-2026.
    BEAR_DISCOUNT: float = 0.30
    # Blend transition span MM → power law (years after the anchor).
    BLEND_WINDOW_YEARS: int = 6
    # Asymptotic long-term ARR plateau — frozen.
    PLATEAU_ARR: float = 0.03
    # Year at which the plateau is reached — frozen.
    PLATEAU_YEAR: int = 2055
    # Sigmoid slope calibration for ~95% transition at PLATEAU_YEAR (= ln(19)).
    # Derived from math.log, never a frozen numeric literal.
    SIGMOID_CONSTANT: float = math.log(19.0)
    # Calendar origin of the sigmoid midpoint — fixed calendar rail of
    # CONVERGENCE (DEC-MOTEUR-01), NOT the projection anchor.
    SIGMOID_CALENDAR_ORIGIN: int = 2026
    # Projection horizon (upper bound year). Config-rewidenable to 2100 [V2].
    HORIZON: int = 2072


# Default immutable instance, consumed by price_engine and the tests.
BEAR_CONSTANTS: BearConstants = BearConstants()


@dataclass(frozen=True)
class ProjectionConstants:
    """Constants of the alternative projections (``domain.projections``).

    Same rule as ``BearConstants``: adjustable per release only, never a user
    setting. The gold value is a dated snapshot, to refresh with a release.
    """

    # Calendar year of the snapshots below (gold value, block height).
    REFERENCE_YEAR: int = 2026
    # USD — 224,200 t of above-ground gold (World Gold Council, Q3 2026) at
    # $3,652/oz, late December 2026.
    GOLD_MARKET_VALUE: float = 26.32e12
    # Assumed nominal growth of gold's market value (same rate as PLATEAU_ARR).
    GOLD_GROWTH: float = 0.03
    # Bear cap on Bitcoin's share of gold's market value (assumption; the share
    # was about 4% at the late-December 2026 spot price).
    GOLD_SHARE_CAP: float = 0.10
    # Fraction of the cap reached in GOLD_SHARE_CAP_YEAR.
    GOLD_SHARE_REACHED: float = 0.95
    GOLD_SHARE_CAP_YEAR: int = 2050
    # VanEck, Bitcoin Long-Term Capital Market Assumptions (2026-01-08): bear CAGR.
    VANECK_BEAR_GROWTH: float = 0.02
    # Bitcoin issuance schedule; the height is the one expected at end of 2026.
    BLOCK_HEIGHT_REF: int = 980_813
    BLOCKS_PER_YEAR: int = 52_560
    HALVING_INTERVAL: int = 210_000
    INITIAL_SUBSIDY: float = 50.0


PROJECTION_CONSTANTS: ProjectionConstants = ProjectionConstants()


@dataclass(frozen=True)
class CrashConstants:
    """Calendar of the optional crash cycles (``domain.crash_cycles``).

    The depth of the crashes is NOT here: it is extrapolated from the stored
    monthly closes. Adjustable per release only, never a user setting.
    """

    # Trough year of the current cycle (previous ones: 2014-15, 2018, 2022).
    FIRST_CYCLE_YEAR: int = 2009         # first window: accepted although prices only start in 2010
    TROUGH_YEAR_REF: int = 2026
    CYCLE_YEARS: int = 4
    # Years from the trough back to the trend, i.e. at the next peak year.
    # Must stay below CYCLE_YEARS.
    CRASH_RECOVERY_YEARS: int = 3
    # Safety bound on the extrapolated drawdown.
    MAX_DRAWDOWN: float = 0.95


CRASH_CONSTANTS: CrashConstants = CrashConstants()
