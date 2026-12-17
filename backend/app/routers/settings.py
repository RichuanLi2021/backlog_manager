"""Settings changed from the UI: the SharePoint location and the column layout."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import SHAREPOINT_DIR, SHAREPOINT_WEB_URL
from ..db import get_db
from ..models import User
from ..services import app_settings, excel_export, sharepoint
from .users import require_admin

router = APIRouter(prefix="/api/settings", tags=["settings"])


class ColumnInfo(BaseModel):
    field: str
    title: str


class SettingsView(BaseModel):
    sharepoint_web_url: str
    sharepoint_web_url_default: str
    sharepoint_dir: str  # what is saved ("" = none: .env or search)
    sharepoint_dir_default: str  # SHAREPOINT_DIR from .env, may be ""
    sharepoint_folder_found: str | None  # the GL_BL folder the platform uses now
    sharepoint_updated_by: str = ""
    sharepoint_updated_at: datetime | None = None
    columns: list[ColumnInfo]
    default_columns: list[ColumnInfo]
    columns_saved: bool
    columns_updated_by: str = ""
    columns_updated_at: datetime | None = None


class SharePointSettings(BaseModel):
    """Empty strings go back to the defaults."""

    web_url: str = ""
    local_dir: str = ""


class ColumnOrderUpdate(BaseModel):
    """The dashboard's column order. Anyone may save it; no sign-in is needed.

    Column widths are not part of it: resizing is a per-browser view setting and is
    never saved here, exported, or written into a spreadsheet.

    fields: every column once, in the new order.
    author_email: optional, only to show who last changed it.
    """

    fields: list[str]
    author_email: str = ""


def _view(db: Session) -> SettingsView:
    url, url_by, url_at = app_settings.saved(db, app_settings.WEB_URL)
    folder, dir_by, dir_at = app_settings.saved(db, app_settings.LOCAL_DIR)
    order, col_by, col_at = app_settings.saved(db, app_settings.COLUMN_ORDER)
    root = sharepoint.root()
    newest = max((t for t in (url_at, dir_at) if t), default=None)
    return SettingsView(
        sharepoint_web_url=url or SHAREPOINT_WEB_URL,
        sharepoint_web_url_default=SHAREPOINT_WEB_URL,
        sharepoint_dir=folder or "",
        sharepoint_dir_default=SHAREPOINT_DIR,
        sharepoint_folder_found=str(root) if root else None,
        sharepoint_updated_by=(url_by if newest == url_at else dir_by) if newest else "",
        sharepoint_updated_at=newest,
        columns=[ColumnInfo(field=f, title=t) for f, t in app_settings.merge_order(order, excel_export.COLUMNS)],
        default_columns=[ColumnInfo(field=f, title=t) for f, t in excel_export.COLUMNS],
        columns_saved=order is not None,
        columns_updated_by=col_by,
        columns_updated_at=col_at,
    )


@router.get("", response_model=SettingsView)
def get_settings(db: Session = Depends(get_db)):
    return _view(db)


@router.put("/sharepoint", response_model=SettingsView, dependencies=[Depends(require_admin)])
def put_sharepoint(body: SharePointSettings, db: Session = Depends(get_db)):
    url = body.web_url.strip()
    if url and not url.lower().startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="The SharePoint link must start with https://")
    folder = body.local_dir.strip().strip('"')
    if folder and not Path(folder).is_dir():
        raise HTTPException(
            status_code=400,
            detail=(
                f"{folder} is not a folder on this PC. Use the OneDrive-synced GL_BL folder "
                "(SharePoint > Add shortcut to My files), or leave it empty to search for it."
            ),
        )
    by = "admin"
    app_settings.put(db, app_settings.WEB_URL, url if url and url != SHAREPOINT_WEB_URL else None, by)
    app_settings.put(db, app_settings.LOCAL_DIR, folder or None, by)
    return _view(db)


def _who(db: Session, email: str) -> str:
    """A name to show for who saved, if the browser said who it is."""
    email = (email or "").strip().lower()
    if not email:
        return ""
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    return (user.name or user.email) if user else email


@router.put("/columns", response_model=SettingsView)
def put_columns(body: ColumnOrderUpdate, db: Session = Depends(get_db)):
    known = [f for f, _ in excel_export.COLUMNS]
    if sorted(body.fields) != sorted(known):
        missing = sorted(set(known) - set(body.fields))
        extra = sorted(set(body.fields) - set(known))
        raise HTTPException(
            status_code=400,
            detail=f"The order must list every column once. Missing: {missing}; unknown: {extra}",
        )
    default = body.fields == known
    app_settings.put(
        db, app_settings.COLUMN_ORDER, None if default else body.fields, _who(db, body.author_email)
    )
    return _view(db)


@router.delete("/columns", response_model=SettingsView)
def reset_columns(author_email: str = Query(default=""), db: Session = Depends(get_db)):
    """Back to the built-in order."""
    app_settings.put(db, app_settings.COLUMN_ORDER, None, "")
    return _view(db)
