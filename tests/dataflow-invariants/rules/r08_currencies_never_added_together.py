#!/usr/bin/env python3
"""R08 (question 8). Candidate rule, not ratified.

The dashboard labels its money MXN (`pipeline_temporal` returns one currency,
the cash block documents its amounts as MXN). The check seeds won deals in MXN
and in USD and compares each total with the sum of the MXN rows alone, which
is what a peso total is under the rule.
"""
import fx
import rules

RULE = "Different currencies are never added together: totals are per currency"

MXN_DEAL = 100_000
USD_DEAL = 10_000
MXN_RETAINER = 10_000
USD_RETAINER = 1_000


def _totals(second_currency: str):
    crm, _ = fx.crm_db()
    from dashboard import growth
    acct = fx.account(crm)
    a = fx.deal(crm, acct, "Proyecto en pesos", MXN_DEAL, currency="MXN")
    b = fx.deal(crm, acct, "Proyecto en la otra moneda", USD_DEAL, currency=second_currency)
    fx.deal(crm, acct, "Iguala en pesos", MXN_RETAINER, currency="MXN",
            recurrence_type="monthly")
    fx.deal(crm, acct, "Iguala en la otra moneda", USD_RETAINER, currency=second_currency,
            recurrence_type="monthly")
    fx.invoice_and_pay(crm, a)
    fx.invoice_and_pay(crm, b)
    return (crm.pipeline()["won_value"], growth.scorecard()["layers"]["mrr"],
            crm.cash_flow()["month"]["collected"])


def control():
    # Every deal in pesos: each total is the plain sum.
    won, mrr, collected = _totals("MXN")
    return [
        rules.measure("won value on the board, all deals in MXN",
                      won, MXN_DEAL + USD_DEAL + MXN_RETAINER + USD_RETAINER),
        rules.measure("MRR, both retainers in MXN", mrr, MXN_RETAINER + USD_RETAINER),
        rules.measure("collected this month, both payments in MXN",
                      collected, MXN_DEAL + USD_DEAL),
    ]


def usd_deals_next_to_mxn_deals():
    won, mrr, collected = _totals("USD")
    return [
        rules.measure("won value on the board in MXN, when 11,000 of the won deals are USD",
                      won, MXN_DEAL + MXN_RETAINER),
        rules.measure("MRR in MXN, when one retainer is 1,000 USD", mrr, MXN_RETAINER),
        rules.measure("collected this month in MXN, when one payment was 10,000 USD",
                      collected, MXN_DEAL),
    ]


if __name__ == "__main__":
    rules.main("R08", RULE, control, {
        "usd_deals_next_to_mxn_deals": usd_deals_next_to_mxn_deals,
    })
