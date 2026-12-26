#!/usr/bin/env python3
"""R04 (question 4). Candidate rule, not ratified.

A won deal of 100,000 is invoiced and paid, so the month shows 100,000
collected. The check then moves the deal to another stage, or marks it lost
and deletes it, and reads the same figure again.
"""
import dfi
import fx
import rules

RULE = "Collected cash stays collected: moving a won deal to another stage, or deleting it after lost, does not remove money already received from any total"

PAID = 100_000


def _paid_deal():
    crm, path = fx.crm_db()
    d = fx.deal(crm, fx.account(crm), "Trato cobrado", PAID)
    fx.invoice_and_pay(crm, d)
    rules.need(crm.cash_flow()["month"]["collected"] == PAID,
               "the paid deal is not counted as collected before anything moves")
    return crm, path, d


def control():
    # Nothing moves: an unrelated edit leaves the collected cash where it was.
    crm, _, d = _paid_deal()
    fx.ok(crm.update_deal(d, notes="nota posterior al cobro"), "updated", "update_deal(notes)")
    return [rules.measure("collected this month after an unrelated edit to the paid deal",
                          crm.cash_flow()["month"]["collected"], PAID)]


def moved_to_another_stage():
    crm, _, d = _paid_deal()
    crm.update_deal(d, stage="proposal")
    return [rules.measure("collected this month after the paid deal was moved from won "
                          "to proposal", crm.cash_flow()["month"]["collected"], PAID)]


def deleted_after_lost():
    crm, path, d = _paid_deal()
    crm.update_deal(d, stage="lost", lost_reason="other")
    after_lost = crm.cash_flow()["month"]["collected"]
    crm.delete_deal(d)
    payments = dfi.q(path, "SELECT COUNT(*) AS n FROM deal_events WHERE deal_id = ? "
                           "AND kind = 'deal_paid'", d)[0]["n"]
    return [
        rules.measure("collected this month after the paid deal was marked lost",
                      after_lost, PAID),
        rules.measure("payment records left for the deal after it was then deleted",
                      payments, 1),
        rules.measure("collected this month after the delete",
                      crm.cash_flow()["month"]["collected"], PAID),
    ]


if __name__ == "__main__":
    rules.main("R04", RULE, control, {
        "moved_to_another_stage": moved_to_another_stage,
        "deleted_after_lost": deleted_after_lost,
    })
