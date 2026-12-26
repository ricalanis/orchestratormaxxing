#!/usr/bin/env python3
"""R07 (question 7). Candidate rule, not ratified.

Won deals with different billing intervals are seeded through `create_deal`,
and the check reads the MRR the weekly scorecard reports. A one-shot deal is
present in every fixture: no reading of the rule counts it.

The deal editor offers Monthly, Quarterly and Custom, each with an "every N"
interval, and no Yearly option. A yearly contract is therefore seeded both
ways it can exist: as "monthly, every 12" (what the editor allows) and as the
literal type "yearly" (which `create_deal` stores without validating).
"""
import fx
import rules

RULE = "MRR counts every recurring won deal normalised to a month (quarterly divided by 3, yearly by 12)"

ONE_SHOT = 500_000
MONTHLY = ("Iguala mensual", 10_000, "monthly", None)


def _mrr(deals):
    crm, _ = fx.crm_db()
    from dashboard import growth
    acct = fx.account(crm)
    for title, value, recurrence, every in (*deals, ("Proyecto único", ONE_SHOT, None, None)):
        fx.deal(crm, acct, title, value, recurrence_type=recurrence, recurrence_interval=every)
    return growth.scorecard()["layers"]["mrr"]


def control():
    # Monthly retainers only: the sum of their values is the MRR on any reading.
    got = _mrr([MONTHLY, ("Iguala B", 15_000, "monthly", 1)])
    return [rules.measure("MRR for two monthly retainers of 10,000 and 15,000",
                          got, 10_000 + 15_000)]


def quarterly_deal():
    got = _mrr([MONTHLY, ("Contrato trimestral", 30_000, "quarterly", None)])
    return [rules.measure("MRR for a monthly retainer of 10,000 and a quarterly contract "
                          "of 30,000", got, 10_000 + 30_000 / 3)]


def yearly_deal_entered_as_every_12_months():
    got = _mrr([MONTHLY, ("Contrato anual", 120_000, "monthly", 12)])
    return [rules.measure("MRR for a monthly retainer of 10,000 and a 120,000 contract "
                          "billed every 12 months", got, 10_000 + 120_000 / 12)]


def yearly_deal_typed_yearly():
    got = _mrr([MONTHLY, ("Contrato anual", 120_000, "yearly", None)])
    return [rules.measure("MRR for a monthly retainer of 10,000 and a 120,000 contract "
                          "whose type is stored as yearly", got, 10_000 + 120_000 / 12)]


if __name__ == "__main__":
    rules.main("R07", RULE, control, {
        "quarterly_deal": quarterly_deal,
        "yearly_deal_entered_as_every_12_months": yearly_deal_entered_as_every_12_months,
        "yearly_deal_typed_yearly": yearly_deal_typed_yearly,
    })
