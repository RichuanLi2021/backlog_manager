"""Checks for the spreadsheet updater, run against workbooks built in memory.

The scenario is the one the feature exists for: a report was exported a week ago and
has been worked on since — ranked, commented, highlighted — while Jira moved on. The
refresh has to bring the Jira columns forward and leave everything else alone.
"""
import sys
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.schemas import BacklogRow  # noqa: E402
from app.services import excel_export  # noqa: E402

# Checked against the standard order, whatever order people saved in the UI.
excel_export.standard_columns = lambda: excel_export.COLUMNS
from app.services.spreadsheet_updater import (  # noqa: E402
    LOG_SHEET,
    MARKER_HEADER,
    build_updated_workbook,
    plan_update,
)

failures: list[str] = []

HEADERS = [
    "Rank", "Release", "Release Title", "NDP", "NDP Status", "NDP Deploy Date",
    "Backlog Key", "Summary", "Issue Type", "Status", "Assignee", "Developer",
    "Reporter", "Priority", "Biz Domain", "Req Qtr", "Labels", "Backlog Source",
    "Est h", "Spent h", "UAT ETA", "PROD ETA", "Comments",
]
COL = {name: i + 1 for i, name in enumerate(HEADERS)}


def by_header(ws) -> dict:
    """Columns of a written tab by title. The standard layout moves them, so the
    input's positions say nothing about where a column ends up."""
    return {c.value: c.column for c in ws[1] if c.value}
HIGHLIGHT = PatternFill("solid", fgColor="FFFF00")


def check(condition, message):
    if not condition:
        failures.append(message)
    return condition


def row(key, **over) -> BacklogRow:
    base = dict(
        id=abs(hash(key)) % 10000, sheet="NA_GL", region="NA", domain="GL", key=key,
        release="REL-25591", release_title="Release one", ndp="NDP-7539",
        ndp_status="Open", ndp_deploy_date="N/A", summary=f"Summary for {key}",
        issue_type="Backlog", status="20-RequirementCompleted", assignee="Karl Li",
        reporter="B Person", priority="Medium", biz_domain="GL", req_qtr="2026Q3",
        labels="", backlog_source="", est_h=0.0, spent_h=0.0, archived=False,
        rank=0, developer="", uat_eta="", prod_eta="", comments="",
    )
    return BacklogRow(**{**base, **over})


def week_old_export() -> bytes:
    """What people have been working in: three backlogs, ranked, commented, highlighted."""
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("NA_GL")
    ws.append(HEADERS)
    ws.append([
        1, "REL-25591", "Release one", "NDP-7539", "Open", "N/A",
        "CISGL-2451", "Summary for CISGL-2451", "Backlog", "20-RequirementCompleted",
        "Karl Li", "Ann Lee", "B Person", "Medium", "GL", "2026Q3", "", "", 8, 2,
        "2026-09-15", "2026-10-01", "TPM: must ship first",
    ])
    ws.append([
        2, "REL-25591", "Release one", "NDP-7539", "Open", "N/A",
        "CISGL-2466", "Summary for CISGL-2466", "Backlog", "20-RequirementCompleted",
        "Karl Li", "", "B Person", "Medium", "GL", "2026Q3", "", "", 0, 0,
        "", "", "waiting on vendor",
    ])
    ws.append([
        3, "REL-25591", "Release one", "NDP-7539", "Open", "N/A",
        "CISGL-9999", "Dropped requirement", "Backlog", "20-RequirementCompleted",
        "Karl Li", "", "B Person", "Medium", "GL", "2026Q3", "", "", 0, 0,
        "", "", "stakeholder asked for this",
    ])
    # Somebody highlighted the row they care about, in Excel, by hand.
    for column in range(1, len(HEADERS) + 1):
        ws.cell(row=2, column=column).fill = HIGHLIGHT

    about = wb.create_sheet("about")
    about.append(["Report", "GL - 2026Q3"])
    about.append(["Jira last updated", "2026-08-06 09:58:12"])

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def current_backlog() -> list[BacklogRow]:
    """A week later: statuses moved, an NDP was approved, one was raised, one dropped."""
    return [
        row("CISGL-2451", status="60-AccurateEstDone", ndp_status="QC Approved",
            ndp_deploy_date="2026-09-30", est_h=12.0, spent_h=4.0),
        row("CISGL-2466", status="50-BacklogAccepted"),
        # Raised after the file was exported, so the file has never seen it.
        row("CISGL-2556", summary="Late-breaking requirement", status="10-Placeholder"),
    ]


def test_plan_reports_the_week_of_movement():
    plan = plan_update(
        week_old_export(), "GL_2026Q3.xlsx", current_backlog(), "GL", "2026Q3", None
    )
    moved = {(c.key, c.field): c for c in plan.changes}

    check(plan.sheets[0].resolved_to == "NA_GL", f"sheet not resolved: {plan.sheets}")
    check(moved[("CISGL-2451", "status")].in_file == "20-RequirementCompleted",
          "old status not read from the file")
    check(moved[("CISGL-2451", "status")].current == "60-AccurateEstDone",
          "new status not read from the platform")
    check(moved[("CISGL-2451", "ndp_status")].current == "QC Approved", "NDP status missed")
    check(("CISGL-2451", "est_h") in moved, "hours change missed")
    check(("CISGL-2466", "status") in moved, "second status change missed")
    check(("CISGL-2466", "ndp_status") not in moved, "unchanged NDP status was flagged")

    check([n.key for n in plan.new_rows] == ["CISGL-2556"],
          f"backlog raised since the export not found: {plan.new_rows}")
    check([(g.key, g.reason) for g in plan.gone_rows] == [
        ("CISGL-9999", "not in this report any more")
    ], f"dropped backlog not flagged: {plan.gone_rows}")
    check(plan.unchanged_cells > 20, f"unchanged cells not counted: {plan.unchanged_cells}")
    check(plan.field_counts.get("status") == 2, f"field counts wrong: {plan.field_counts}")
    print(f"plan: {len(plan.changes)} cells stale, {len(plan.new_rows)} new, "
          f"{len(plan.gone_rows)} gone, {plan.unchanged_cells} already current")


def test_progress_counts_file_against_now():
    """The file has three backlogs in 20-; a week on, Jira has them spread out."""
    # One NDP has one status in a real sync, so every row under NDP-7539 agrees here.
    current = [
        row.model_copy(update={"ndp_status": "QC Approved"}) for row in current_backlog()
    ]
    plan = plan_update(week_old_export(), "GL_2026Q3.xlsx", current, "GL", "2026Q3", None)
    got = {c.status: (c.in_file, c.now) for c in plan.progress.backlogs}
    want = {
        "10-Placeholder": (0, 1),           # CISGL-2556, raised since
        "20-RequirementCompleted": (3, 0),  # all three, back then
        "50-BacklogAccepted": (0, 1),       # CISGL-2466 moved on
        "60-AccurateEstDone": (0, 1),       # CISGL-2451 moved on
    }
    check(got == want, f"backlog progress wrong: {got}")
    check([c.status for c in plan.progress.backlogs] == sorted(want),
          "statuses should run in workflow order, 10- before 20- before 50-")
    check(plan.progress.backlogs_in_file == 3 and plan.progress.backlogs_now == 3,
          f"totals wrong: {plan.progress.backlogs_in_file} / {plan.progress.backlogs_now}")
    ndps = {c.status: (c.in_file, c.now) for c in plan.progress.ndps}
    check(ndps == {"Open": (1, 0), "QC Approved": (0, 1)},
          f"NDP progress should count NDP-7539 once, Open then QC Approved now: {ndps}")
    print(f"progress: 20- 3 then 0; 10-/50-/60- one each now; NDP-7539 Open -> QC Approved")


def test_a_repeated_priority_tab_is_not_counted_twice():
    """Working files repeat NA_GL as a reordered priority-list tab: same backlogs."""
    wb = load_workbook(BytesIO(week_old_export()))
    copy = wb.copy_worksheet(wb["NA_GL"])
    copy.title = "Q4_NA_GL_Priority_List"
    buffer = BytesIO()
    wb.save(buffer)
    current = [r.model_copy(update={"ndp_status": "QC Approved"}) for r in current_backlog()]
    plan = plan_update(buffer.getvalue(), "GL.xlsx", current, "GL", "2026Q3", None)
    # Beside a priority-list tab, NA_GL is a frozen record: only the copy is worked on.
    check([(s.name, s.resolved_to) for s in plan.sheets] == [("Q4_NA_GL_Priority_List", "NA_GL")],
          f"only the priority tab should be active, read as NA_GL: {plan.sheets}")
    check(any(i.startswith("NA_GL (kept as a record") for i in plan.sheets_ignored),
          f"NA_GL should be reported as kept as a record: {plan.sheets_ignored}")
    check(plan.progress.backlogs_in_file == 3,
          f"3 backlogs, not {plan.progress.backlogs_in_file}: the copy tab was double-counted")
    check(plan.progress.backlogs_now == 3, f"now double-counted: {plan.progress.backlogs_now}")
    print("priority tab beside NA_GL: only the priority tab worked on, 3 backlogs counted")


def test_refresh_keeps_every_edit_and_the_highlight():
    updated, plan = build_updated_workbook(
        week_old_export(), "GL_2026Q3.xlsx", current_backlog(), "GL", "2026Q3", None
    )
    wb = load_workbook(BytesIO(updated))
    ws = wb["NA_GL"]
    COL = by_header(ws)  # noqa: N806
    check("IT Comment" in COL and "Comments" not in COL and "TPM Comment" in COL,
          f"Comments should have become IT Comment beside a new TPM Comment: {list(COL)}")
    by_key = {ws.cell(row=r, column=COL["Backlog Key"]).value: r for r in range(2, ws.max_row + 1)}

    first = by_key["CISGL-2451"]
    check(ws.cell(row=first, column=COL["Status"]).value == "60-AccurateEstDone",
          "status was not refreshed")
    check(ws.cell(row=first, column=COL["NDP Status"]).value == "QC Approved",
          "NDP status was not refreshed")
    check(ws.cell(row=first, column=COL["Est h"]).value == 12.0, "hours were not refreshed")

    # Everything a person put in the file has to come back untouched.
    check(ws.cell(row=first, column=COL["Rank"]).value == 1, "rank was overwritten")
    check(ws.cell(row=first, column=COL["IT Comment"]).value == "TPM: must ship first",
          "comment was overwritten")
    check(ws.cell(row=first, column=COL["Developer"]).value == "Ann Lee",
          "developer was overwritten")
    check(ws.cell(row=first, column=COL["UAT ETA"]).value == "2026-09-15",
          "UAT ETA was overwritten")
    check(ws.cell(row=first, column=COL["IT Comment"]).fill.fgColor.rgb == "00FFFF00",
          "the highlight did not survive the round trip")

    gone = by_key["CISGL-9999"]
    marker = next(c.column for c in ws[1] if c.value == MARKER_HEADER)
    check("not in this report" in (ws.cell(row=gone, column=marker).value or ""),
          "dropped backlog was not flagged in the sheet")
    check(ws.cell(row=gone, column=COL["IT Comment"]).value == "stakeholder asked for this",
          "a dropped row lost its comment")

    added = by_key.get("CISGL-2556")
    check(added is not None, "the new backlog was not appended")
    if added:
        check(ws.cell(row=added, column=COL["Summary"]).value == "Late-breaking requirement",
              "appended row has no summary")
        check(ws.cell(row=added, column=COL["Status"]).value == "10-Placeholder",
              "appended row has no status")
        check(not ws.cell(row=added, column=COL["IT Comment"]).value,
              "appended row invented a comment")
        check("new since" in (ws.cell(row=added, column=marker).value or ""),
              "appended row was not marked as new")

    log = wb[LOG_SHEET]
    entries = [r for r in log.iter_rows(values_only=True) if r[0] == "NA_GL"]
    check(len(entries) == len(plan.changes) + 1, f"log has {len(entries)} rows for "
          f"{len(plan.changes)} changes plus one addition")
    check(wb["about"].cell(row=2, column=2).value != "2026-08-06 09:58:12",
          "the about sheet still claims the old timestamp")
    print(f"refresh: {len(plan.changes)} cells rewritten, highlight and edits intact, "
          f"log has {len(entries)} entries")


def test_only_chosen_columns_are_touched():
    updated, _ = build_updated_workbook(
        week_old_export(), "GL_2026Q3.xlsx", current_backlog(), "GL", "2026Q3", None,
        fields=("status",), add_new=False, flag_gone=False,
    )
    ws = load_workbook(BytesIO(updated))["NA_GL"]
    COL = by_header(ws)  # noqa: N806
    check(ws.cell(row=2, column=COL["Status"]).value == "60-AccurateEstDone",
          "chosen column was not refreshed")
    check(ws.cell(row=2, column=COL["NDP Status"]).value == "Open",
          "an unchosen column was refreshed anyway")
    check(ws.cell(row=2, column=COL["Est h"]).value == 8, "hours changed despite not being chosen")
    keys = [ws.cell(row=r, column=COL["Backlog Key"]).value for r in range(2, ws.max_row + 1)]
    check("CISGL-2556" not in keys, "a row was appended although add_new was off")
    check(all(c.value != MARKER_HEADER for c in ws[1]), "a marker column appeared unasked")
    print(f"scoped refresh: only Status moved, {len(keys)} rows still in the sheet")


def test_dashboard_values_fill_the_file_but_never_blank_it():
    """Comments typed on the dashboard go into the file; blanks there wipe nothing."""
    from app.services.spreadsheet_layout import USER_FIELDS

    current = current_backlog()
    # CISGL-2466: the dashboard has a developer and a TPM comment, no IT comment.
    current[1] = row("CISGL-2466", status="50-BacklogAccepted", developer="Raj",
                     tpm_comment="ship with 2451", rank=2)
    # CISGL-2556 (new): commented on the dashboard before it reached the file.
    current[2] = row("CISGL-2556", summary="Late-breaking requirement",
                     status="10-Placeholder", comments="new from the dashboard")
    fields = tuple(f for f, _ in excel_export.COLUMNS if f != "key")
    plan = plan_update(week_old_export(), "GL_2026Q3.xlsx", current, "GL", "2026Q3", None,
                       fields, keep_filled=frozenset(USER_FIELDS))
    touched = {(c.key, c.field) for c in plan.changes}
    check(("CISGL-2466", "developer") in touched, f"dashboard developer not planned: {touched}")
    check(("CISGL-2466", "comments") not in touched,
          "a blank dashboard comment was planned over the file's comment")
    check(("CISGL-2451", "developer") not in touched,
          "a blank dashboard developer was planned over the file's Ann Lee")

    updated, _ = build_updated_workbook(
        week_old_export(), "GL_2026Q3.xlsx", current, "GL", "2026Q3", None, fields,
        keep_filled=frozenset(USER_FIELDS),
    )
    ws = load_workbook(BytesIO(updated))["NA_GL"]
    COL = by_header(ws)  # noqa: N806
    by_key = {ws.cell(row=r, column=COL["Backlog Key"]).value: r for r in range(2, ws.max_row + 1)}
    second, first = by_key["CISGL-2466"], by_key["CISGL-2451"]
    check(ws.cell(row=second, column=COL["Developer"]).value == "Raj", "dashboard developer not written")
    check(ws.cell(row=second, column=COL["TPM Comment"]).value == "ship with 2451",
          "dashboard TPM comment not written")
    check(ws.cell(row=second, column=COL["IT Comment"]).value == "waiting on vendor",
          "the file's comment was blanked by an empty dashboard cell")
    check(ws.cell(row=first, column=COL["Developer"]).value == "Ann Lee",
          "the file's developer was blanked by an empty dashboard cell")
    check(ws.cell(row=first, column=COL["UAT ETA"]).value == "2026-09-15",
          "the file's UAT ETA was blanked by an empty dashboard cell")
    added = by_key.get("CISGL-2556")
    check(added is not None and ws.cell(row=added, column=COL["IT Comment"]).value
          == "new from the dashboard", "a new row did not carry its dashboard comment")
    print("dashboard values: developer and TPM comment written, file-only text kept")


def test_new_rows_get_every_jira_column():
    """Ticking one column refreshes only that column on existing rows, but a row the
    file has never had is written in full: a key alone tells nobody anything."""
    updated, _ = build_updated_workbook(
        week_old_export(), "GL_2026Q3.xlsx", current_backlog(), "GL", "2026Q3", None,
        fields=("approved_qtr",), add_new=True, flag_gone=False,
    )
    ws = load_workbook(BytesIO(updated))["NA_GL"]
    COL = by_header(ws)  # noqa: N806
    r = next(r for r in range(2, ws.max_row + 1)
             if ws.cell(row=r, column=COL["Backlog Key"]).value == "CISGL-2556")
    check(ws.cell(row=r, column=COL["Summary"]).value == "Late-breaking requirement",
          "a new row was written without its summary")
    check(ws.cell(row=r, column=COL["Status"]).value == "10-Placeholder",
          "a new row was written without its status")
    check(ws.cell(row=2, column=COL["NDP Status"]).value == "Open",
          "an unticked column was refreshed on an existing row")
    print("new rows: written in full even when one column is ticked; existing rows scoped")


def test_the_blank_template_is_filled_by_update():
    """A fresh clone has no spreadsheet: the template (headers and region tabs only)
    is put in the folder, and Update adds every live backlog to the right tab."""
    template = excel_export.build_template("GL", "2027Q1", ["NA_GL", "LAC_GL"])
    blank = load_workbook(BytesIO(template))
    check(blank.sheetnames[:2] == ["Q1_NA_GL_Priority_List", "Q1_LAC_GL_Priority_List"],
          f"template tabs: {blank.sheetnames}")
    check(all(blank[t].max_row == 1 for t in blank.sheetnames[:2]), "the template should hold no rows")
    check([c.value for c in blank[blank.sheetnames[0]][1]] == [t for _, t in excel_export.COLUMNS],
          "the template header should be the standard layout")

    rows = [
        row("CISGL-3001", summary="First NA", status="50-BacklogAccepted", est_h=16.0),
        row("CISGL-3002", summary="Second NA"),
        row("WBRCC-77", sheet="LAC_GL", region="LAC", summary="A LAC one"),
        row("CISGL-3003", summary="Stale one", archived=True),
    ]
    updated, plan = build_updated_workbook(
        template, "GL_2027Q1_updated_2026_12_16.xlsx", rows, "GL", "2027Q1", None
    )
    out = load_workbook(BytesIO(updated))
    keys = {}
    for tab in ("Q1_NA_GL_Priority_List", "Q1_LAC_GL_Priority_List"):
        ws = out[tab]
        col = by_header(ws)
        keys[tab] = {
            ws.cell(row=r, column=col["Backlog Key"]).value: r for r in range(2, ws.max_row + 1)
            if ws.cell(row=r, column=col["Backlog Key"]).value
        }
    na, lac = keys["Q1_NA_GL_Priority_List"], keys["Q1_LAC_GL_Priority_List"]
    check(set(na) == {"CISGL-3001", "CISGL-3002"} and set(lac) == {"WBRCC-77"},
          f"every live backlog should land on its region tab, stale ones left out: {keys}")
    ws = out["Q1_NA_GL_Priority_List"]
    col = by_header(ws)
    first = na.get("CISGL-3001")
    check(first is not None and ws.cell(row=first, column=col["Summary"]).value == "First NA"
          and ws.cell(row=first, column=col["Status"]).value == "50-BacklogAccepted",
          "a template row was written without its details")
    print(f"template: blank tabs filled by Update ({len(plan.new_rows)} added), stale left out")


def test_labels_keep_only_quarters():
    from app.services.jira_sync import split_labels
    for raw, want in (
        ("2027Q1, BR_TAX_REFORM", ("2027Q1", "BR_TAX_REFORM")),
        ("2026Q4,2027Q1", ("2026Q4, 2027Q1", "")),
        ("LAC GL-Portal", ("", "LAC, GL-Portal")),
        ("N/A", ("", "")),
        ("", ("", "")),
        ("2027q1 2027Q1-A ProjX", ("2027q1, 2027Q1-A", "ProjX")),
    ):
        got = split_labels(raw)
        check(got == want, f"split_labels({raw!r}) = {got}, want {want}")
    print("labels: quarter tags stay in Labels, everything else moves to Project Info")


def test_ndp_status_cells_are_painted_by_status():
    """Every NDP Status cell carries its status colour, changed or not."""
    wb = load_workbook(BytesIO(week_old_export()))
    ws = wb["NA_GL"]
    ws.cell(row=3, column=COL["NDP Status"]).fill = PatternFill("solid", fgColor="DDEBF7")  # Open blue
    ws.cell(row=4, column=COL["Summary"]).fill = PatternFill("solid", fgColor="FFFF00")    # someone's own
    buffer = BytesIO()
    wb.save(buffer)
    current = current_backlog()
    current[1] = current[1].model_copy(update={"ndp_status": "Submitted"})  # CISGL-2466 moved on
    updated, _ = build_updated_workbook(buffer.getvalue(), "GL.xlsx", current, "GL", "2026Q3", None)
    out = load_workbook(BytesIO(updated))["NA_GL"]
    col = by_header(out)
    rows = {out.cell(row=r, column=col["Backlog Key"]).value: r for r in range(2, out.max_row + 1)}

    def rgb(key, header):
        c = out.cell(row=rows[key], column=col[header]).fill.fgColor.rgb
        return c[-6:].upper() if isinstance(c, str) else ""

    check(out.cell(row=rows["CISGL-2466"], column=col["NDP Status"]).value == "Submitted",
          "status did not move to Submitted")
    check(rgb("CISGL-2466", "NDP Status") not in ("DDEBF7",),
          "a cell that left Open for Submitted kept Open's blue")
    check(rgb("CISGL-2451", "NDP Status") == "F8CBAD", "QC Approved should be orange-pink")
    check(rgb("CISGL-9999", "NDP Status") == "DDEBF7",
          "an NDP still Open should be painted blue even though nothing changed")
    check(rgb("CISGL-9999", "Summary") == "FFFF00", "someone's own highlight was touched")
    print("NDP Status: unchanged Open painted blue, stale blue cleared, own highlights kept")


def test_backlog_status_cells_are_painted_by_status():
    """Status is coloured by workflow stage, in exports and in files people work in."""
    from app.services.excel_export import build_workbook

    def rgb(cell):
        c = cell.fill.fgColor.rgb
        return c[-6:].upper() if cell.fill.fill_type and isinstance(c, str) else ""

    stages = {
        "10-Placeholder": "EBECF0", "20-RequirementCompleted": "FFDFBA",
        "30-RequirementAccepted": "FFDFBA", "40-SpecDone": "DEEBFF",
        "50-BacklogAccepted": "DEEBFF", "60-AccurateEstDone": "DEEBFF",
        "70-InCoding": "FFD9D5", "80-InTesting": "FFF3A3", "90-UATReady": "DEEBFF",
        "95-Deployed": "E6FBC2", "99-OnHold": "DEEBFF", "100-Done": "E6FBC2", "": "",
    }
    rows = [row(f"CISGL-{i}", status=s) for i, s in enumerate(stages, start=1)]
    exported = build_workbook(rows, [], quarter="2026Q3")
    ws = load_workbook(BytesIO(exported)).worksheets[0]
    col = by_header(ws)
    for r, (status, want) in enumerate(stages.items(), start=2):
        got = rgb(ws.cell(row=r, column=col["Status"]))
        check(got == want, f"exported {status or 'blank'} is {got or 'plain'}, want {want or 'plain'}")
    plan = plan_update(exported, "GL.xlsx", rows, "GL", "2026Q3", None)
    check(plan.cells_to_colour == 0, f"a fresh export has {plan.cells_to_colour} cells to colour")

    # The same file from before Status was coloured: every value current, no colours,
    # and one Status cell with nothing in it that somebody highlighted.
    wb = load_workbook(BytesIO(exported))
    ws = wb.worksheets[0]
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=col["Status"]).fill = PatternFill(fill_type=None)
    ws.cell(row=ws.max_row, column=col["Status"]).fill = HIGHLIGHT
    buffer = BytesIO()
    wb.save(buffer)
    plan = plan_update(buffer.getvalue(), "GL.xlsx", rows, "GL", "2026Q3", None)
    check(not plan.changes, "only colours are missing, yet values are reported as changed")
    check(plan.cells_to_colour == 12, f"{plan.cells_to_colour} cells to colour, want 12")

    # The page sends only the columns with something stale, so not Status here.
    updated, done = build_updated_workbook(
        buffer.getvalue(), "GL.xlsx", rows, "GL", "2026Q3", None, fields=("ndp_deploy_date",))
    out = load_workbook(BytesIO(updated)).worksheets[0]
    check(done.cells_to_colour == 12, f"{done.cells_to_colour} cells coloured, want 12")
    check(rgb(out.cell(row=8, column=col["Status"])) == "FFD9D5", "70-InCoding was not painted")
    check(rgb(out.cell(row=out.max_row, column=col["Status"])) == "FFFF00",
          "a highlight on a status with no colour was touched")
    check(rgb(out.cell(row=8, column=col["Summary"])) == "", "a cell beside Status was painted")
    check(plan_update(updated, "GL.xlsx", rows, "GL", "2026Q3", None).cells_to_colour == 0,
          "an updated file still has cells to colour")

    # A backlog that moves on takes its new stage's colour.
    moved = [r.model_copy(update={"status": "80-InTesting"}) if r.key == "CISGL-7" else r for r in rows]
    updated, _ = build_updated_workbook(updated, "GL.xlsx", moved, "GL", "2026Q3", None)
    out = load_workbook(BytesIO(updated)).worksheets[0]
    check(rgb(out.cell(row=8, column=col["Status"])) == "FFF3A3", "70 to 80 did not turn yellow")
    print("Status: painted by stage in exports and updates, even when no value changed")


def test_status_colours_match_the_pages():
    """Excel and the pages each hold the colours; they must be the same ones."""
    import re
    from pathlib import Path

    from app.services.excel_export import BACKLOG_FILLS

    src = Path(__file__).resolve().parent.parent / "frontend" / "src"
    css = dict(re.findall(r"--(bs-\w+): #(\w{6});", (src / "styles.css").read_text("utf-8")))
    pages = {
        int(stage): css[name].upper()
        for stage, name in re.findall(r"(\d+): '(bs-\w+)'", (src / "backlogStatus.ts").read_text("utf-8"))
    }
    excel = {stage: fill.fgColor.rgb[-6:] for stage, fill in BACKLOG_FILLS.items()}
    check(pages == excel, f"pages {pages} and Excel {excel} disagree")
    print("Status colours: the pages and Excel agree")


def test_routine_releases_are_excluded():
    from app.services.exclusions import excluded_release
    for title in ("Daily Integrity Check in 2026_Q4", "daily integrity check in 2026_Q3",
                  "Kill DW_PROD work", "Kill SP clean-up"):
        check(excluded_release(title), f"{title!r} should be excluded")
    for title in ("GL Integrity Report enhancements", "Skill matrix", "RDS report auto book", "", None):
        check(not excluded_release(title), f"{title!r} should be kept")
    print("exclusions: Daily Integrity Check and Kill releases out, look-alikes kept")


def test_archived_data_never_overwrites_the_file():
    """Jira stopped returning CISGL-2466; the platform still holds its last-seen status.

    That status can be older than the file's: this once turned a 100-Done back into
    20-RequirementCompleted. The row is flagged and left exactly as it is.
    """
    current = current_backlog()
    current[1] = current[1].model_copy(update={"archived": True, "status": "10-Placeholder"})
    updated, plan = build_updated_workbook(week_old_export(), "GL.xlsx", current, "GL", "2026Q3", None)
    check(not [c for c in plan.changes if c.key == "CISGL-2466"],
          f"an archived row was planned for refresh: {[c for c in plan.changes if c.key == 'CISGL-2466']}")
    out = load_workbook(BytesIO(updated))["NA_GL"]
    col = by_header(out)
    row = next(r for r in range(2, out.max_row + 1) if out.cell(row=r, column=col["Backlog Key"]).value == "CISGL-2466")
    check(out.cell(row=row, column=col["Status"]).value == "20-RequirementCompleted",
          "an archived row's stale status was written over the file")
    check("left as it was" in (out.cell(row=row, column=col["Update Status"]).value or ""),
          "the archived row should be noted as left as it was")
    print("archived row: flagged, left exactly as it was")


def test_rows_outside_the_query_are_refreshed_by_key():
    """CISGL-9999 is not in the report at all, but Jira knows it: fetched by key, it moved on."""
    direct = row("CISGL-9999", summary="Dropped requirement", status="100-Done",
                 ndp="NDP-7539", ndp_status="Verified")
    updated, plan = build_updated_workbook(
        week_old_export(), "GL.xlsx", current_backlog(), "GL", "2026Q3", None,
        outside={"CISGL-9999": direct},
    )
    moved = {(c.key, c.field): c.current for c in plan.changes}
    check(moved.get(("CISGL-9999", "status")) == "100-Done", f"status not refreshed by key: {moved}")
    check([o.key for o in plan.outside_rows] == ["CISGL-9999"], f"outside rows: {plan.outside_rows}")
    check("CISGL-9999" not in [g.key for g in plan.gone_rows], "a refreshed row was also listed as gone")
    out = load_workbook(BytesIO(updated))["NA_GL"]
    col = by_header(out)
    r = next(r for r in range(2, out.max_row + 1) if out.cell(row=r, column=col["Backlog Key"]).value == "CISGL-9999")
    check(out.cell(row=r, column=col["Status"]).value == "100-Done", "status not written")
    check(out.cell(row=r, column=col["IT Comment"]).value == "stakeholder asked for this",
          "the row's comment was touched")
    check("refreshed directly from Jira" in (out.cell(row=r, column=col["Update Status"]).value or ""),
          "the row should say it was refreshed directly from Jira")
    last = out.max_row
    width = max(c.column for c in out[1] if c.value)
    for r, c in ((1, 1), (last, width), (2, col["Status"])):
        side = out.cell(row=r, column=c).border
        check(all(getattr(side, s).style == "thin" for s in ("left", "right", "top", "bottom")),
              f"cell ({r},{c}) should have thin borders all round")
    check(out.cell(row=last + 1, column=1).border.bottom.style is None, "border drawn below the table")
    print("outside the query: refreshed by key, noted, comment kept; table bordered")


def test_which_projects_land_in_which_region():
    from app.services.jira_sync import _load_skill
    skill = _load_skill()
    for key, want in (("RPA-2716", "NA"), ("TAX-217", "NA"), ("CISGL-1", "NA"), ("CISAR-1", "NA"),
                      ("WBRCC-3619", "LAC"), ("MCAM-1", "LAC"), ("WMCC-1", "LAC"),
                      ("ITDRIVEN-3870", None), ("KSPE-3293", None), ("MCADM-6", None),
                      ("RPAX-1", None), ("TAXES-1", None)):
        got = skill.infer_region({"key": key, "labels": "2026Q4"})
        check(got == want, f"{key} should be {want}, got {got}")
    # Projects with no rule of their own go by Jira's Request Region.
    for key, region, want in (("GROW-17", "LAC", "LAC"), ("GROW-9", "NA", "NA"),
                              ("JPCIS-1222", "JP", None), ("HYFIN-1560", "Hyve", None),
                              ("MCAM-5", "NA", "LAC"), ("CISGL-5", "LAC", "NA")):
        got = skill.infer_region({"key": key, "labels": "2027Q1 BR_TAX_REFORM", "request_region": region})
        check(got == want, f"{key} with Request Region {region} should be {want}, got {got}")
    cfg = skill.load_config()
    clause = skill.jql_domain_selection(cfg, ["TDS-GL"])
    check('"(SNX) Biz Domain" in ("TDS-GL")' in clause
          and '"Backlog Source" in cascadeOption("Biz", "TDS-GL")' in clause,
          f"domain clause should accept Biz Domain or Backlog Source: {clause}")
    check(skill.should_exclude_record({"key": "ITDRIVEN-3870", "labels": ""}), "ITDRIVEN not excluded")
    print("regions: RPA, TAX NA; WBRCC LAC; GROW by Request Region; ITDRIVEN, KSPE out; "
          "look-alike projects not matched; Backlog Source counts for the domain")


def test_a_file_for_the_wrong_report_says_so():
    plan = plan_update(
        week_old_export(), "GL_2026Q3.xlsx",
        [row("MCAM-1", sheet="LAC_AR"), row("MCAM-2", sheet="LAC_AR")],
        "AR", "2026Q3", None,
    )
    check(plan.sheets[0].resolved_to is None, "an unrelated sheet was matched anyway")
    check(any("could not be matched" in w for w in plan.warnings),
          f"no warning about the mismatch: {plan.warnings}")
    check(plan.changes == [], "changes were proposed for an unmatched sheet")
    print("wrong report: refused to touch the sheet and said why")


def main():
    for test in (
        test_plan_reports_the_week_of_movement,
        test_progress_counts_file_against_now,
        test_a_repeated_priority_tab_is_not_counted_twice,
        test_refresh_keeps_every_edit_and_the_highlight,
        test_only_chosen_columns_are_touched,
        test_dashboard_values_fill_the_file_but_never_blank_it,
        test_new_rows_get_every_jira_column,
        test_the_blank_template_is_filled_by_update,
        test_labels_keep_only_quarters,
        test_ndp_status_cells_are_painted_by_status,
        test_backlog_status_cells_are_painted_by_status,
        test_status_colours_match_the_pages,
        test_routine_releases_are_excluded,
        test_archived_data_never_overwrites_the_file,
        test_rows_outside_the_query_are_refreshed_by_key,
        test_which_projects_land_in_which_region,
        test_a_file_for_the_wrong_report_says_so,
    ):
        try:
            test()
        except Exception as exc:  # a crash is a failure, not a stack trace
            failures.append(f"{test.__name__} raised {type(exc).__name__}: {exc}")

    if failures:
        print("\nFAILURES:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nPASS: a week-old file comes forward on Jira columns and keeps every edit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
