import pandas as pd
import pytest

from terra_project_ll97_dataset.calculator.energy_unit_conversion import (
    aggregate_billing_unit_consumption_times_rate,
    billing_unit_consumption_by_energy_type,
    get_energy_consumption_in_billing_units,
    sum_consumption_times_rate,
    sum_fuel_products,
)


def _row(**overrides) -> pd.Series:
    values = {
        "Electricity Use - Grid Purchase (kWh)": 0.0,
        "Natural Gas Use (kBtu)": 0.0,
        "District Steam Use (kBtu)": 0.0,
        "Fuel Oil #2 Use (kBtu)": 0.0,
        "Fuel Oil #4 Use (kBtu)": 0.0,
    }
    values.update(overrides)
    return pd.Series(values)


def test_electricity_stays_in_kwh_and_other_fuels_use_billing_divisors():
    consumption = get_energy_consumption_in_billing_units(
        _row(
            **{
                "Electricity Use - Grid Purchase (kWh)": 250.0,
                "Natural Gas Use (kBtu)": 1000.0,
                "District Steam Use (kBtu)": 2388.0,
                "Fuel Oil #2 Use (kBtu)": 276.0,
                "Fuel Oil #4 Use (kBtu)": 292.0,
            }
        )
    )

    assert consumption["Electricity"] == 250.0
    assert consumption["Natural Gas"] == 1000.0 / 100.0
    assert consumption["Steam"] == 2388.0 / 1194.00
    assert consumption["Fuel Oil 2"] == 276.0 / 138.00
    assert consumption["Fuel Oil 4"] == 292.0 / 146.00


def test_column_totals_match_the_row_calculation():
    first = _row(**{"Electricity Use - Grid Purchase (kWh)": 250.0, "Natural Gas Use (kBtu)": 1000.0})
    second = _row(**{"Fuel Oil #2 Use (kBtu)": 276.0, "District Steam Use (kBtu)": 2388.0})
    buildings = pd.DataFrame([first, second])
    rates = {
        "Electricity": 0.29 / 1000.00,
        "Natural Gas": 5.0 / 1000.00,
        "Steam": 53.6 / 1000.00,
        "Fuel Oil 2": 10.24 / 1000.00,
        "Fuel Oil 4": 10.99 / 1000.00,
    }
    consumption = billing_unit_consumption_by_energy_type(buildings)
    totals = aggregate_billing_unit_consumption_times_rate(
        consumption,
        rates,
        sum_fuel_products,
    )
    averaged = aggregate_billing_unit_consumption_times_rate(
        consumption,
        rates,
        lambda products: sum_fuel_products(products) / len(products),
    )
    expected = [
        sum_consumption_times_rate(first, rates),
        sum_consumption_times_rate(second, rates),
    ]
    assert totals.tolist() == expected
    fuel_count = len(consumption)
    assert averaged.tolist() == [value / fuel_count for value in expected]


def test_missing_source_column_contributes_zero():
    consumption = get_energy_consumption_in_billing_units(pd.Series(dtype="float64"))

    assert consumption == {
        "Electricity": 0.0,
        "Natural Gas": 0.0,
        "Steam": 0.0,
        "Fuel Oil 2": 0.0,
        "Fuel Oil 4": 0.0,
    }


def _rates() -> dict[str, float]:
    return {
        "Electricity": 1.0,
        "Natural Gas": 1.0,
        "Steam": 1.0,
        "Fuel Oil 2": 1.0,
        "Fuel Oil 4": 1.0,
    }


def test_zero_consumption_has_zero_total():
    assert sum_consumption_times_rate(_row(), _rates()) == 0.0


def test_column_conversion_matches_each_fuel_divisor():
    row = _row(
        **{
            "Electricity Use - Grid Purchase (kWh)": 250.0,
            "Natural Gas Use (kBtu)": 1000.0,
            "District Steam Use (kBtu)": 2388.0,
            "Fuel Oil #2 Use (kBtu)": 276.0,
            "Fuel Oil #4 Use (kBtu)": 292.0,
        }
    )
    columns = billing_unit_consumption_by_energy_type(pd.DataFrame([row]))
    scalar = get_energy_consumption_in_billing_units(row)
    for name, series in columns.items():
        assert series.tolist() == [scalar[name]]


def test_sum_fuel_products_keeps_the_index():
    index = pd.Index(["a", "b"], name="BBL")
    products = [
        pd.Series([1.0, 2.0], index=index),
        pd.Series([3.0, 4.0], index=index),
    ]
    total = sum_fuel_products(products)
    assert total.tolist() == [4.0, 6.0]
    assert list(total.index) == ["a", "b"]


def test_missing_rate_raises_key_error():
    consumption = billing_unit_consumption_by_energy_type(pd.DataFrame([_row()]))
    with pytest.raises(KeyError):
        aggregate_billing_unit_consumption_times_rate(
            consumption,
            {},
            sum_fuel_products,
        )
