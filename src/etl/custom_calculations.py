"""Calculation and tenor lookup for contiguous custom bucket grids."""

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from src.etl.calculations import discount_factor
from src.etl.common import DataValidationError

METHODOLOGY_VERSION = "custom_buckets_v1"
MAX_BUCKETS = 100
MAX_TENOR = Decimal(100)
MIN_RATE_PCT = Decimal(-99)
MAX_RATE_PCT = Decimal(100)
MAX_SHOCK_BPS = Decimal(10000)


@dataclass(frozen=True)
class CustomBucket:
    lower_years: Decimal
    upper_years: Decimal
    absolute_rate_pct: Decimal
    shock_bps: Decimal

    def __post_init__(self) -> None:
        if not all(
            value.is_finite()
            for value in (
                self.lower_years,
                self.upper_years,
                self.absolute_rate_pct,
                self.shock_bps,
            )
        ):
            raise DataValidationError("Параметры бакета должны быть конечными числами")
        if not 0 <= self.lower_years < self.upper_years <= MAX_TENOR:
            raise DataValidationError(
                "Границы бакета должны удовлетворять 0 ≤ начало < конец ≤ 100"
            )
        if not MIN_RATE_PCT <= self.absolute_rate_pct <= MAX_RATE_PCT:
            raise DataValidationError("Абсолютная ставка должна быть от −99% до 100%")
        if abs(self.shock_bps) > MAX_SHOCK_BPS:
            raise DataValidationError("Шок должен быть от −10 000 до 10 000 б.п.")
        if not -100 < self.stressed_rate_pct <= MAX_RATE_PCT:
            raise DataValidationError(
                "Стресс-ставка должна быть больше −100% и не выше 100%"
            )

    @property
    def stressed_rate_pct(self) -> Decimal:
        return self.absolute_rate_pct + self.shock_bps / Decimal(100)


def ordered_grid(buckets: Sequence[CustomBucket]) -> tuple[CustomBucket, ...]:
    if not 1 <= len(buckets) <= MAX_BUCKETS:
        raise DataValidationError("Нужно от 1 до 100 бакетов")
    ordered = tuple(sorted(buckets, key=lambda bucket: bucket.lower_years))
    if ordered[0].lower_years != 0:
        raise DataValidationError("Первый бакет должен начинаться с нуля лет")
    for left, right in pairwise(ordered):
        if left.upper_years != right.lower_years:
            raise DataValidationError(
                "Границы бакетов должны образовывать непрерывную сетку без пересечений"
            )
    return ordered


@dataclass(frozen=True)
class CustomPoint:
    bucket_index: int
    bucket: CustomBucket
    tenor: Decimal
    discount_factor: Decimal


def _point(index: int, bucket: CustomBucket, tenor: Decimal) -> CustomPoint:
    return CustomPoint(
        index, bucket, tenor, discount_factor(bucket.stressed_rate_pct / 100, tenor)
    )


def calculate_custom_curve(buckets: Sequence[CustomBucket]) -> list[CustomPoint]:
    return [
        _point(index, bucket, bucket.upper_years)
        for index, bucket in enumerate(buckets)
    ]


def custom_points_at(
    buckets: Sequence[CustomBucket], tenors: Sequence[Decimal]
) -> list[CustomPoint]:
    points = []
    for tenor in tenors:
        if not tenor.is_finite() or not 0 <= tenor <= buckets[-1].upper_years:
            raise DataValidationError("Запрошенный тенор находится вне сетки бакетов")
        index = min(
            bisect_right(buckets, tenor, key=lambda bucket: bucket.upper_years),
            len(buckets) - 1,
        )
        points.append(_point(index, buckets[index], tenor))
    return points
