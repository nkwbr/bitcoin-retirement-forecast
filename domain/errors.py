"""Business errors raised by the pure domain layer.

Each error carries a stable English ``code`` (UPPER_SNAKE) so an outer HTTP
layer can map it to a response WITHOUT this module importing Flask (CLAUDE.md
purity rule: ``domain/`` depends on nothing external). Wiring these codes to
the HTTP transport is deliberately NOT done here.
"""

from __future__ import annotations


class DomainError(Exception):
    """Base of all pure-domain business errors. Stable ``code`` for the HTTP map."""

    code: str = "DOMAIN_ERROR"


class InsufficientHistoryError(DomainError):
    """Not enough closed months to compute ``mm_anchor`` (Agrégation §4.3, §5).

    Theoretical only with a series starting in 2010, but enforced so a truncated
    base fails loudly instead of silently shortening the MM window. Carries the
    available/required depths for diagnostics.
    """

    code = "INSUFFICIENT_HISTORY"

    def __init__(
        self, available_months: int, required_months: int, window_years: int
    ) -> None:
        self.available_months = available_months
        self.required_months = required_months
        self.window_years = window_years
        super().__init__(
            f"INSUFFICIENT_HISTORY: {available_months} closed months available, "
            f"{required_months} required for MM_WINDOW_YEARS={window_years} "
            f"((W-1)*12 + 24)."
        )


class UnknownProjectionError(DomainError):
    """The requested projection id is not in ``domain.projections.PROJECTIONS``."""

    code = "UNKNOWN_PROJECTION"

    def __init__(self, projection_id: str) -> None:
        self.projection_id = projection_id
        super().__init__(f"UNKNOWN_PROJECTION: {projection_id!r}")


class InsufficientCrashHistoryError(DomainError):
    """Fewer than two completed and measurable 4-year cycles: no drawdown trend can be fitted."""

    code = "INSUFFICIENT_CRASH_HISTORY"

    def __init__(self, completed_cycles: int) -> None:
        self.completed_cycles = completed_cycles
        super().__init__(
            f"INSUFFICIENT_CRASH_HISTORY: {completed_cycles} usable completed cycles available, "
            f"2 required."
        )
