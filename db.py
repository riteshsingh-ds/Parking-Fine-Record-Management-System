"""Database layer: SQLAlchemy models, engine/session management, safe initialisation.

The app uses a local SQLite file. All database access goes through this module so the
engine URL can later be swapped for a persistent database without touching services.
The database is NEVER dropped or reset on startup: create_all only adds missing tables.
"""
from __future__ import annotations

import contextlib
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index,
                        Integer, LargeBinary, String, Text, UniqueConstraint, create_engine,
                        event, func, select)
from sqlalchemy.orm import (DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker)

import config


def now_local() -> datetime:
    return datetime.now(ZoneInfo(config.TIMEZONE)).replace(tzinfo=None, microsecond=0)


def today_local() -> date:
    return now_local().date()


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now_local, onupdate=now_local,
                                                 nullable=False)


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(200), default="")


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(100), nullable=False)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    role: Mapped[Role] = relationship(Role)


class ParkingZone(TimestampMixin, Base):
    __tablename__ = "parking_zones"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    parking_type: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    __table_args__ = (CheckConstraint("capacity > 0", name="ck_zone_capacity"),)


class VehicleOwner(TimestampMixin, Base):
    __tablename__ = "vehicle_owners"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    contact: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)


class Vehicle(TimestampMixin, Base):
    __tablename__ = "vehicles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    registration_no: Mapped[str] = mapped_column(String(14), unique=True, index=True, nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(30), nullable=False)
    owner_id: Mapped[int] = mapped_column(ForeignKey("vehicle_owners.id"), nullable=False, index=True)
    registration_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    owner: Mapped[VehicleOwner] = relationship(VehicleOwner)


class ViolationType(TimestampMixin, Base):
    __tablename__ = "violation_types"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class FineRule(TimestampMixin, Base):
    __tablename__ = "fine_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("parking_zones.id"), nullable=False, index=True)
    violation_type_id: Mapped[int] = mapped_column(ForeignKey("violation_types.id"), nullable=False,
                                                   index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    zone: Mapped[ParkingZone] = relationship(ParkingZone)
    violation_type: Mapped[ViolationType] = relationship(ViolationType)
    __table_args__ = (
        UniqueConstraint("zone_id", "violation_type_id", "effective_date", name="uq_fine_rule"),
        CheckConstraint("amount > 0", name="ck_rule_amount"),
    )


class Challan(TimestampMixin, Base):
    """A challan is the recorded violation plus its fine. One row = one violation record."""
    __tablename__ = "challans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    challan_no: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    verification_token: Mapped[str] = mapped_column(String(32), nullable=False)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"), nullable=False, index=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("parking_zones.id"), nullable=False, index=True)
    violation_type_id: Mapped[int] = mapped_column(ForeignKey("violation_types.id"), nullable=False,
                                                   index=True)
    officer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    fine_rule_id: Mapped[int | None] = mapped_column(ForeignKey("fine_rules.id"), nullable=True)
    violation_datetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    fine_amount: Mapped[float] = mapped_column(Float, nullable=False)
    amount_paid: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Pending", nullable=False, index=True)
    violation_status: Mapped[str] = mapped_column(String(20), default="Recorded", nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    vehicle: Mapped[Vehicle] = relationship(Vehicle)
    zone: Mapped[ParkingZone] = relationship(ParkingZone)
    violation_type: Mapped[ViolationType] = relationship(ViolationType)
    officer: Mapped[User] = relationship(User)
    __table_args__ = (
        UniqueConstraint("vehicle_id", "zone_id", "violation_type_id", "violation_datetime",
                         name="uq_challan_incident"),
        CheckConstraint("fine_amount >= 0", name="ck_challan_fine"),
        CheckConstraint("amount_paid >= 0", name="ck_challan_paid"),
        Index("ix_challans_due_status", "due_date", "status"),
    )


class ChallanEvidence(Base):
    __tablename__ = "challan_evidence"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    challan_id: Mapped[int] = mapped_column(ForeignKey("challans.id"), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(60), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local, nullable=False)


class Payment(TimestampMixin, Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_ref: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    challan_id: Mapped[int] = mapped_column(ForeignKey("challans.id"), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    transaction_ref: Mapped[str | None] = mapped_column(String(60), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(15), default="Completed", nullable=False)
    received_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    challan: Mapped[Challan] = relationship(Challan)
    __table_args__ = (CheckConstraint("amount > 0", name="ck_payment_amount"),)


class Dispute(TimestampMixin, Base):
    __tablename__ = "disputes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dispute_no: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    challan_id: Mapped[int] = mapped_column(ForeignKey("challans.id"), nullable=False, index=True)
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Submitted", nullable=False, index=True)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_remarks: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    challan: Mapped[Challan] = relationship(Challan)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    username: Mapped[str] = mapped_column(String(30), default="system")
    action: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    entity: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reference: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local, nullable=False,
                                                 index=True)


# --------------------------------------------------------------------------- engine/session
_engine = None
_SessionLocal = None


def configure(path=None):
    """(Re)configure the engine. Tests use this to point at a temporary database."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    db_path = Path(path) if path else config.DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _engine = create_engine(f"sqlite:///{db_path}",
                            connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(_engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()

    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def get_engine():
    if _engine is None:
        configure()
    return _engine


def get_db_path() -> Path:
    get_engine()
    return Path(_engine.url.database)


@contextlib.contextmanager
def session_scope():
    """Transactional scope: commit on success, rollback on any error, always close."""
    get_engine()
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    """Create any missing tables and seed the fixed role list. Never deletes data."""
    Base.metadata.create_all(get_engine())
    with session_scope() as s:
        existing = {r for (r,) in s.execute(select(Role.name))}
        for name in config.ALL_ROLES:
            if name not in existing:
                s.add(Role(name=name, description=config.ROLE_DESCRIPTIONS.get(name, "")))


def add_audit(session, actor, action, entity, entity_id=None, reference=None, details=""):
    """Append an audit record inside the caller's transaction."""
    session.add(AuditLog(user_id=(actor or {}).get("id"),
                         username=(actor or {}).get("username", "system"),
                         action=action, entity=entity, entity_id=entity_id,
                         reference=reference, details=details))


def add_notification(session, user_id, title, message):
    if user_id:
        session.add(Notification(user_id=user_id, title=title, message=message))


def backup_bytes() -> bytes:
    """Consistent copy of the SQLite database (uses SQLite's online backup API)."""
    import os
    import sqlite3
    import tempfile

    src = sqlite3.connect(str(get_db_path()))
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        dst = sqlite3.connect(tmp)
        with dst:
            src.backup(dst)
        dst.close()
        with open(tmp, "rb") as fh:
            return fh.read()
    finally:
        src.close()
        os.remove(tmp)
