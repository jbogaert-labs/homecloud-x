"""Grenzen voor datums en tijden uit een verzoek (bugaudit L5).

Een datum als 9999-12-31 is geldig voor Python, maar een dag of een maand erbij rekenen loopt
over (OverflowError), en dat gaf een 500. Wat een gebruiker plant of invoert, ligt tussen 1900
en 2200: daarbuiten een nette 422."""

from datetime import date, datetime
from typing import Annotated

from pydantic import AfterValidator

FIRST_YEAR = 1900
LAST_YEAR = 2200


def _check_day(value: date) -> date:
    if not FIRST_YEAR <= value.year <= LAST_YEAR:
        raise ValueError(f"datum buiten {FIRST_YEAR}-{LAST_YEAR}")
    return value


def _check_moment(value: datetime) -> datetime:
    if not FIRST_YEAR <= value.year <= LAST_YEAR:
        raise ValueError(f"tijd buiten {FIRST_YEAR}-{LAST_YEAR}")
    return value


Day = Annotated[date, AfterValidator(_check_day)]
Moment = Annotated[datetime, AfterValidator(_check_moment)]
