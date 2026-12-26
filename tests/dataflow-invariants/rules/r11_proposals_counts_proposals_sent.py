#!/usr/bin/env python3
"""R11 (question 11). Candidate rule, not ratified.

The proposal ledger records a send only through `record_send`, after the
packet was registered and verified. The check drives that real path and the
real stage moves, then compares the weekly scorecard's "proposals" figure
with the number of sends it recorded.
"""
import dfi
import fx
import rules

RULE = "Proposals counts proposals sent, not stage moves"


def _send(deal_id: str, revision: int = 1) -> None:
    from dashboard import commercial_proposals as cp
    packet = fx.ok(cp.register_packet(deal_id, revision, "ws", "ws/manifest.json",
                                      "ws/propuesta.md"), "ok", "register_packet")
    pid = packet["proposal"]["id"]
    fx.ok(cp.verify_packet(pid, "ws/paquete.zip", "a" * 64, "b" * 64, "recibo"),
          "ok", "verify_packet")
    sent = fx.ok(cp.record_send(pid, "email", f"evidencia-{revision}", f"llave-{revision}"),
                 "ok", "record_send")
    rules.need(sent.get("created") is True, f"record_send did not create a send: {sent}")


def _proposals_this_week(path):
    from dashboard import growth
    shown = next(k["value"] for k in growth.scorecard()["kpis"] if k["key"] == "proposals")
    sends = dfi.q(path, "SELECT COUNT(*) AS n FROM commercial_proposal_sends")[0]["n"]
    return shown, sends


def control():
    # One move into the proposal stage and one recorded send: both counts are 1.
    crm, path = fx.crm_db()
    d = fx.deal(crm, fx.account(crm), "Propuesta única", 80_000, stage="qualified")
    fx.ok(crm.update_deal(d, stage="proposal"), "updated", "update_deal(proposal)")
    _send(d)
    shown, sends = _proposals_this_week(path)
    rules.need(sends == 1, f"the fixture recorded {sends} sends, not 1")
    return [rules.measure("proposals on the weekly scorecard after one stage move and "
                          "one recorded send", shown, sends)]


def moved_into_proposal_twice_sent_once():
    crm, path = fx.crm_db()
    d = fx.deal(crm, fx.account(crm), "Propuesta revisada", 80_000, stage="qualified")
    for stage in ("proposal", "qualified", "proposal"):
        fx.ok(crm.update_deal(d, stage=stage), "updated", f"update_deal({stage})")
    _send(d)
    shown, sends = _proposals_this_week(path)
    rules.need(sends == 1, f"the fixture recorded {sends} sends, not 1")
    return [rules.measure("proposals on the weekly scorecard after the deal entered the "
                          "proposal stage twice and one proposal was sent", shown, sends)]


def sent_without_a_stage_move():
    crm, path = fx.crm_db()
    d = fx.deal(crm, fx.account(crm), "Propuesta directa", 80_000, stage="proposal")
    _send(d)
    shown, sends = _proposals_this_week(path)
    rules.need(sends == 1, f"the fixture recorded {sends} sends, not 1")
    return [rules.measure("proposals on the weekly scorecard after one proposal was sent "
                          "for a deal created directly in the proposal stage", shown, sends)]


if __name__ == "__main__":
    rules.main("R11", RULE, control, {
        "moved_into_proposal_twice_sent_once": moved_into_proposal_twice_sent_once,
        "sent_without_a_stage_move": sent_without_a_stage_move,
    })
