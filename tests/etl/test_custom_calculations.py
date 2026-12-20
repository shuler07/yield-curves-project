from decimal import Decimal

import pytest

from src.etl.common import DataValidationError
from src.etl.custom_calculations import CustomBucket, CustomScenario, calculate_custom_curve, discount_factor


def test_custom_curve_control_example():
    scenario = CustomScenario("Контроль", (
        CustomBucket(Decimal(0), Decimal(1), Decimal("5"), Decimal(100)),
        CustomBucket(Decimal(1), Decimal(3), Decimal("6"), Decimal(-50)),
    ))
    curve = calculate_custom_curve(scenario)
    assert curve.points[0].stressed_yield == Decimal("0.06")
    assert curve.points[1].stressed_yield == Decimal("0.055")
    assert discount_factor(Decimal("0.06"), Decimal(1)) == curve.points[0].discount_factor


def test_arbitrary_bucket_count_and_positive_negative_shocks():
    buckets = tuple(CustomBucket(Decimal(i), Decimal(i + 1), Decimal("4") + i,
                                 Decimal(25 if i % 2 == 0 else -25)) for i in range(12))
    curve = calculate_custom_curve(CustomScenario("Many", buckets))
    assert len(curve.points) == 12


@pytest.mark.parametrize("buckets", [
    (CustomBucket(Decimal("0"), Decimal("1"), Decimal("5")),
     CustomBucket(Decimal("1.5"), Decimal("2"), Decimal("5"))),
    (CustomBucket(Decimal("0"), Decimal("1"), Decimal("5")),
     CustomBucket(Decimal("1"), Decimal("0.5"), Decimal("5"))),
])
def test_invalid_bucket_boundaries(buckets):
    with pytest.raises(DataValidationError):
        CustomScenario("Invalid", buckets)


def test_invalid_absolute_rate_and_shock():
    with pytest.raises(DataValidationError):
        CustomBucket(Decimal(0), Decimal(1), Decimal("-100"), Decimal(0))
    with pytest.raises(DataValidationError):
        CustomBucket(Decimal(0), Decimal(1), Decimal("5"), Decimal(10001))
