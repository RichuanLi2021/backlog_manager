"""Settings people change from the UI, kept in the app_settings table.

- sharepoint_web_url: the browser link to a quarter's SharePoint folder ({quarter}
  is filled in). Shown on the Updater so people can open the folder.
- sharepoint_dir: the local OneDrive-synced folder standing for GL_BL, which is what
  the platform actually reads and writes. Empty means search the usual places.
- column_order: the order of the report columns, as field names. The on-screen
  grid, every Excel export and the Updater's standard layout all follow it.

Every getter falls back to the built-in default (config.py / excel_export.COLUMNS)
when nothing is saved, and also when the table cannot be read at all, so a fresh
database or an offline test behaves exactly as before.
"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from ..config import SHAREPOINT_DIR, SHAREPOINT_WEB_URL
from ..db import SessionLocal
from ..models import AppSetting

WEB_URL = "sharepoint_web_url"
LOCAL_DIR = "sharepoint_dir"
COLUMN_ORDER = "column_order"


def _read(key: str):
    """The saved value, or None. Never raises: a broken read means the default."""
    try:
        with SessionLocal() as db:
            row = db.get(AppSetting, key)
            return json.loads(row.value) if row and row.value else None
    except Exception:  # noqa: BLE001  no table yet, locked file, bad JSON: use the default
        return None


def saved(db: Session, key: str) -> tuple[object, str, datetime | None]:
    """(value or None, who saved it, when) for showing in the UI."""
    row = db.get(AppSetting, key)
    if row is None or not row.value:
        return None, "", None
    return json.loads(row.value), row.updated_by, row.updated_at


def put(db: Session, key: str, value, by: str) -> None:
    """Save a value; None removes it, so the default applies again."""
    row = db.get(AppSetting, key)
    if value is None:
        if row is not None:
            db.delete(row)
    else:
        if row is None:
            row = AppSetting(key=key)
            db.add(row)
        row.value = json.dumps(value)
        row.updated_by = by
        row.updated_at = datetime.now()
    db.commit()


def sharepoint_web_url() -> str:
    return (_read(WEB_URL) or SHAREPOINT_WEB_URL).strip()


def sharepoint_dir() -> str:
    return (_read(LOCAL_DIR) or SHAREPOINT_DIR).strip()


def merge_order(saved_fields, default: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The default columns arranged in the saved order.

    Unknown names in the saved list are ignored. A column the saved list does not
    mention (one added to the platform after the order was saved) goes back next to
    the column it follows by default, so nothing ever disappears.
    """
    titles = dict(default)
    order: list[str] = []
    for field in saved_fields or []:
        if field in titles and field not in order:
            order.append(field)
    for i, (field, _) in enumerate(default):
        if field in order:
            continue
        before = next((default[j][0] for j in range(i - 1, -1, -1) if default[j][0] in order), None)
        order.insert(order.index(before) + 1 if before else 0, field)
    return [(f, titles[f]) for f in order]


def column_order(default: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return merge_order(_read(COLUMN_ORDER), default)

