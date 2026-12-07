"""Cross-field checks the schema cannot express: impossible ages, future incidents, quote dates outside the window."""
from __future__ import annotations

import os
from datetime import date, timedelta

from .schema import QuoteRequest

CA_MIN_LICENSING_AGE = 16  # California minimum licensing age (provisional licence, Vehicle Code 12814.6)
MIN_DRIVER_AGE = 15  # instruction permit age; a driver younger than this cannot be listed
MAX_BACKDATE_DAYS = int(os.environ.get("RATE_ENGINE_MAX_BACKDATE_DAYS", "60"))
MAX_ADVANCE_MONTHS = int(os.environ.get("RATE_ENGINE_MAX_ADVANCE_MONTHS", "12"))


def today() -> date:
    return date.today()


def age_on(dob: date, on: date) -> int:
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    last = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


def field_errors(req: QuoteRequest) -> list[dict]:
    eff, now, out = req.effective_date, today(), []

    def err(path, code, message):
        out.append({"path": path, "code": code, "message": message})

    earliest, latest = now - timedelta(days=MAX_BACKDATE_DAYS), add_months(now, MAX_ADVANCE_MONTHS)
    if eff < earliest and not req.allow_backdated:
        err("effective_date", "effective_date_backdated",
            f"{eff} is more than {MAX_BACKDATE_DAYS} days before today ({now}); set allow_backdated=true to price a past date")
    if eff > latest:
        err("effective_date", "effective_date_too_far_ahead",
            f"{eff} is more than {MAX_ADVANCE_MONTHS} months after today ({now}); latest accepted is {latest}")
    for i, d in enumerate(req.drivers):
        p = f"drivers[{i}]"
        if d.date_of_birth >= eff:
            err(f"{p}.date_of_birth", "date_of_birth_not_before_effective",
                f"date of birth {d.date_of_birth} must be before the effective date {eff}")
            continue
        age = age_on(d.date_of_birth, eff)
        if age < MIN_DRIVER_AGE:
            err(f"{p}.date_of_birth", "driver_too_young", f"age {age} on {eff}; drivers must be at least {MIN_DRIVER_AGE}")
            continue
        most = max(0, age - CA_MIN_LICENSING_AGE)
        if d.years_licensed > most:
            err(f"{p}.years_licensed", "years_licensed_exceeds_age",
                f"{d.years_licensed} years licensed is impossible for age {age} on {eff}: at most {most} "
                f"(age minus California's minimum licensing age of {CA_MIN_LICENSING_AGE})")
        for j, x in enumerate(d.incidents):
            if x.date > eff:
                err(f"{p}.incidents[{j}].date", "incident_after_effective",
                    f"incident dated {x.date} is after the effective date {eff}")
        if d.mature_course_date and d.mature_course_date > eff:
            err(f"{p}.mature_course_date", "course_after_effective",
                f"course completion {d.mature_course_date} is after the effective date {eff}")
        if d.sr22 == "yes" and d.sr22_form is None:
            err(f"{p}.sr22_form", "sr22_form_required",
                "sr22=yes requires sr22_form (owner or operator: $30, broad: $60; UW guide p.8)")
        if d.sr22_form is not None and d.sr22 != "yes":
            err(f"{p}.sr22_form", "sr22_form_without_yes",
                "sr22_form is only valid when sr22 is yes")
    return out
