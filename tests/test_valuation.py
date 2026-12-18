import pytest
from pydantic import ValidationError

from stocklens.valuation import Assumptions, calculate


def scenario(**changes):
    inputs = {
        "fcfe_per_share": 5,
        "growth": 0,
        "cost_of_equity": 0.10,
        "terminal_growth": 0,
    }
    return Assumptions(**(inputs | changes))


def test_flat_perpetuity_and_margins():
    result = calculate(scenario(), 40)
    assert result["fair_value"] == pytest.approx(50)
    assert result["entry_low"] == pytest.approx(35)
    assert result["entry_high"] == pytest.approx(42.5)
    assert result["terminal_weight"] == pytest.approx(1 / 1.1**5)
    assert result["discount"] == pytest.approx(0.2)
    assert result["upside"] == pytest.approx(0.25)


def test_two_stage_formula_and_share_basis():
    a = scenario(growth=0.05, terminal_growth=0.02, years=2)
    year_1, year_2 = 5 * 1.05, 5 * 1.05**2
    terminal = year_2 * 1.02 / 0.08
    expected = year_1 / 1.1 + (year_2 + terminal) / 1.1**2
    report = calculate(a, 100)
    assert report["fair_value"] == pytest.approx(expected)
    assert report["terminal_weight"] == pytest.approx(terminal / 1.1**2 / expected)
    assert report["discount"] < 0
    assert report["upside"] < 0
    assert calculate(a, 10)["fair_value"] == report["fair_value"]


def test_grid_order_and_monotonicity():
    result = calculate(scenario(), 40)
    cells = result["sensitivity"]
    assert len(cells) == 9
    values = [c["fair_value"] for c in cells]
    assert values[4] == result["fair_value"]
    assert values[1] > values[4] > values[7]
    assert values[3] < values[4] < values[5]


def test_boundary_spread_is_valid_and_invalid_neighbors_are_blank():
    a = scenario(cost_of_equity=0.03, terminal_growth=0.02)
    report = calculate(a, 25)
    grid = report["sensitivity"]
    assert grid[0]["fair_value"] > 0
    assert grid[1]["fair_value"] is None
    assert grid[5]["fair_value"] is None
    assert report["terminal_weight"] > 0.75


@pytest.mark.parametrize(
    "change",
    [
        {"fcfe_per_share": 0},
        {"fcfe_per_share": -4},
        {"fcfe_per_share": True},
        {"growth": float("nan")},
        {"growth": 8},
        {"cost_of_equity": float("inf")},
        {"terminal_growth": 0.07},
        {"cost_of_equity": 0.029, "terminal_growth": 0.02},
        {"margin_high": 1},
        {"margin_low": 0.35},
        {"margin_low": 0.30},
        {"years": 0},
        {"years": 11},
        {"years": 3.5},
        {"unexpected": 1},
    ],
)
def test_invalid_scenario(change):
    with pytest.raises(ValidationError):
        scenario(**change)


@pytest.mark.parametrize("price", [0, -1, float("inf"), float("nan"), True])
def test_invalid_price(price):
    with pytest.raises(ValueError):
        calculate(scenario(), price)


def test_no_implied_cash_flow():
    with pytest.raises(ValidationError):
        Assumptions(growth=0.05, terminal_growth=0.02, cost_of_equity=0.09)
