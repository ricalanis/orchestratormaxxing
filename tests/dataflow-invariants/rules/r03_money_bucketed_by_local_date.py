#!/usr/bin/env python3
"""R03 (question 3). Candidate rule, not ratified.

A deal is won, invoiced and paid at 19:00 in Mexico City on the last day of a
month. That instant is 01:00 UTC on the first day of the next month. The check
reads the monthly revenue table and the cash block for the same instant.

The only thing replaced is the clock: `crm._now` returns the fixture instant,
so the rows carry it the way they would have on that evening.
"""
import datetime
import time
from zoneinfo import ZoneInfo

import fx
import rules

RULE = "Money is bucketed by local date (America/Mexico_City)"

VALUE = 150_000
LOCAL = ZoneInfo("America/Mexico_City")


def _two_months_back() -> datetime.date:
    """Last day of the month before last: inside the 12-month table, never the
    current partial month."""
    first_this = datetime.date.today().replace(day=1)
    first_prev = (first_this - datetime.timedelta(days=1)).replace(day=1)
    return first_prev - datetime.timedelta(days=1)


def _win_and_collect_at(local: datetime.datetime):
    crm, _ = fx.crm_db()
    from dashboard import growth
    instant = int(local.timestamp())
    crm._now = lambda: instant                       # the fixture clock
    d = fx.deal(crm, fx.account(crm), "Cierre de fin de mes", VALUE, stage="proposal")
    fx.ok(crm.update_deal(d, stage="won"), "updated", "update_deal(won)")
    fx.invoice_and_pay(crm, d)
    table = {b["month"]: b for b in growth.pipeline_temporal(12)["buckets"]}
    cash = crm.cash_flow(date=local.date().isoformat())
    return instant, table, cash


def _key(d) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def control():
    # Noon on the 15th: the local month and the UTC month are the same one.
    day = _two_months_back().replace(day=15)
    local = datetime.datetime(day.year, day.month, day.day, 12, 0, tzinfo=LOCAL)
    instant, table, cash = _win_and_collect_at(local)
    rules.need(time.gmtime(instant).tm_mon == day.month, "noon on the 15th crossed a UTC month")
    return [
        rules.measure(f"won revenue the monthly table shows for {_key(day)}, the month "
                      "of a mid-month win", table[_key(day)]["won_value"], VALUE),
        rules.measure("cash the block shows as collected in that month",
                      cash["month"]["collected"], VALUE),
    ]


def won_on_the_last_evening_of_a_month():
    day = _two_months_back()
    local = datetime.datetime(day.year, day.month, day.day, 19, 0, tzinfo=LOCAL)
    instant, table, cash = _win_and_collect_at(local)
    utc = time.gmtime(instant)
    rules.need((utc.tm_year, utc.tm_mon) != (day.year, day.month),
               "19:00 local on the last day did not fall in the next UTC month")
    next_key = f"{utc.tm_year:04d}-{utc.tm_mon:02d}"
    shown = [e["date"] for e in table[next_key]["events"] if e["kind"] == "stage_changed"]
    return [
        rules.measure("cash the block shows as collected in the local month (same instant)",
                      cash["month"]["collected"], VALUE),
        rules.measure(f"won revenue the monthly table shows for {_key(day)}, the local "
                      "month of the win", table[_key(day)]["won_value"], VALUE),
        rules.measure(f"won revenue the monthly table shows for {next_key}, the month after",
                      table[next_key]["won_value"], 0),
        rules.measure("date the monthly table prints for the win",
                      shown[0] if shown else None, day.isoformat()),
    ]


if __name__ == "__main__":
    rules.main("R03", RULE, control, {
        "won_on_the_last_evening_of_a_month": won_on_the_last_evening_of_a_month,
    })
