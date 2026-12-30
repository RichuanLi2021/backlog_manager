"""Write a report view to an .xlsx workbook, one worksheet per region sheet."""

from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ..schemas import BacklogRow

# The team's standard layout: Project Info then Priority just before Backlog Key,
# Developer right after it, Labels (quarter tags only), Req Qtr and Approved Qtr right after Summary, Package after Assignee, and the old Comments split into
# IT Comment and TPM Comment. Issue Type and Reporter are no longer part of it. Every
# exported tab and every priority-list tab the Updater rewrites follows it, and the
# on-screen grid too.
COLUMNS: list[tuple[str, str]] = [
    ("rank", "Rank"),
    ("release", "Release"),
    ("release_title", "Release Title"),
    ("ndp", "NDP"),
    ("ndp_status", "NDP Status"),
    ("uat_eta", "UAT ETA"),
    ("prod_eta", "PROD ETA"),
    ("ndp_deploy_date", "NDP Deploy Date"),
    ("project_info", "Project Info"),
    ("priority", "Priority"),
    ("key", "Backlog Key"),
    ("developer", "Developer"),
    ("summary", "Summary"),
    ("labels", "Labels"),
    ("req_qtr", "Req Qtr"),
    ("approved_qtr", "Approved Qtr"),
    ("status", "Status"),
    ("assignee", "Assignee"),
    ("package", "Package"),
    ("biz_domain", "Biz Domain"),
    ("backlog_source", "Backlog Source"),
    ("est_h", "Est h"),
    ("spent_h", "Spent h"),
    ("comments", "IT Comment"),
    ("tpm_comment", "TPM Comment"),
]



def standard_columns() -> list[tuple[str, str]]:
    """COLUMNS in the order people saved on the report page, if they saved one.

    Read on every call, so a saved order applies to the next export or Update
    spreadsheet without a restart. COLUMNS stays the default and the full set.
    """
    from .app_settings import column_order  # late: app_settings reads the database

    return column_order(COLUMNS)


WIDE = {"release_title", "summary", "comments", "tpm_comment"}
NUMERIC = {"rank", "est_h", "spent_h"}

HDR_FILL = PatternFill("solid", fgColor="4472C4")
WHITE_BOLD = Font(bold=True, color="FFFFFF")

# Thin lines around and between every cell of the table: Excel's Outline + Inside.
_THIN = Side(style="thin", color="000000")
GRID = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def draw_grid(ws, header_row: int = 1, last_col: int | None = None) -> None:
    """Border the table from its header to its last filled row.

    The width is the header's last titled column, so stray formatting further right
    is not boxed in; the height stops at the last row holding anything.
    """
    if last_col is None:
        titled = [c.column for c in ws[header_row] if c.value not in (None, "")]
        last_col = max(titled, default=0)
    if not last_col:
        return
    last_row = header_row
    for row in ws.iter_rows(min_row=header_row, max_col=last_col):
        if any(c.value not in (None, "") for c in row):
            last_row = row[0].row
    for row in ws.iter_rows(min_row=header_row, max_row=last_row, max_col=last_col):
        for cell in row:
            cell.border = GRID

# Same palette the skill uses for NDP status cells.
NDP_FILLS = {
    "Open": PatternFill("solid", fgColor="DDEBF7"),
    "QC Approved": PatternFill("solid", fgColor="F8CBAD"),
    "IIC Approved": PatternFill("solid", fgColor="FFF2CC"),
    "IT Leader Approved": PatternFill("solid", fgColor="A9D08E"),
    "IT Exec Approved": PatternFill("solid", fgColor="FFE699"),
    "Verified": PatternFill("solid", fgColor="C6EFCE"),
}

# Backlog status by its number in the Jira workflow ("70-InCoding"), the same colours
# the pages use: frontend/src/backlogStatus.ts and the --bs-* values in styles.css.
_GREY, _ORANGE, _BLUE, _RED, _YELLOW, _GREEN = (
    PatternFill("solid", fgColor=c)
    for c in ("EBECF0", "FFDFBA", "DEEBFF", "FFD9D5", "FFF3A3", "E6FBC2")
)
BACKLOG_FILLS = {
    10: _GREY,
    20: _ORANGE,
    30: _ORANGE,
    40: _BLUE,
    50: _BLUE,
    60: _BLUE,
    70: _RED,
    80: _YELLOW,
    90: _BLUE,
    95: _GREEN,
    99: _BLUE,  # on hold
    100: _GREEN,
}


def ndp_status_fill(status: str | None) -> PatternFill | None:
    return NDP_FILLS.get((status or "").strip())


def backlog_status_fill(status: str | None) -> PatternFill | None:
    stage = re.match(r"\s*(\d+)\s*-", status or "")
    return BACKLOG_FILLS.get(int(stage[1])) if stage else None


# The columns coloured by their value, and every colour each one can carry.
STATUS_FILLS = {
    "ndp_status": (ndp_status_fill, tuple(NDP_FILLS.values())),
    "status": (backlog_status_fill, tuple(BACKLOG_FILLS.values())),
}


def _width(field: str) -> int:
    if field in WIDE:
        return 55
    if field in NUMERIC:
        return 8
    return 18


def priority_tab(sheet: str, quarter: str) -> str:
    """'NA_GL' in 2026Q4 -> 'Q4_NA_GL_Priority_List', the tab the team works in."""
    return f"{quarter[-2:]}_{sheet}_Priority_List"[:31]


def build_workbook(
    rows: list[BacklogRow],
    about: list[tuple[str, str]],
    quarter: str = "",
    sheets: list[str] | None = None,
) -> bytes:
    """One tab per region sheet, in the standard layout.

    `sheets` names the tabs to make, in order, even ones with no rows: that is how
    the blank template gets every region of its report. Left out, the tabs are the
    sheets the rows come from.
    """
    wb = Workbook()
    wb.remove(wb.active)
    columns = standard_columns()

    for sheet in sheets or dict.fromkeys(r.sheet for r in rows):
        ws = wb.create_sheet(priority_tab(sheet, quarter) if quarter else sheet[:31])
        ws.append([header for _, header in columns])
        for cell in ws[1]:
            cell.fill = HDR_FILL
            cell.font = WHITE_BOLD

        for row in (r for r in rows if r.sheet == sheet):
            ws.append([getattr(row, field) for field, _ in columns])
            for index, (field, _) in enumerate(columns, start=1):
                if field in STATUS_FILLS:
                    fill = STATUS_FILLS[field][0](getattr(row, field))
                    if fill:
                        ws.cell(row=ws.max_row, column=index).fill = fill

        for index, (field, _) in enumerate(columns, start=1):
            ws.column_dimensions[get_column_letter(index)].width = _width(field)
        draw_grid(ws, 1, len(columns))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{ws.max_row}"

    info = wb.create_sheet("about")
    for label, value in [*about, ("Exported", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))]:
        info.append([label, value])
        info.cell(row=info.max_row, column=1).font = Font(bold=True)
        info.cell(row=info.max_row, column=2).alignment = Alignment(wrap_text=True)
    info.column_dimensions["A"].width = 22
    info.column_dimensions["B"].width = 70

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def build_template(kind: str, quarter: str, sheets: list[str]) -> bytes:
    """The report's spreadsheet with no backlogs in it: headers and tabs only.

    For a team member starting out (a fresh clone, or a quarter nobody has a file for):
    put it in the quarter's SharePoint folder, or upload it, and the Updater's Update
    adds every backlog to it, because to the Updater they are all new rows.
    """
    return build_workbook(
        [],
        [
            ("Report", f"{kind} - {quarter}"),
            ("Contents", "Template: the standard layout with no backlogs yet"),
            (
                "Next step",
                f"Put this file in GL_BL\\{quarter}\\Updated (or upload it on the Spreadsheet "
                "updater page), scan it there and press Update: every backlog the platform "
                "has for the quarter is added. Run Update from Jira on the report first if "
                "the platform has no backlogs yet.",
            ),
        ],
        quarter=quarter,
        sheets=sheets,
    )
