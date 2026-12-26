#!/usr/bin/env python3
"""R06 (question 6). Candidate rule, not ratified.

The inputs are set through the environment variables the growth layer reads
at import (ticket 45,000, 1.5 purchases per customer, a 12-month lifespan).
One customer is won from a source that cost 30,000, and the check reads the
CLTV and the CLTV:CAC ratio the strategy view shows.
"""
import os

import fx
import rules

RULE = "CLTV is ticket times purchases per customer"

TICKET = 45_000
PURCHASES = 1.5
SPEND = 30_000
EXPECTED_CLTV = TICKET * PURCHASES                 # 67,500


def _unit_economics(lifespan_months: int):
    os.environ.update(HERMES_AVG_TICKET=str(TICKET),
                      HERMES_REPEAT_PURCHASES=str(PURCHASES),
                      HERMES_AVG_LIFESPAN_MONTHS=str(lifespan_months))
    crm, _ = fx.crm_db()
    from dashboard import growth
    d = fx.deal(crm, fx.account(crm), "Cliente ganado", TICKET)
    fx.ok(growth.update_deal_growth(d, lead_source="linkedin"), "updated", "update_deal_growth")
    fx.ok(growth.add_acquisition_cost("linkedin", SPEND, "2026-11"), "ok", "add_acquisition_cost")
    got = growth.cltv_cac()
    rules.need(got["params"]["avg_ticket"] == TICKET
               and got["params"]["repeat_purchases"] == PURCHASES
               and got["params"]["avg_lifespan_months"] == lifespan_months,
               f"the growth layer did not take the seeded inputs: {got['params']}")
    rules.need(got["totals"]["cac"] == SPEND, f"CAC is not the seeded spend: {got['totals']}")
    return got


def control():
    # A one-month lifespan: the code's formula and the rule give the same figure.
    got = _unit_economics(1)
    return [
        rules.measure("CLTV with a one-month lifespan", got["cltv"], EXPECTED_CLTV),
        rules.measure("CLTV:CAC with a one-month lifespan",
                      got["totals"]["ratio"], round(EXPECTED_CLTV / SPEND, 2)),
    ]


def default_twelve_month_lifespan():
    got = _unit_economics(12)
    return [
        rules.measure("CLTV for a 45,000 ticket bought 1.5 times", got["cltv"], EXPECTED_CLTV),
        rules.measure("CLTV:CAC when winning that customer cost 30,000",
                      got["totals"]["ratio"], round(EXPECTED_CLTV / SPEND, 2)),
    ]


if __name__ == "__main__":
    rules.main("R06", RULE, control, {
        "default_twelve_month_lifespan": default_twelve_month_lifespan,
    })
