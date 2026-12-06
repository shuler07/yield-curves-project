from sqlalchemy import and_, func, literal, select, union_all
from sqlalchemy.orm import Session

from src.api.schemas import CurveAvailability
from src.db.models import ProcessedCurvePoint as Processed
from src.db.models import RawCurvePoint as Raw
from src.etl.calculations import SCENARIOS
from src.etl.common import TARGET_TERMS, DateRange


def curve_availability(dates: DateRange, session: Session) -> CurveAvailability:
    raw_days = (
        select(Raw.curve_date.label("day"), literal(False).label("processed"))
        .where(Raw.curve_date.between(dates.start, dates.end))
        .distinct()
    )

    # The unique point key makes these counts equivalent to exact tenor coverage.
    complete_curves = (
        select(
            Processed.curve_date,
            Processed.quote_time,
            Processed.scenario,
            Processed.scenario_version,
        )
        .where(
            Processed.curve_date.between(dates.start, dates.end),
            Processed.is_deleted.is_(False),
        )
        .group_by(
            Processed.curve_date,
            Processed.quote_time,
            Processed.scenario,
            Processed.scenario_version,
        )
        .having(
            func.count() == len(TARGET_TERMS),
            func.count().filter(Processed.tenor.in_(TARGET_TERMS)) == len(TARGET_TERMS),
        )
        .cte()
    )
    baseline = complete_curves.alias("baseline")
    stress_sets = (
        select(complete_curves.c.curve_date, complete_curves.c.quote_time)
        .where(complete_curves.c.scenario.in_(SCENARIOS))
        .group_by(
            complete_curves.c.curve_date,
            complete_curves.c.quote_time,
            complete_curves.c.scenario_version,
        )
        .having(func.count() == len(SCENARIOS))
        .subquery()
    )
    processed_days = (
        select(baseline.c.curve_date, literal(True))
        .join(
            stress_sets,
            and_(
                baseline.c.curve_date == stress_sets.c.curve_date,
                baseline.c.quote_time == stress_sets.c.quote_time,
            ),
        )
        .where(baseline.c.scenario == "Baseline")
        .distinct()
    )
    rows = session.execute(union_all(raw_days, processed_days).order_by("day"))
    available = CurveAvailability(raw_dates=[], processed_dates=[])
    for day, processed in rows:
        (available.processed_dates if processed else available.raw_dates).append(day)
    return available
