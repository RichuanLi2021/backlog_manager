"""Quarterly capacity plan, and the calls people make on single backlogs.

Capacity = developers x hours/day x days/week x weeks/month x months x efficiency.
The default is the GL team's plan: 7 x 8 x 5 x 4 x 3 = 3360 h, of which 80% (2688 h)
can be committed once holidays and sick days are allowed for.

Booked hours are the Est h of the quarter's live backlogs, split by region (NA / LAC):
the same rows the NA / LAC sheets show without the stale or removed ones.

On the sheets, people can remove a backlog from the report (and restore it) and set or
clear its stale tag. Both calls live in backlog_overrides, so a Jira sync never undoes
them.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import REPORT_SPECS
from ..db import get_db
from ..models import BacklogOverride, BacklogSnapshot, CapacityPlan
from ..schemas import (
    BacklogFlags,
    BacklogOverrideUpdate,
    CapacityRegion,
    CapacitySettings,
    CapacityUpdate,
    CapacityView,
)
from .analyzer import _editor
from .reports import _rows

router = APIRouter(prefix="/api", tags=["capacity"])

DEFAULTS = CapacitySettings()
QUARTER = re.compile(r"^\d{4}Q[1-4]$")


def _check(kind: str, quarter: str):
    if kind not in REPORT_SPECS:
        raise HTTPException(status_code=404, detail=f"unknown report kind: {kind}")
    if not QUARTER.match(quarter):
        raise HTTPException(status_code=400, detail=f"not a quarter: {quarter}")


def _settings(plan: CapacityPlan) -> CapacitySettings:
    return CapacitySettings(
        developers=plan.developers,
        hours_per_day=plan.hours_per_day,
        days_per_week=plan.days_per_week,
        weeks_per_month=plan.weeks_per_month,
        months=plan.months,
        efficiency=plan.efficiency,
    )


def _plan(db: Session, kind: str, quarter: str) -> tuple[CapacitySettings, CapacityPlan | None, str | None]:
    """This quarter's plan, else the latest earlier quarter's, else the GL default.

    Returns the settings, the saved row for this quarter (if any), and the quarter
    the settings were carried over from (if they were).
    """
    own = db.scalar(
        select(CapacityPlan).where(CapacityPlan.kind == kind, CapacityPlan.quarter == quarter)
    )
    if own is not None:
        return _settings(own), own, None
    earlier = db.scalar(
        select(CapacityPlan)
        .where(CapacityPlan.kind == kind, CapacityPlan.quarter < quarter)
        .order_by(CapacityPlan.quarter.desc())
    )
    if earlier is not None:
        return _settings(earlier), None, earlier.quarter
    return DEFAULTS, None, None


def _view(db: Session, kind: str, quarter: str) -> CapacityView:
    settings, own, inherited = _plan(db, kind, quarter)
    gross = (
        settings.developers
        * settings.hours_per_day
        * settings.days_per_week
        * settings.weeks_per_month
        * settings.months
    )
    capacity = gross * settings.efficiency

    hours: dict[str, float] = defaultdict(float)
    count: dict[str, int] = defaultdict(int)
    unestimated: dict[str, int] = defaultdict(int)
    # Stale and removed rows (Jira's call or a person's) are not booked.
    for row in _rows(db, kind, quarter, include_archived=False):
        region = row.region or "Other"
        hours[region] += row.est_h or 0.0
        count[region] += 1
        if not row.est_h:
            unestimated[region] += 1

    order = ["NA", "LAC"] + sorted(r for r in hours if r not in ("NA", "LAC"))
    regions = [
        CapacityRegion(
            region=r,
            est_hours=round(hours.get(r, 0.0), 1),
            backlogs=count.get(r, 0),
            unestimated=unestimated.get(r, 0),
        )
        for r in order
        if r in ("NA", "LAC") or count.get(r)
    ]
    committed = round(sum(r.est_hours for r in regions), 1)
    return CapacityView(
        kind=kind,
        quarter=quarter,
        settings=settings,
        saved=own is not None,
        inherited_from=inherited,
        updated_by=own.updated_by if own else "",
        updated_at=own.updated_at if own else None,
        gross_hours=round(gross, 1),
        capacity_hours=round(capacity, 1),
        committed_hours=committed,
        remaining_hours=round(capacity - committed, 1),
        regions=regions,
    )


@router.get("/reports/{kind}/{quarter}/capacity", response_model=CapacityView)
def get_capacity(kind: str, quarter: str, db: Session = Depends(get_db)):
    _check(kind, quarter)
    return _view(db, kind, quarter)


@router.put("/reports/{kind}/{quarter}/capacity", response_model=CapacityView)
def put_capacity(kind: str, quarter: str, body: CapacityUpdate, db: Session = Depends(get_db)):
    _check(kind, quarter)
    user = _editor(db, body.author_email)
    plan = db.scalar(
        select(CapacityPlan).where(CapacityPlan.kind == kind, CapacityPlan.quarter == quarter)
    )
    if plan is None:
        plan = CapacityPlan(kind=kind, quarter=quarter)
        db.add(plan)
    for name, value in body.settings.model_dump().items():
        setattr(plan, name, value)
    plan.updated_by = user.name or user.email
    plan.updated_at = datetime.now()
    db.commit()
    return _view(db, kind, quarter)


@router.delete("/reports/{kind}/{quarter}/capacity", response_model=CapacityView)
def reset_capacity(kind: str, quarter: str, author_email: str, db: Session = Depends(get_db)):
    """Drop this quarter's own plan, so it follows the earlier quarter / default again."""
    _check(kind, quarter)
    _editor(db, author_email)
    plan = db.scalar(
        select(CapacityPlan).where(CapacityPlan.kind == kind, CapacityPlan.quarter == quarter)
    )
    if plan is not None:
        db.delete(plan)
        db.commit()
    return _view(db, kind, quarter)


@router.put("/reports/{kind}/{quarter}/backlogs/{key}/flags", response_model=BacklogFlags)
def put_backlog_flags(
    kind: str, quarter: str, key: str, body: BacklogOverrideUpdate, db: Session = Depends(get_db)
):
    """Remove a backlog from the report (or restore it), or set / clear its stale tag.

    A removed backlog leaves the sheets, exports, the Updater and the booked hours.
    A stale one is shown as stale, is not booked, and the Updater leaves its row alone;
    one kept live is a normal row although Jira dropped it.
    """
    _check(kind, quarter)
    user = _editor(db, body.author_email)
    snap = db.scalar(
        select(BacklogSnapshot).where(
            BacklogSnapshot.report_kind == kind,
            BacklogSnapshot.quarter == quarter,
            BacklogSnapshot.key == key,
        )
    )
    if snap is None:
        raise HTTPException(status_code=404, detail=f"{key} is not in {kind} {quarter}")
    override = db.scalar(
        select(BacklogOverride).where(
            BacklogOverride.kind == kind, BacklogOverride.quarter == quarter, BacklogOverride.key == key
        )
    )
    if override is None:
        override = BacklogOverride(kind=kind, quarter=quarter, key=key, excluded=False)
        db.add(override)
    if body.removed is not None:
        override.excluded = body.removed
    if body.follow_jira:
        override.stale = None
    elif body.stale is not None:
        # Setting what Jira already says is the same as following Jira.
        override.stale = None if body.stale == snap.archived else body.stale
    override.updated_by = user.name or user.email
    override.updated_at = datetime.now()
    stale, removed = override.stale, bool(override.excluded)
    if stale is None and not removed:  # nothing left to remember
        if override in db.new:
            db.expunge(override)
        else:
            db.delete(override)
    db.commit()
    return BacklogFlags(
        key=key,
        archived=snap.archived if stale is None else stale,
        stale_override=stale,
        jira_archived=snap.archived,
        removed=removed,
    )
