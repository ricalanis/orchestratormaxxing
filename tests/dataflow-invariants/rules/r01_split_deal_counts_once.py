#!/usr/bin/env python3
"""R01 (question 1). Candidate rule, not ratified.

A deal split into child contracts is one sale. The check seeds a contract of
300,000 and three children of 100,000 through the same call the sub-deal route
makes (`crm.create_deal(..., parent_deal_id=...)`), then reads the totals the
board and the cash block show.
"""
import fx
import rules

RULE = "A split deal counts once: the children carry the money, the parent is a container, and a paid parent cannot be invoiced again through a child"

CONTRACT = 300_000
PARTS = (100_000, 100_000, 100_000)


def control():
    # One unsplit won deal, invoiced and paid: every total is the contract.
    crm, _ = fx.crm_db()
    acct = fx.account(crm)
    d = fx.deal(crm, acct, "Contrato sin dividir", CONTRACT)
    fx.invoice_and_pay(crm, d)
    unsplit = crm.pipeline()["won_value"]
    # And a split whose parent carries no amount of its own already counts once.
    _split(crm, parent_value=None, account="Cuenta dividida")
    return [
        rules.measure("won_value on the board for one unsplit won deal", unsplit, CONTRACT),
        rules.measure("cash collected this month for one paid unsplit deal",
                      crm.cash_flow()["month"]["collected"], CONTRACT),
        rules.measure("won_value added by a split whose parent has no amount of its own",
                      crm.pipeline()["won_value"] - unsplit, sum(PARTS)),
    ]


def _split(crm, parent_value=CONTRACT, account="Cuenta de prueba"):
    acct = fx.account(crm, account)
    parent = fx.deal(crm, acct, "Contrato marco", parent_value)
    kids = [fx.deal(crm, acct, f"Fase {i + 1}", v, parent_deal_id=parent)
            for i, v in enumerate(PARTS)]
    return parent, kids


def split_counts_in_parent_and_children():
    crm, _ = fx.crm_db()
    _split(crm)
    # The children carry the money, so the sale is worth the sum of its parts.
    return [rules.measure("won_value on the board for a 300,000 contract split in three",
                          crm.pipeline()["won_value"], sum(PARTS))]


def paid_parent_invoiced_again_through_child():
    crm, path = fx.crm_db()
    parent, kids = _split(crm)
    fx.invoice_and_pay(crm, parent)                 # the whole contract is collected
    queue = crm.cash_flow()["leaks"]["uninvoiced_value"]
    crm.mark_deal_invoiced(kids[0])                 # the answer is read from the row
    crm.mark_deal_paid(kids[0])
    import dfi
    stamped = dfi.q(path, "SELECT COUNT(*) AS n FROM deals WHERE parent_deal_id = ? "
                          "AND invoiced_at IS NOT NULL", parent)[0]["n"]
    return [
        rules.measure("value the cash block lists as won and still to invoice, after "
                      "the parent was paid in full", queue, 0),
        rules.measure("children carrying an invoice stamp after the invoice verb was "
                      "called on one of them", stamped, 0),
        rules.measure("cash collected this month once that child is also marked paid",
                      crm.cash_flow()["month"]["collected"], CONTRACT),
    ]


if __name__ == "__main__":
    rules.main("R01", RULE, control, {
        "split_counts_in_parent_and_children": split_counts_in_parent_and_children,
        "paid_parent_invoiced_again_through_child": paid_parent_invoiced_again_through_child,
    })
