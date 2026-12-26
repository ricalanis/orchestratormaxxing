"""Seeding helpers shared by the rule checks.

Every helper goes through the project's own write path and fails the fixture
(never the rule) when that path refuses, so a scenario that could not be built
is reported as an error instead of as a verdict.
"""
import rules


def crm_db():
    """A fresh scratch database and the real `dashboard.crm` bound to it."""
    path = rules.scratch()
    from dashboard import crm
    return crm, path


def ok(result, status, what: str):
    """The write path answered `status`; anything else is a broken fixture."""
    statuses = status if isinstance(status, (tuple, list)) else (status,)
    rules.need(isinstance(result, dict) and result.get("status") in statuses,
               f"{what} answered {result!r}")
    return result


def account(crm, name: str = "Cuenta de prueba") -> str:
    return ok(crm.create_account(name), ("created", "exists"), "create_account")["account_id"]


def deal(crm, acct: str, title: str, value, stage: str = "won", **kw) -> str:
    return ok(crm.create_deal(acct, title, stage=stage, value=value, **kw),
              "created", f"create_deal({title!r})")["deal_id"]


def invoice_and_pay(crm, deal_id: str, amount=None) -> None:
    ok(crm.mark_deal_invoiced(deal_id), "deal_invoiced", "mark_deal_invoiced")
    ok(crm.mark_deal_paid(deal_id, amount), "deal_paid", "mark_deal_paid")
