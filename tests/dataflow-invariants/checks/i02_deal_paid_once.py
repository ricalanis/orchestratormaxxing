#!/usr/bin/env python3
"""I02 — money and hours.

Flow: POST /api/crm/deals/{id}/paid -> crm.mark_deal_paid -> crm._mark_money ->
deals.paid_at + deals.paid_amount + one `deal_paid` row in deal_events.

Real boundary: two separate processes write one SQLite file. The schedule is
forced, never hoped for: each process stops between the "already paid?" read
and the stamp until the other has made the same read.
"""
import json
import os
import subprocess
import sys
import time

import dfi

ID = "I02"
INVARIANT = "a deal is collected once: of two simultaneous 'paid' calls one wins, and one payment event is recorded"
DEAL = "deal_fx"


def child(n: str, amount: str) -> None:
    dfi.orch_db(create=False)
    from dashboard import crm
    real_now = crm._now
    state = {"first": True}

    def now_at_barrier():
        # _mark_money calls _now() right after the read and before the stamp.
        if state["first"]:
            state["first"] = False
            (dfi.SBX / f"read.{n}").touch()
            other = dfi.SBX / f"read.{'b' if n == 'a' else 'a'}"
            deadline = time.monotonic() + 8
            while not other.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
        return real_now()

    crm._now = now_at_barrier
    print(json.dumps(crm.mark_deal_paid(DEAL, float(amount))))


if len(sys.argv) > 1:
    child(sys.argv[1], sys.argv[2])
    sys.exit(0)

path = dfi.orch_db()
dfi.orch_migrate()
dfi.x(path, "INSERT INTO accounts (id, name, created_at) VALUES ('acc_fx', 'Fixture SA', 1)")
dfi.x(path, "INSERT INTO deals (id, account_id, title, stage, value, currency, created_at, "
            "updated_at, invoiced_at) VALUES (?, 'acc_fx', 'Fixture deal', 'won', 100000, 'MXN', 1, 1, 1)",
      DEAL)

procs = [subprocess.Popen([sys.executable, __file__, n, amt], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, env=dict(os.environ))
         for n, amt in (("a", "100000"), ("b", "90000"))]
outs = [p.communicate(timeout=20) for p in procs]

problems = []
results = []
for (out, err), p in zip(outs, procs):
    if p.returncode != 0:
        problems.append(f"writer crashed (exit {p.returncode}): {err.strip()[-300:]}")
        continue
    results.append(json.loads(out.strip().splitlines()[-1]))

statuses = sorted(r.get("status", "?") for r in results)
events = dfi.q(path, "SELECT payload FROM deal_events WHERE deal_id = ? AND kind = 'deal_paid'", DEAL)
row = dfi.q(path, "SELECT paid_at, paid_amount FROM deals WHERE id = ?", DEAL)[0]

if statuses != ["already_deal_paid", "deal_paid"]:
    problems.append(f"both calls answered {statuses}; exactly one may answer 'deal_paid'")
if len(events) != 1:
    problems.append(f"{len(events)} deal_paid events recorded for one deal, expected 1")
if not row["paid_at"]:
    problems.append("no payment was stamped at all")
winners = [r for r in results if r.get("status") == "deal_paid"]
if len(winners) == 1 and row["paid_amount"] != winners[0].get("paid_amount"):
    problems.append(f"stored paid_amount {row['paid_amount']} is not the winning call's "
                    f"{winners[0].get('paid_amount')}")

dfi.finish(ID, INVARIANT, problems)
