"""End-to-end: the SharePoint location and the saved column order.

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
from io import BytesIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from openpyxl import load_workbook  # noqa: E402

from app.config import ADMIN_KEY  # noqa: E402

USER = {"email": "settings.tester@tdsynnex.com", "name": "Settings Tester", "role": "SE"}
WORK = Path(tempfile.mkdtemp(prefix="settings_api_"))
failures: list[str] = []


def check(condition, message):
    if not condition:
        failures.append(message)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(port, method, path, body=None, admin=False, raw=False):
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
            data = r.read()
            return data if raw else json.loads(data.decode())
    except urllib.error.HTTPError as e:
        return {"__error__": e.code, "detail": json.loads(e.read().decode()).get("detail")}


def export_header(port) -> list[str]:
    data = call(port, "GET", "/reports/GL/2026Q4/export?sheet=NA_GL", raw=True)
    ws = load_workbook(BytesIO(data)).worksheets[0]
    return [c.value for c in ws[1] if c.value]


def run(port):
    call(port, "POST", "/users", USER, admin=True)

    # ---- column order ------------------------------------------------------------
    # The database is a copy of the real one, which may hold a saved layout.
    start = call(port, "DELETE", "/settings/columns")
    default = [c["field"] for c in start["default_columns"]]
    check(not start["columns_saved"] and [c["field"] for c in start["columns"]] == default,
          "a fresh database should use the standard order")
    standard_header = export_header(port)

    custom = [f for f in default if f != "developer"]
    custom.insert(0, "developer")
    check(call(port, "PUT", "/settings/columns", {"fields": custom[:-1]})
          .get("__error__") == 400, "an order missing a column was accepted")
    # Widths are a per-browser view setting: the server takes none.
    check(call(port, "PUT", "/settings/columns", {"widths": {"summary": 600}})
          .get("__error__") == 422, "a widths-only save was accepted")
    # No identity needed: anyone looking at the dashboard may arrange it.
    anon = call(port, "PUT", "/settings/columns", {"fields": custom})
    check(anon.get("columns_saved") and anon["columns"][0]["field"] == "developer",
          f"an order saved without an identity was refused: {anon}")
    saved = call(port, "PUT", "/settings/columns",
                 {"author_email": USER["email"], "fields": custom, "widths": {"summary": 600}})
    check(saved["columns"][0]["field"] == "developer", "the order was lost")
    check("column_widths" not in saved, f"widths came back from the server: {saved}")
    check(saved["columns_updated_by"] == USER["name"], f"who saved is not shown: {saved}")
    header = export_header(port)
    check(header[0] == "Developer" and sorted(header) == sorted(standard_header),
          f"the export should follow the saved order: {header[:4]}")
    data = call(port, "GET", "/reports/GL/2026Q4/export?sheet=NA_GL", raw=True)
    ws = load_workbook(BytesIO(data)).worksheets[0]
    letter = {c.value: c.column_letter for c in ws[1] if c.value}
    summary_width = ws.column_dimensions[letter["Summary"]].width
    check(summary_width == 55, f"the export should keep the standard Summary width: {summary_width}")
    reset = call(port, "DELETE", "/settings/columns")
    check(not reset["columns_saved"] and export_header(port) == standard_header, "reset did not restore")
    print(f"columns: order saved without sign-in, used by exports, widths ignored; reset restores {standard_header[:2]}")

    # ---- SharePoint location -------------------------------------------------------
    # Each PC sets its own: no passphrase, and saved as given, not checked.
    url = "https://example.sharepoint.com/sites/Team/Shared%20Documents/{quarter}"
    missing = WORK / "not-synced-yet"
    early = call(port, "PUT", "/settings/sharepoint", {"web_url": url, "local_dir": f'"{missing}"'})
    check(early.get("sharepoint_web_url") == url and early.get("sharepoint_dir") == str(missing),
          f"the link and a not-yet-synced folder should be saved as given: {early}")
    check(early.get("sharepoint_folder_found") is None, "a folder that is not there was reported found")
    folder = WORK / "GL_BL"
    (folder / "2026Q4" / "Updated").mkdir(parents=True)
    saved = call(port, "PUT", "/settings/sharepoint", {"web_url": url, "local_dir": str(folder)})
    check(saved.get("sharepoint_folder_found") == str(folder), f"SharePoint folder not used: {saved}")
    listing = call(port, "GET", "/sharepoint/GL/2026Q4")
    check(listing.get("web_url") == url.format(quarter="2026Q4"), f"web link not used: {listing.get('web_url')}")
    check(listing.get("folder") == str(folder / "2026Q4" / "Updated") and listing.get("found"),
          f"the saved folder should be the one used: {listing.get('folder')}")
    back = call(port, "PUT", "/settings/sharepoint", {"web_url": "", "local_dir": ""})
    check(back["sharepoint_web_url"] == back["sharepoint_web_url_default"] and back["sharepoint_dir"] == "",
          "reset should bring the defaults back")
    print("sharepoint: no passphrase, saved as given (even before it syncs), used by the Updater")

    # ---- the blank template ----------------------------------------------------------
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/reports/GL/2027Q1/template", timeout=60) as r:
        disposition = r.headers.get("Content-Disposition", "")
        book = load_workbook(BytesIO(r.read()))
    check('filename="GL_2027Q1_updated_' in disposition,
          f"the template should be named the way the folder scan expects: {disposition}")
    tabs = [ws.title for ws in book.worksheets if ws.title != "about"]
    check(tabs == ["Q1_NA_GL_Priority_List", "Q1_LAC_GL_Priority_List"], f"GL template tabs: {tabs}")
    check(all(book[t].max_row == 1 for t in tabs), "the template should have headers only")
    check([c.value for c in book[tabs[0]][1]][:2] == standard_header[:2], "template header is not the layout")
    data = call(port, "GET", "/reports/AR_GL/2027Q1/template", raw=True)
    six = [ws.title for ws in load_workbook(BytesIO(data)).worksheets if ws.title != "about"]
    check(len(six) == 6, f"AR_GL should have all six region tabs: {six}")
    check(call(port, "GET", "/reports/XX/2027Q1/template").get("__error__") == 404, "unknown report accepted")
    print(f"template: {tabs} headers only, AR_GL has {len(six)} tabs")


def main():
    if not ADMIN_KEY:
        print("ADMIN_KEY is not set in backend/.env; it is needed to add the test user")
        return 1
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
    print("\nPASS: the SharePoint location and the column order can be changed and are used")
    return 0


if __name__ == "__main__":
    sys.exit(main())
