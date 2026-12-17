from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("kind", "quarter", name="uq_report_kind_quarter"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    quarter: Mapped[str] = mapped_column(String(16), index=True)
    last_jira_sync_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_sync_status: Mapped[str] = mapped_column(String(32), default="never")
    last_sync_error: Mapped[str | None] = mapped_column(Text, default=None)


class BacklogSnapshot(Base):
    """Jira-owned data. Rewritten on every sync; holds no user input."""

    __tablename__ = "backlog_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "report_kind", "quarter", "sheet", "key", name="uq_snapshot_scope_key"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_kind: Mapped[str] = mapped_column(String(16), index=True)
    quarter: Mapped[str] = mapped_column(String(16), index=True)
    sheet: Mapped[str] = mapped_column(String(32), index=True)
    region: Mapped[str] = mapped_column(String(8))
    domain: Mapped[str] = mapped_column(String(16))

    key: Mapped[str] = mapped_column(String(32), index=True)
    release: Mapped[str] = mapped_column(String(64), default="")
    release_title: Mapped[str] = mapped_column(Text, default="")
    ndp: Mapped[str] = mapped_column(String(64), default="")
    ndp_status: Mapped[str] = mapped_column(String(64), default="")
    ndp_deploy_date: Mapped[str] = mapped_column(String(32), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    issue_type: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(64), default="")
    assignee: Mapped[str] = mapped_column(String(128), default="")
    reporter: Mapped[str] = mapped_column(String(128), default="")
    priority: Mapped[str] = mapped_column(String(32), default="")
    biz_domain: Mapped[str] = mapped_column(String(64), default="")
    req_qtr: Mapped[str] = mapped_column(String(64), default="")
    approved_qtr: Mapped[str] = mapped_column(String(64), default="")
    labels: Mapped[str] = mapped_column(Text, default="")
    project_info: Mapped[str] = mapped_column(Text, default="")
    backlog_source: Mapped[str] = mapped_column(String(128), default="")
    est_h: Mapped[float] = mapped_column(Float, default=0.0)
    spent_h: Mapped[float] = mapped_column(Float, default=0.0)

    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Consecutive syncs in which Jira did not return this key. Archiving waits for
    # two so a single incomplete Jira response cannot flag live backlogs as stale.
    missing_streak: Mapped[int] = mapped_column(Integer, default=0)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class User(Base):
    """Membership of the three editing groups, plus admins."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(8), index=True)  # SE | TPM | DEV | ADMIN
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class ReportSnapshot(Base):
    """One saved table state, owned by the role of the person who saved it."""

    __tablename__ = "report_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_kind: Mapped[str] = mapped_column(String(16), index=True)
    quarter: Mapped[str] = mapped_column(String(16), index=True)
    role: Mapped[str] = mapped_column(String(8), index=True)  # SE | TPM | DEV
    author_email: Mapped[str] = mapped_column(String(200))
    author_name: Mapped[str] = mapped_column(String(200), default="")
    label: Mapped[str] = mapped_column(Text, default="")
    based_on_id: Mapped[int | None] = mapped_column(Integer, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)


class SnapshotRow(Base):
    """User-entered values for one backlog inside one snapshot."""

    __tablename__ = "snapshot_rows"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "sheet", "key", name="uq_snapshot_row"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("report_snapshots.id", ondelete="CASCADE"), index=True
    )
    sheet: Mapped[str] = mapped_column(String(32), index=True)
    key: Mapped[str] = mapped_column(String(32), index=True)
    rank: Mapped[int] = mapped_column(Integer, default=0)
    developer: Mapped[str] = mapped_column(Text, default="")
    uat_eta: Mapped[str] = mapped_column(Text, default="")
    prod_eta: Mapped[str] = mapped_column(Text, default="")
    # Shown as "IT Comment". The column keeps its original name so every comment
    # written before the IT / TPM split is, by definition, the IT one.
    comments: Mapped[str] = mapped_column(Text, default="")
    tpm_comment: Mapped[str] = mapped_column(Text, default="")
    package: Mapped[str] = mapped_column(String(64), default="")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(8), default="")
    snapshot_id: Mapped[int | None] = mapped_column(Integer, default=None, index=True)
    quarter: Mapped[str] = mapped_column(String(16))
    report_kind: Mapped[str] = mapped_column(String(16), default="")
    sheet: Mapped[str] = mapped_column(String(32), default="")
    backlog_key: Mapped[str] = mapped_column(String(32), index=True)
    field: Mapped[str] = mapped_column(String(32))
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)


class SyncJob(Base):
    __tablename__ = "sync_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quarter: Mapped[str] = mapped_column(String(16))
    report_kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="running")  # running|done|failed
    message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class NdpState(Base):
    """When each NDP entered its current status, so the Tree view can age it.

    Keyed by the NDP alone: a deploy plan is one Jira issue however many reports
    and quarters list it. `source` is "jira" when the date came from the issue's
    changelog, or "observed" when Jira could not be asked and the date is only the
    first sync that saw this status — a lower bound rather than the real answer.
    """

    __tablename__ = "ndp_states"

    ndp: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(64), default="")
    status_since: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(16), default="jira")
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class AppSetting(Base):
    """Platform-wide settings people change in the UI (see services/app_settings.py).

    The value is JSON. A missing row means the built-in default from config.py.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class BacklogOverride(Base):
    """A person's call on one backlog of a report, kept apart from the Jira snapshot
    so a sync never undoes it.

    `stale`: None follows Jira (archived once Jira stops returning it); True marks the
    backlog stale by hand, False keeps it live although Jira dropped it.
    `excluded`: removed from the report: hidden from its sheets (unless asked for),
    exports, the Updater and the Statistics tab's booked hours.
    """

    __tablename__ = "backlog_overrides"
    __table_args__ = (UniqueConstraint("kind", "quarter", "key", name="uq_override_kind_quarter_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    quarter: Mapped[str] = mapped_column(String(16), index=True)
    key: Mapped[str] = mapped_column(String(32), index=True)
    stale: Mapped[bool | None] = mapped_column(Boolean, default=None, nullable=True)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class CapacityPlan(Base):
    """One report's quarterly capacity inputs (see routers/capacity.py)."""

    __tablename__ = "capacity_plans"
    __table_args__ = (UniqueConstraint("kind", "quarter", name="uq_capacity_kind_quarter"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    quarter: Mapped[str] = mapped_column(String(16), index=True)
    developers: Mapped[float] = mapped_column(Float, default=7)
    hours_per_day: Mapped[float] = mapped_column(Float, default=8)
    days_per_week: Mapped[float] = mapped_column(Float, default=5)
    weeks_per_month: Mapped[float] = mapped_column(Float, default=4)
    months: Mapped[float] = mapped_column(Float, default=3)
    efficiency: Mapped[float] = mapped_column(Float, default=0.8)
    updated_by: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
