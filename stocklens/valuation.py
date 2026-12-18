"""Per-share equity DCF scenarios, independent of price-return forecasts."""

from decimal import Decimal
from math import isfinite
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

_POINT = Decimal("0.01")


class Assumptions(BaseModel):
    """Nominal annual rates entered as fractions, in the same USD basis as FCFE."""

    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, frozen=True
    )

    fcfe_per_share: float = Field(
        ge=1e-6,
        le=1e8,
        description="Normalized annual USD cash flow to common equity per current share (year 0)",
    )
    growth: float = Field(
        ge=-0.5, le=0.5, description="Annual per-share FCFE growth during the forecast"
    )
    cost_of_equity: float = Field(
        ge=0.01, le=0.5, description="Annual required return on equity"
    )
    terminal_growth: float = Field(
        ge=-0.05, le=0.06, description="Perpetual per-share growth after the forecast"
    )
    years: int = Field(default=5, ge=1, le=10)
    margin_low: float = Field(
        default=0.15, ge=0, lt=1, description="Smaller discount to modeled value"
    )
    margin_high: float = Field(
        default=0.30, ge=0, lt=1, description="Larger discount to modeled value"
    )

    @model_validator(mode="after")
    def check_scenario(self) -> Self:
        # A one-point minimum spread limits instability near the perpetuity pole.
        if (
            Decimal(str(self.cost_of_equity)) - Decimal(str(self.terminal_growth))
            < _POINT
        ):
            raise ValueError(
                "Cost of equity must exceed terminal growth by at least one percentage point"
            )
        if self.margin_low >= self.margin_high:
            raise ValueError("margin_low must be smaller than margin_high")
        return self


def _present_values(a: Assumptions) -> tuple[float, float]:
    """End-of-year discounting. The perpetuity starts one year after year N."""
    cost, terminal = a.cost_of_equity, a.terminal_growth
    ratio = (1 + a.growth) / (1 + cost)
    explicit = a.fcfe_per_share * sum(ratio**t for t in range(1, a.years + 1))
    residual = a.fcfe_per_share * ratio**a.years * (1 + terminal) / (cost - terminal)
    return explicit, residual


def _sensitivity(a: Assumptions) -> list[dict]:
    grid = []
    for dr in (-_POINT, 0, _POINT):
        for dg in (-_POINT, 0, _POINT):
            rates = {
                "cost_of_equity": float(Decimal(str(a.cost_of_equity)) + dr),
                "terminal_growth": float(Decimal(str(a.terminal_growth)) + dg),
            }
            # Apply the same limits to the grid as to the base case.
            try:
                candidate = Assumptions.model_validate(a.model_dump() | rates)
            except ValidationError:
                value = None
            else:
                value = sum(_present_values(candidate))
            grid.append({**rates, "fair_value": value})
    return grid


def calculate(assumptions: Assumptions, last_close: float) -> dict:
    """Compare an independent DCF with a raw close on the same share basis."""
    if isinstance(last_close, bool) or not isfinite(last_close) or last_close <= 0:
        raise ValueError("A positive finite USD close is required")
    a = assumptions
    explicit, terminal = _present_values(a)
    value = explicit + terminal
    upside, discount = value / last_close - 1, 1 - last_close / value
    if not (isfinite(upside) and isfinite(discount)):
        raise ValueError("Price ratios exceed the supported numeric range")
    grid = _sensitivity(a)
    warnings = [
        "Scenario only. The entry range applies your chosen discounts and has no tested trading edge."
    ]
    if terminal / value >= 0.75:
        warnings.append(
            "At least 75% of value comes from cash flows beyond the explicit forecast."
        )
    if any(cell["fair_value"] is None for cell in grid):
        warnings.append(
            "Blank sensitivity cells fall outside the rate or minimum spread limits."
        )
    return {
        "assumptions": a.model_dump(),
        "last_close": last_close,
        "fair_value": value,
        "entry_low": value * (1 - a.margin_high),
        "entry_high": value * (1 - a.margin_low),
        "terminal_weight": terminal / value,
        "upside": upside,
        "discount": discount,
        "sensitivity": grid,
        "warnings": warnings,
    }
