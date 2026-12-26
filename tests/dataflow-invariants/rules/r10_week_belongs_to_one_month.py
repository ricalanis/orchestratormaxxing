#!/usr/bin/env python3
"""R10 (question 10). Candidate rule, not ratified.

One lead is created on a fixed date (the clock `crm._now` is the only thing
replaced), and the check reads the "leads" figure of the monthly scorecard
rollup for the two months around it.

Dates used, all in America/Mexico_City:
  Tue 2026-12-15  week of Mon 2026-12-14, wholly inside December
  Tue 2026-12-29  week of Mon 2026-12-28 (ISO 2026-W53), which runs into January
  Tue 2026-12-01  week of Mon 2026-11-30, whose Monday is in November
"""
import datetime
from zoneinfo import ZoneInfo

import fx
import rules

RULE = "A week belongs to one month in the monthly rollup: the month of its Monday"

LOCAL = ZoneInfo("America/Mexico_City")


def _leads_by_month(day: datetime.date, months):
    crm, _ = fx.crm_db()
    from dashboard import growth
    instant = int(datetime.datetime(day.year, day.month, day.day, 12, 0,
                                    tzinfo=LOCAL).timestamp())
    crm._now = lambda: instant                       # the fixture clock
    fx.deal(crm, fx.account(crm), "Lead de la semana", 10_000, stage="lead")
    out = {}
    for m in months:
        view = fx.ok(growth.monthly_strategic_view(m), "ok", f"monthly_strategic_view({m})")
        out[m] = view["scorecard_rollup"]["leads"]
    return out


def control():
    # A week wholly inside December counts in December and nowhere else.
    got = _leads_by_month(datetime.date(2026, 12, 15), ("2026-11", "2026-12", "2027-01"))
    return [
        rules.measure("leads in the December rollup for a lead created on 15 December",
                      got["2026-12"], 1),
        rules.measure("leads summed over the November, December and January rollups",
                      sum(got.values()), 1),
    ]


def week_that_runs_into_the_next_month():
    got = _leads_by_month(datetime.date(2026, 12, 29), ("2026-12", "2027-01"))
    return [
        rules.measure("leads in the December rollup for a lead created on Tue 29 December "
                      "(its week starts Mon 28 December)", got["2026-12"], 1),
        rules.measure("leads in the January rollup for that same lead", got["2027-01"], 0),
        rules.measure("that one lead, summed over the two monthly rollups",
                      sum(got.values()), 1),
    ]


def week_whose_monday_is_the_last_day_of_a_month():
    got = _leads_by_month(datetime.date(2026, 12, 1), ("2026-11", "2026-12"))
    return [
        rules.measure("leads in the November rollup for a lead created on Tue 1 December "
                      "(its week starts Mon 30 November)", got["2026-11"], 1),
        rules.measure("leads in the December rollup for that same lead", got["2026-12"], 0),
    ]


if __name__ == "__main__":
    rules.main("R10", RULE, control, {
        "week_that_runs_into_the_next_month": week_that_runs_into_the_next_month,
        "week_whose_monday_is_the_last_day_of_a_month":
            week_whose_monday_is_the_last_day_of_a_month,
    })
