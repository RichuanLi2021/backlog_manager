"""End-to-end: the Statistics tab's capacity plan.

Self-contained: starts its own API on a free port against a copy of the database, so
nothing reaches the real database or a server already running. No Jira needed.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from app.config import ADMIN_KEY  # noqa: E402

KIND, QUARTER, NEXT = "GL", "2026Q4", "2027Q1"
USER = {"email": "capacity.tester@tdsynnex.com", "name": "Capacity Tester", "role": "TPM"}
failures: list[str] = []


def check(condition, message):
    if not condition:
        failures.append(message)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(port, method, path, body=None, admin=False):
    headers = {"Content-Type": "application/json"}
    if admin:
        headers["X-Admin-Key"] = ADMIN_KEY
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api{path}",
        method=method,
        headers=headers,
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"__error__": e.code, "detail": json.loads(e.read().decode()).get("detail")}


def run(port) -> int:
    import sqlite3

    call(port, "POST", "/users", USER, admin=True)
    db = sqlite3.connect(WORK / "copy.db")

    # ---- the default plan: 7 x 8 x 5 x 4 x 3 = 3360 h, 80% = 2688 h --------------
    view = call(port, "GET", f"/reports/{KIND}/{QUARTER}/capacity")
    check(view.get("gross_hours") == 3360 and view.get("capacity_hours") == 2688,
          f"default plan should be 3360 h gross, 2688 h committable: {view}")
    check(not view["saved"] and view["inherited_from"] is None, "default plan reported as saved")

    want = {}
    for region, hours in db.execute(
        "select region, sum(est_h) from backlog_snapshots where report_kind=? and quarter=? "
        "and archived=0 group by region", (KIND, QUARTER)
    ):
        want[region] = round(hours or 0, 1)
    got = {r["region"]: r["est_hours"] for r in view["regions"]}
    # Routine releases are excluded on read, so the platform can only book less.
    check(set(got) >= {"NA", "LAC"}, f"both regions should be listed: {got}")
    check(all(got[r] <= want.get(r, 0) + 0.05 for r in got), f"booked {got} vs database {want}")
    check(abs(view["committed_hours"] - sum(got.values())) < 0.1, "committed is not the sum of regions")
    check(abs(view["remaining_hours"] - (2688 - view["committed_hours"])) < 0.1, "remaining is wrong")
    print(f"default: 2688 h to commit; booked NA {got.get('NA')} h, LAC {got.get('LAC')} h, "
          f"left {view['remaining_hours']} h")

    # ---- editing needs a group member ---------------------------------------------
    plan = {"developers": 6, "hours_per_day": 8, "days_per_week": 5, "weeks_per_month": 4,
            "months": 3, "efficiency": 0.75}
    refused = call(port, "PUT", f"/reports/{KIND}/{QUARTER}/capacity",
                   {"author_email": "nobody@example.com", "settings": plan})
    check(refused.get("__error__") == 404, f"a non-member saved a plan: {refused}")
    bad = call(port, "PUT", f"/reports/{KIND}/{QUARTER}/capacity",
               {"author_email": USER["email"], "settings": {**plan, "efficiency": 80}})
    check(bad.get("__error__") == 422, f"efficiency 80 (not 0.8) should be refused: {bad}")

    saved = call(port, "PUT", f"/reports/{KIND}/{QUARTER}/capacity",
                 {"author_email": USER["email"], "settings": plan})
    check(saved.get("saved") and saved["gross_hours"] == 2880 and saved["capacity_hours"] == 2160,
          f"6 developers at 75% should be 2880 h / 2160 h: {saved}")
    check(saved["updated_by"] == USER["name"], f"author not recorded: {saved.get('updated_by')}")

    # ---- the next quarter starts from it; another report does not --------------------
    nxt = call(port, "GET", f"/reports/{KIND}/{NEXT}/capacity")
    check(nxt["inherited_from"] == QUARTER and nxt["capacity_hours"] == 2160,
          f"{NEXT} should carry the {QUARTER} plan over: {nxt}")
    ar = call(port, "GET", f"/reports/AR/{QUARTER}/capacity")
    check(ar["capacity_hours"] == 2688, f"the GL plan leaked into AR: {ar['capacity_hours']}")

    reset = call(port, "DELETE",
                 f"/reports/{KIND}/{QUARTER}/capacity?author_email={USER['email']}")
    check(not reset["saved"] and reset["capacity_hours"] == 2688, f"reset did not restore: {reset}")
    check(call(port, "GET", f"/reports/XX/{QUARTER}/capacity").get("__error__") == 404,
          "unknown report kind accepted")
    print("edit: members only, bad input refused, carried to the next quarter, reset restores")

    # ---- on the sheets: remove a backlog, restore it ---------------------------------
    booked = lambda: call(port, "GET", f"/reports/{KIND}/{QUARTER}/capacity")["committed_hours"]  # noqa: E731
    items = lambda: {r["key"]: r for r in call(port, "GET", f"/reports/{KIND}/{QUARTER}")["items"]}  # noqa: E731
    base = booked()
    rows = items()
    live = max((r for r in rows.values() if not r["archived"]), key=lambda r: r["est_h"])
    path = f"/reports/{KIND}/{QUARTER}/backlogs/{live['key']}/flags"
    check(call(port, "PUT", path, {"author_email": "nobody@example.com", "removed": True})
          .get("__error__") == 404, "a non-member removed a backlog")
    flags = call(port, "PUT", path, {"author_email": USER["email"], "removed": True})
    check(flags.get("removed") is True, f"remove did not take: {flags}")
    check(items()[live["key"]]["removed"], "the sheet view should still list it, flagged removed")
    check(abs(booked() - (base - live["est_h"])) < 0.1,
          f"removing {live['key']} ({live['est_h']} h) did not lower booked hours")
    call(port, "PUT", path, {"author_email": USER["email"], "removed": False})
    check(not items()[live["key"]]["removed"] and abs(booked() - base) < 0.1, "restore did not undo")

    # ---- the stale tag: set by hand, cleared, and an override left empty is dropped ----
    flags = call(port, "PUT", path, {"author_email": USER["email"], "stale": True})
    check(flags["archived"] and flags["stale_override"] is True and not flags["jira_archived"],
          f"marking stale did not take: {flags}")
    check(items()[live["key"]]["archived"] and abs(booked() - (base - live["est_h"])) < 0.1,
          "a backlog tagged stale should show stale and not be booked")
    call(port, "PUT", path, {"author_email": USER["email"], "follow_jira": True})
    check(abs(booked() - base) < 0.1, "clearing the stale tag did not restore the count")
    left = db.execute("select count(*) from backlog_overrides where key=?", (live["key"],)).fetchone()[0]
    check(left == 0, "an override with nothing left in it should be removed")

    stale = next((r for r in rows.values() if r["archived"]), None)
    if stale:
        spath = f"/reports/{KIND}/{QUARTER}/backlogs/{stale['key']}/flags"
        flags = call(port, "PUT", spath, {"author_email": USER["email"], "stale": False})
        check(not flags["archived"] and flags["jira_archived"], f"keeping it live failed: {flags}")
        check(abs(booked() - (base + stale["est_h"])) < 0.1,
              f"{stale['key']} kept live should add its {stale['est_h']} h")
        call(port, "PUT", spath, {"author_email": USER["email"], "follow_jira": True})
        check(items()[stale["key"]]["archived"], "follow Jira should make it stale again")
    check(call(port, "PUT", f"/reports/{KIND}/{QUARTER}/backlogs/NOPE-1/flags",
               {"author_email": USER["email"], "removed": True}).get("__error__") == 404,
          "an unknown backlog was accepted")
    print(f"sheets: remove/restore {live['key']} ({live['est_h']} h), stale set and cleared"
          + (f", Jira-stale {stale['key']} kept live and back" if stale else ""))
    return 0


WORK = Path(tempfile.mkdtemp(prefix="capacity_api_"))


def main():
    shutil.copy(HERE / "backlog.db", WORK / "copy.db")
    port = free_port()
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
        cwd=HERE,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{WORK / 'copy.db'}"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            try:
                if call(port, "GET", "/health").get("status") == "ok":
                    break
            except OSError:
                time.sleep(0.5)
        else:
            print("server did not start")
            return 1
        try:
            run(port)
        except Exception as exc:
            failures.append(f"raised {type(exc).__name__}: {exc}")
    finally:
        server.terminate()
        server.wait(timeout=10)
        shutil.rmtree(WORK, ignore_errors=True)
    if failures:
        print("\nFAILURES:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nPASS: capacity is 2688 h by default, booked by region, and editable by members")
    return 0


if __name__ == "__main__":
    sys.exit(main())
