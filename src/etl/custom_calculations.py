"""Расчёт пользовательских кривых по произвольной сетке бакетов."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, DecimalException, InvalidOperation, localcontext

from src.etl.calculations import discount_factor
from src.etl.common import DataValidationError

PRECISION = 38


def _decimal(value, label: str) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise DataValidationError(f"{label}: ожидалось число, получено {value!r}") from exc
    if not result.is_finite():
        raise DataValidationError(f"{label}: нужно конечное число")
    return result


@dataclass(frozen=True)
class CustomBucket:
    """Полуоткрытый бакет [lower, upper); последняя верхняя граница включительно."""

    lower_years: Decimal
    upper_years: Decimal
    absolute_rate_pct: Decimal
    shock_bps: Decimal = Decimal(0)

    def __post_init__(self) -> None:
        lower = _decimal(self.lower_years, "Нижняя граница бакета")
        upper = _decimal(self.upper_years, "Верхняя граница бакета")
        absolute = _decimal(self.absolute_rate_pct, "Абсолютная ставка")
        shock = _decimal(self.shock_bps, "Процентный шок")
        if lower < 0:
            raise DataValidationError("Нижняя граница бакета не может быть отрицательной")
        if upper <= lower:
            raise DataValidationError("Верхняя граница бакета должна быть больше нижней")
        if upper > Decimal(100):
            raise DataValidationError("Верхняя граница бакета не может превышать 100 лет")
        if absolute < Decimal("-99") or absolute > Decimal(100):
            raise DataValidationError("Абсолютная ставка должна находиться в диапазоне [-99%, 100%]")
        if shock < Decimal(-10000) or shock > Decimal(10000):
            raise DataValidationError("Шок должен находиться в диапазоне [-10000, 10000] б.п.")
        stressed = absolute / Decimal(100) + shock / Decimal(10000)
        if stressed <= Decimal("-1"):
            raise DataValidationError("Сумма абсолютной ставки и шока должна быть больше -100%")
        if stressed > Decimal(1):
            raise DataValidationError("Сумма абсолютной ставки и шока не может превышать 100%")
        object.__setattr__(self, "lower_years", lower)
        object.__setattr__(self, "upper_years", upper)
        object.__setattr__(self, "absolute_rate_pct", absolute)
        object.__setattr__(self, "shock_bps", shock)


@dataclass(frozen=True)
class CustomScenario:
    name: str
    buckets: tuple[CustomBucket, ...]

    def __post_init__(self) -> None:
        name = " ".join(str(self.name).strip().split())
        if not 1 <= len(name) <= 64:
            raise DataValidationError("Имя сценария должно содержать от 1 до 64 символов")
        if not self.buckets:
            raise DataValidationError("Сценарий должен содержать хотя бы один бакет")
        if len(self.buckets) > 100:
            raise DataValidationError("Сценарий не может содержать больше 100 бакетов")
        buckets = tuple(sorted(self.buckets, key=lambda bucket: bucket.lower_years))
        previous_upper = Decimal(0)
        for index, bucket in enumerate(buckets):
            if index == 0 and bucket.lower_years != 0:
                raise DataValidationError("Первый бакет должен начинаться с нуля лет")
            if index > 0 and bucket.lower_years != previous_upper:
                raise DataValidationError("Границы бакетов должны образовывать непрерывную сетку без перекрытий")
            previous_upper = bucket.upper_years
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "buckets", buckets)

    def payload(self) -> dict:
        return {
            "formula_version": "custom_buckets_v1",
            "rate_unit": "percent",
            "shock_unit": "basis_points",
            "boundary_rule": "[lower, upper), final upper inclusive",
            "discount_formula": "(1 + stressed_rate_fraction) ** (-upper_years)",
            "name": self.name,
            "buckets": [
                {
                    "lower_years": format(bucket.lower_years.normalize(), "f"),
                    "upper_years": format(bucket.upper_years.normalize(), "f"),
                    "absolute_rate_pct": format(bucket.absolute_rate_pct.normalize(), "f"),
                    "shock_bps": format(bucket.shock_bps.normalize(), "f"),
                }
                for bucket in self.buckets
            ],
        }

    @property
    def version(self) -> str:
        canonical = json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))
        return "custom_v1_" + hashlib.sha256(canonical.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class CustomCurvePoint:
    bucket_index: int
    lower_years: Decimal
    upper_years: Decimal
    absolute_rate: Decimal
    shock: Decimal
    stressed_yield: Decimal
    discount_factor: Decimal


@dataclass(frozen=True)
class CalculatedCustomCurve:
    scenario: CustomScenario
    points: tuple[CustomCurvePoint, ...]


def calculate_custom_curve(scenario: CustomScenario) -> CalculatedCustomCurve:
    """Точка рассчитывается на каждой верхней границе бакета."""
    points = []
    try:
        with localcontext() as context:
            context.prec = PRECISION
            for index, bucket in enumerate(scenario.buckets):
                absolute_rate = bucket.absolute_rate_pct / Decimal(100)
                shock = bucket.shock_bps / Decimal(10000)
                stressed = absolute_rate + shock
                if stressed <= Decimal("-1"):
                    raise DataValidationError("Результирующая ставка должна быть больше -100%")
                df = discount_factor(stressed, bucket.upper_years)
                points.append(CustomCurvePoint(index, bucket.lower_years, bucket.upper_years,
                                               absolute_rate, shock, stressed, df))
    except DecimalException as exc:
        raise DataValidationError("Численная ошибка расчёта пользовательской кривой") from exc
    return CalculatedCustomCurve(scenario, tuple(points))
