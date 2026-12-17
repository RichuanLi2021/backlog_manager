"""Both spreadsheet round trips: reading a circulated file, and refreshing one.

`/analyze` and `/analyze/apply` go file -> platform: read someone else's edits and
save the accepted ones as a snapshot. `/refresh-file` and its `/download` go the
other way: rewrite the stale Jira columns of a file people are already working in.

Each direction previews before it commits. Nothing is written to the database, and
no workbook is returned, until the second call says which parts were accepted.
"""

import json
from datetime import datetime
from time import perf_counter

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import REPORT_SPECS
from ..db import get_db
from ..models import AuditLog, ReportSnapshot, SnapshotRow, User
from ..schemas import (
    AnalysisResult,
    AnalyzedSheet,
    ApplyAnalysisRequest,
    ApplyChange,
    BacklogRow,
    FileUpdatePlan,
    SnapshotInfo,
    UserInfo,
)
from ..services import jira_sync, spreadsheet_analyzer, spreadsheet_updater
from ..services.spreadsheet_analyzer import USER_FIELDS, AnalyzerError
from ..services.spreadsheet_layout import JIRA_FIELDS
from ..services.spreadsheet_layout import USER_FIELDS as SHEET_USER_FIELDS
from .reports import _report_info, _rows
from .snapshots import EDITABLE_ROLES, newest_snapshot, snapshot_values, to_info

router = APIRouter(prefix="/api", tags=["analyzer"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024

FIELD_LABELS = {
    "rank": "Rank",
    "developer": "Developer",
    "uat_eta": "UAT ETA",
    "prod_eta": "PROD ETA",
    "comments": "IT Comment",
    "tpm_comment": "TPM Comment",
    "package": "Package",
}


def _editor(db: Session, author_email: str) -> User:
    """Only members of the three editing groups may upload or apply a workbook."""
    email = (author_email or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="author_email is required")
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"{author_email} is not in the System Engineer, TPM, or Developer "
                "groups. Ask an admin to add you on the Users page."
            ),
        )
    if user.role not in EDITABLE_ROLES:
        raise HTTPException(
            status_code=403,
            detail=(
                f"{user.email} is in the {user.role} group, which cannot import a "
                "spreadsheet. Only System Engineer, TPM, and Developer members can."
            ),
        )
    return user


def _target(role: str | None, user: User) -> str:
    """The role a save is recorded under: the saver's own unless one is named.

    There are no per-role views any more; the role only labels who saved.
    """
    value = (role or "").strip().upper() or user.role
    if value not in EDITABLE_ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"target_role must be one of {', '.join(EDITABLE_ROLES)}",
        )
    return value


def _scope(kind: str):
    if kind not in REPORT_SPECS:
        raise HTTPException(status_code=404, detail=f"unknown report kind: {kind}")


async def _bytes_of(file: UploadFile) -> bytes:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"{file.filename} is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )
    return data


def _current(db: Session, kind: str, quarter: str, snapshot=None):
    rows = _rows(db, kind, quarter, include_archived=True, snapshot=snapshot)
    if not rows:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{kind} {quarter} has no backlog rows yet. Click Update from Jira "
                "first, so the spreadsheet has something to be compared against."
            ),
        )
    return rows


# What "Update spreadsheet" may write: Jira's columns, plus the ones people fill in
# on the dashboard (rank, package, developer, ETAs, comments).
REFRESH_FIELDS = JIRA_FIELDS + SHEET_USER_FIELDS
# A dashboard value that is blank never blanks a cell typed in Excel.
KEEP_FILLED = frozenset(SHEET_USER_FIELDS)


def table_state(db: Session, kind: str, quarter: str):
    """The dashboard as it stands: live Jira plus the newest save, and what to write.

    With nothing saved yet the user columns are empty everywhere, so only Jira's
    columns are offered.
    """
    snapshot = newest_snapshot(db, kind, quarter)
    current = _current(db, kind, quarter, snapshot)
    if not snapshot:
        return current, JIRA_FIELDS
    # A rank nobody saved is only the row's position on screen, which shifts with
    # filters and stale rows; it must never overwrite a rank typed in the file.
    saved = snapshot_values(db, snapshot.id)
    for row in current:
        kept = saved.get((row.sheet, row.key))
        if kept is None or not kept.rank:
            row.rank = 0
    return current, REFRESH_FIELDS


def chosen_fields(selected, available: tuple[str, ...]) -> tuple[str, ...]:
    """The columns ticked on the Updater; none ticked means all that are available."""
    names = tuple(f.strip() for f in (selected or ()) if f and f.strip())
    if not names:
        return available
    unknown = [f for f in names if f not in REFRESH_FIELDS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"unknown columns: {', '.join(unknown)}")
    return names


LIVE = "LIVE"


SAVED = "SAVED"


def _baseline(db: Session, kind: str, quarter: str, compare_with: str):
    """Which state the upload is measured against: the table as last saved, or live Jira.

    The old role names (SE/TPM/DEV) still mean the saved table, so older clients work.
    """
    choice = (compare_with or SAVED).strip().upper()
    if choice in ("LATEST", "REPORT"):
        choice = LIVE
    if choice != LIVE and choice != SAVED and choice not in EDITABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"compare_with must be {LIVE} or {SAVED}")
    if choice == LIVE:
        return LIVE, None, "Latest backlog report (live Jira)"

    snapshot = newest_snapshot(db, kind, quarter)
    if snapshot is None:
        return (
            SAVED,
            None,
            "The table - nothing saved yet, so every value in the file is new",
        )
    label = (
        f"The table as saved {snapshot.created_at:%Y-%m-%d %H:%M} by "
        f"{snapshot.author_name or snapshot.author_email}"
    )
    return SAVED, snapshot, label


def _stale_jira_cells(data: bytes, name: str, current, kind: str, quarter: str) -> int:
    """How far the file's Jira columns have drifted, to point at the Updater."""
    try:
        plan = spreadsheet_updater.plan_update(data, name, current, kind, quarter, None)
    except Exception:  # the file may carry no Jira columns at all
        return 0
    return len(plan.changes)


@router.post("/reports/{kind}/{quarter}/analyze", response_model=AnalysisResult)
async def analyze_spreadsheet(
    kind: str,
    quarter: str,
    file: UploadFile = File(...),
    author_email: str = Form(...),
    target_role: str = Form(default=""),
    compare_with: str = Form(default=""),
    db: Session = Depends(get_db),
):
    """Read an uploaded workbook and diff it against the state it is measured from."""
    started = perf_counter()
    _scope(kind)
    user = _editor(db, author_email)
    role = _target(target_role, user)
    data = await _bytes_of(file)
    name = file.filename or "upload.xlsx"

    try:
        parsed = spreadsheet_analyzer.parse_workbook(data, name)
    except AnalyzerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    choice, baseline, label = _baseline(db, kind, quarter, compare_with)
    current = _current(db, kind, quarter, baseline)
    result = spreadsheet_analyzer.compare(parsed, current)

    return AnalysisResult(
        filename=name,
        report_kind=kind,
        quarter=quarter,
        target_role=role,
        compare_with=choice,
        baseline_label=label,
        author=UserInfo.model_validate(user, from_attributes=True),
        baseline=to_info(db, baseline) if baseline else None,
        detected_columns={
            FIELD_LABELS.get(f, f): " / ".join(labels)
            for f, labels in parsed.detected_columns.items()
            if f != "key"
        },
        sheets_read=parsed.sheets_read,
        sheets_ignored=parsed.sheets_ignored,
        sheet_summary=[
            AnalyzedSheet(
                name=tab,
                rows_read=sum(1 for r in parsed.rows if r.source_sheet == tab),
                matched=len(result.matched_by_sheet.get(tab, ())),
                target_sheets=sorted(result.targets_by_sheet.get(tab, ())),
            )
            for tab in parsed.sheets_read
        ],
        rows_read=len(parsed.rows),
        keys_matched=len(result.matched_keys),
        unmatched_keys=result.unmatched_keys,
        unchanged_cells=result.unchanged_cells,
        rows=result.rows,
        identical=result.identical,
        added_cells=sum(1 for r in result.rows for c in r.changes if c.state == "added"),
        changed_cells=sum(1 for r in result.rows for c in r.changes if c.state == "changed"),
        stale_jira_cells=_stale_jira_cells(data, name, current, kind, quarter),
        elapsed_ms=int((perf_counter() - started) * 1000),
        warnings=parsed.warnings + result.warnings,
    )


def _accepted(changes: list[ApplyChange]) -> dict[tuple[str, str], dict[str, str | int]]:
    """The subset of the diff the reviewer kept, keyed by the row it belongs to."""
    out: dict[tuple[str, str], dict[str, str | int]] = {}
    for change in changes:
        if change.field not in USER_FIELDS:
            raise HTTPException(status_code=400, detail=f"unknown field: {change.field}")
        value: str | int = change.value
        if change.field == "rank":
            try:
                value = max(0, int(float(change.value)))
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=400,
                    detail=f"{change.key}: rank '{change.value}' is not a number.",
                ) from None
        out.setdefault((change.sheet, change.key), {})[change.field] = value
    if not out:
        raise HTTPException(status_code=400, detail="No changes were selected.")
    return out


def _base_snapshot(db: Session, kind: str, quarter: str, based_on_id: int | None):
    """The saved table a write builds on: the one named, else the newest from anyone."""
    if based_on_id is None:
        return newest_snapshot(db, kind, quarter)
    base = db.get(ReportSnapshot, based_on_id)
    if base is None:
        raise HTTPException(status_code=404, detail="snapshot not found")
    if (base.report_kind, base.quarter) != (kind, quarter):
        raise HTTPException(
            status_code=400,
            detail=(
                f"snapshot {base.id} belongs to {base.report_kind} {base.quarter}, "
                f"not {kind} {quarter}."
            ),
        )
    return base


def _merged(db: Session, kind: str, quarter: str, base, accepted) -> list[BacklogRow]:
    """The target view with the accepted values laid over it — the agreed outcome.

    The same rows drive both destinations: the snapshot written to the database and
    the workbook handed back to whoever uploaded it, so the file and the view cannot
    end up disagreeing about what was decided.
    """
    rows = _rows(db, kind, quarter, include_archived=True, snapshot=base)
    known = {(row.sheet, row.key) for row in rows}
    unknown = sorted({f"{s}/{k}" for s, k in accepted if (s, k) not in known})
    if unknown:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{len(unknown)} row(s) are no longer in this report: "
                f"{', '.join(unknown[:5])}. Re-run the analysis and try again."
            ),
        )
    for row in rows:
        for name, value in accepted.get((row.sheet, row.key), {}).items():
            setattr(row, name, value)
    return rows


@router.post("/reports/{kind}/{quarter}/analyze/apply", response_model=SnapshotInfo)
def apply_analysis(
    kind: str, quarter: str, body: ApplyAnalysisRequest, db: Session = Depends(get_db)
):
    """Save the accepted changes as a new save of the shared table."""
    _scope(kind)
    user = _editor(db, body.author_email)
    role = _target(body.target_role, user)

    accepted = _accepted(body.changes)
    base = _base_snapshot(db, kind, quarter, body.based_on_id)
    # The whole view is rewritten, so the snapshot stays complete on its own: rows the
    # upload never touched keep the values and order the target view already had.
    current = _rows(db, kind, quarter, include_archived=True, snapshot=base)
    known = {(row.sheet, row.key) for row in current}
    unknown = sorted({f"{s}/{k}" for s, k in accepted if (s, k) not in known})
    if unknown:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{len(unknown)} row(s) are no longer in this report: "
                f"{', '.join(unknown[:5])}. Re-run the analysis and try again."
            ),
        )

    snap = ReportSnapshot(
        report_kind=kind,
        quarter=quarter,
        role=role,
        author_email=user.email,
        author_name=user.name,
        label=body.label.strip(),
        based_on_id=base.id if base else None,
    )
    db.add(snap)
    db.flush()

    for row in current:
        applied = accepted.get((row.sheet, row.key), {})
        for field_name, value in applied.items():
            before = str(getattr(row, field_name) or "")
            setattr(row, field_name, value)
            db.add(
                AuditLog(
                    actor=user.email,
                    role=user.role,
                    snapshot_id=snap.id,
                    quarter=quarter,
                    report_kind=kind,
                    sheet=row.sheet,
                    backlog_key=row.key,
                    field=field_name,
                    old_value=before,
                    new_value=str(value),
                )
            )
        has_text = any(str(getattr(row, f) or "").strip() for f in USER_FIELDS if f != "rank")
        if not has_text and row.rank <= 0:
            continue
        db.add(
            SnapshotRow(
                snapshot_id=snap.id,
                sheet=row.sheet,
                key=row.key,
                rank=row.rank,
                developer=row.developer,
                uat_eta=row.uat_eta,
                prod_eta=row.prod_eta,
                comments=row.comments,
                tpm_comment=row.tpm_comment,
                package=row.package,
            )
        )

    db.commit()
    return to_info(db, snap)


def _writeback(
    db: Session, kind: str, quarter: str, author_email: str, target_role: str, changes: str
):
    """Shared setup for previewing and downloading the reviewer's own file, updated."""
    _scope(kind)
    user = _editor(db, author_email)
    role = _target(target_role, user)
    try:
        raw = json.loads(changes or "[]")
        parsed = [ApplyChange.model_validate(item) for item in raw]
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"changes is not valid: {exc}") from exc

    accepted = _accepted(parsed)
    base = _base_snapshot(db, kind, quarter, None)
    return role, _merged(db, kind, quarter, base, accepted)


@router.post("/reports/{kind}/{quarter}/analyze/file-preview", response_model=FileUpdatePlan)
async def preview_updated_file(
    kind: str,
    quarter: str,
    file: UploadFile = File(...),
    author_email: str = Form(...),
    target_role: str = Form(default=""),
    changes: str = Form(default="[]"),
    db: Session = Depends(get_db),
):
    """What the uploaded workbook itself would look like once the changes are applied."""
    data = await _bytes_of(file)
    role, merged = _writeback(db, kind, quarter, author_email, target_role, changes)
    try:
        return spreadsheet_updater.plan_update(
            data,
            file.filename or "upload.xlsx",
            merged,
            kind,
            quarter,
            None,
            USER_FIELDS,
        )
    except AnalyzerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reports/{kind}/{quarter}/analyze/file-download")
async def download_updated_file(
    kind: str,
    quarter: str,
    file: UploadFile = File(...),
    author_email: str = Form(...),
    target_role: str = Form(default=""),
    changes: str = Form(default="[]"),
    db: Session = Depends(get_db),
):
    """The uploaded workbook with its user columns set to the agreed outcome."""
    data = await _bytes_of(file)
    name = file.filename or "upload.xlsx"
    role, merged = _writeback(db, kind, quarter, author_email, target_role, changes)
    try:
        updated, _plan = spreadsheet_updater.build_updated_workbook(
            data,
            name,
            merged,
            kind,
            quarter,
            None,
            USER_FIELDS,
            # Adding or flagging rows is the Updater's job; this only settles the
            # columns people type into, so the file keeps exactly the rows it had.
            add_new=False,
            flag_gone=False,
        )
    except AnalyzerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stem = name.rsplit(".", 1)[0] or "backlog"
    filename = f"{stem}_{role}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    return Response(
        content=updated,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def outside_rows(data: bytes, name: str, current, kind: str, quarter: str, fields):
    """Fetch, by key, the file's backlogs the report's own query no longer returns.

    Returns (rows to refresh them from, a warning if Jira could not be asked). A plan
    without them says which rows those are; Jira is then asked once for all of them.
    """
    first = spreadsheet_updater.plan_update(data, name, current, kind, quarter, None, fields)
    keys = [g.key for g in first.gone_rows if not g.reason.startswith("routine release")]
    if not keys:
        return {}, None
    try:
        fetched = jira_sync.fetch_by_keys(keys, kind, quarter)
    except Exception as exc:  # Jira down or PAT expired: refresh what the report has
        return {}, (
            f"{len(keys)} backlog(s) are outside the report's Jira query and could not be "
            f"fetched directly ({type(exc).__name__}: {exc}); they are left as they are."
        )
    rows = {
        key: BacklogRow(
            id=0,
            archived=False,
            **{k: v for k, v in row.items() if k in BacklogRow.model_fields and k not in ("id", "archived")},
        )
        for key, row in fetched.items()
    }
    return rows, None


def _fields(selected: str | None, available: tuple[str, ...]) -> tuple[str, ...]:
    """Which columns to refresh, from a comma list. Empty means all available."""
    return chosen_fields((selected or "").split(","), available)


@router.post("/reports/{kind}/{quarter}/refresh-file", response_model=FileUpdatePlan)
async def plan_file_refresh(
    kind: str,
    quarter: str,
    file: UploadFile = File(...),
    author_email: str = Form(...),
    fields: str = Form(default=""),
    db: Session = Depends(get_db),
):
    """Report what refreshing an old exported workbook would change inside it."""
    _scope(kind)
    _editor(db, author_email)
    data = await _bytes_of(file)
    report = _report_info(db, kind, quarter)

    try:
        name = file.filename or "upload.xlsx"
        current, available = table_state(db, kind, quarter)
        picked = _fields(fields, available)
        outside, warning = outside_rows(data, name, current, kind, quarter, JIRA_FIELDS)
        plan = spreadsheet_updater.plan_update(
            data, name, current, kind, quarter, report.last_jira_sync_at, picked, outside,
            keep_filled=KEEP_FILLED,
        )
        if warning:
            plan.warnings.append(warning)
        return plan
    except AnalyzerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reports/{kind}/{quarter}/refresh-file/download")
async def download_refreshed_file(
    kind: str,
    quarter: str,
    file: UploadFile = File(...),
    author_email: str = Form(...),
    fields: str = Form(default=""),
    add_new: bool = Form(default=True),
    flag_gone: bool = Form(default=True),
    db: Session = Depends(get_db),
):
    """Return the same workbook with its Jira columns brought up to date."""
    _scope(kind)
    _editor(db, author_email)
    data = await _bytes_of(file)
    report = _report_info(db, kind, quarter)
    name = file.filename or "upload.xlsx"

    try:
        current, available = table_state(db, kind, quarter)
        picked = _fields(fields, available)
        outside, _warning = outside_rows(data, name, current, kind, quarter, JIRA_FIELDS)
        updated, _plan = spreadsheet_updater.build_updated_workbook(
            data,
            name,
            current,
            kind,
            quarter,
            report.last_jira_sync_at,
            picked,
            add_new=add_new,
            flag_gone=flag_gone,
            outside=outside,
            keep_filled=KEEP_FILLED,
        )
    except AnalyzerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stem = name.rsplit(".", 1)[0] or "backlog"
    filename = f"{stem}_updated_{datetime.now():%Y%m%d_%H%M}.xlsx"
    return Response(
        content=updated,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
