#!/usr/bin/env python3
"""I01 — money and hours.

Flow: POST /api/consulting-time -> consulting_time.create_manual -> row in
consulting_time_entries -> consulting_time.get_project_ledger -> the today,
week and month tiles on the project page.

The page shows the project's 50 most recently created entries. The defect this
catches: the three totals were summed over that page, so any hour whose entry
was created before the 50 newest ones vanished from the tiles — a month of
short entries, or one afternoon spent backfilling an earlier month.

Real boundary: a SQLite file on disk, written and read by the project's own
functions.
"""
import dfi

ID = "I01"
INVARIANT = "an hour logged once counts once in the day, week and month totals, however many entries the page shows"

path = dfi.orch_db()
dfi.orch_migrate()
from dashboard import consulting_time as ct  # noqa: E402

dfi.x(path, "INSERT INTO projects (id, slug, name, created_at) VALUES ('proj_fx','fx','Fixture',1)")
TODAY = "2026-12-16"                      # a Wednesday; week = Dec 14..20
# A plausible month: three half-hour entries a working day, Dec 1..15 ...
for day in range(1, 16):
    for n in range(3):
        ct.create_manual("proj_fx", f"2026-12-{day:02d}", 30, f"fixture {day}-{n}")
# ... two entries today ...
ct.create_manual("proj_fx", TODAY, 60, "fixture today a")
ct.create_manual("proj_fx", TODAY, 90, "fixture today b")
# ... then an evening of backfilling November, created last, so these twenty
# are the newest rows and push December's first entries off the page.
for n in range(20):
    ct.create_manual("proj_fx", "2026-11-30", 30, f"fixture backfill {n}")
# A running timer is not completed time and must stay out of every total.
ct.start_timer("proj_fx", "fixture running timer")


def stored(first, last):
    return dfi.q(path, "SELECT COALESCE(SUM(duration_seconds),0) AS s FROM consulting_time_entries "
                       "WHERE project_id='proj_fx' AND duration_seconds IS NOT NULL "
                       "AND work_date BETWEEN ? AND ?", first, last)[0]["s"]


truth = {
    "today_seconds": stored(TODAY, TODAY),
    "week_seconds": stored("2026-12-14", "2026-12-20"),
    "month_seconds": stored("2026-12-01", "2026-12-31"),
}
problems = []
if truth != {"today_seconds": 9000, "week_seconds": 9000 + 6 * 1800,
             "month_seconds": 9000 + 45 * 1800}:
    problems.append(f"fixture is wrong: stored totals are {truth}")

for limit in (5, 50, 200):
    led = ct.get_project_ledger("proj_fx", today=TODAY, limit=limit)
    if len(led["entries"]) != min(limit, 67):
        problems.append(f"limit={limit}: page holds {len(led['entries'])} entries, "
                        f"expected {min(limit, 67)}")
    for key, want in truth.items():
        got = led["summary"][key]
        if got != want:
            problems.append(f"limit={limit}: {key} shows {got / 3600:.1f} h, "
                            f"the table holds {want / 3600:.1f} h")

dfi.finish(ID, INVARIANT, problems)
