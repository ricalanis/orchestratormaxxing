#!/usr/bin/env python3
"""R02 (question 2). Candidate rule, not ratified.

A won deal of 100,000 is invoiced with the payment promised for today, then
40,000 arrives. The check reads what the cash block still expects, and tries
to record the remaining 60,000 as a second payment.
"""
import datetime

import dfi
import fx
import rules

RULE = "A partial payment leaves the rest of the receivable open"

AGREED = 100_000
FIRST = 40_000
REST = AGREED - FIRST


def _invoiced_deal():
    crm, path = fx.crm_db()
    d = fx.deal(crm, fx.account(crm), "Proyecto facturado", AGREED)
    today = datetime.date.today().isoformat()
    fx.ok(crm.mark_deal_invoiced(d, expected_payment_date=today),
          "deal_invoiced", "mark_deal_invoiced")
    rules.need(crm.cash_flow()["week"]["total"] == AGREED,
               "the invoiced deal is not listed as pending this week before any payment")
    return crm, path, d


def control():
    # Paid in full: nothing is left to collect and the month shows the whole amount.
    crm, _, d = _invoiced_deal()
    fx.ok(crm.mark_deal_paid(d, AGREED), "deal_paid", "mark_deal_paid")
    cash = crm.cash_flow()
    return [
        rules.measure("still to collect this week after the whole 100,000 arrived",
                      cash["week"]["total"], 0),
        rules.measure("collected this month after the whole 100,000 arrived",
                      cash["month"]["collected"], AGREED),
    ]


def partial_payment_closes_the_receivable():
    crm, path, d = _invoiced_deal()
    fx.ok(crm.mark_deal_paid(d, FIRST), "deal_paid", "mark_deal_paid")
    cash = crm.cash_flow()
    crm.mark_deal_paid(d, REST)          # the second deposit; read back from the row
    stored = dfi.q(path, "SELECT paid_amount FROM deals WHERE id = ?", d)[0]["paid_amount"]
    return [
        rules.measure("still to collect this week after 40,000 of 100,000 arrived",
                      cash["week"]["total"], REST),
        rules.measure("expected this month (collected plus pending) after that payment",
                      cash["month"]["expected"], AGREED),
        rules.measure("cash recorded on the deal once the remaining 60,000 is entered "
                      "as a second payment", stored, AGREED),
    ]


if __name__ == "__main__":
    rules.main("R02", RULE, control, {
        "partial_payment_closes_the_receivable": partial_payment_closes_the_receivable,
    })
