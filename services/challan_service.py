"""Challan (violation record + fine) business logic."""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

import config
from auth import can, require_permission
from db import (AuditLog, Challan, ChallanEvidence, Dispute, FineRule, ParkingZone, Payment, User,
                Vehicle, VehicleOwner, ViolationType, add_audit, add_notification, now_local,
                session_scope, today_local)
from utils import ValidationError, clean_text, mask_reg, money


def _df(session, stmt) -> pd.DataFrame:
    return pd.read_sql_query(stmt, session.connection())


# --------------------------------------------------------------------------- status logic
def compute_status(fine: float, paid: float, due: date, today: date) -> str:
    if paid >= fine - 0.005:
        return config.ST_PAID
    overdue = due < today
    if paid > 0:
        return config.ST_OVERDUE if overdue else config.ST_PARTIAL
    return config.ST_OVERDUE if overdue else config.ST_PENDING


def recompute_status(challan: Challan, today: date | None = None) -> str:
    """Recalculate status from payments/due date. Cancelled & Under Dispute are manual states."""
    if challan.status in (config.ST_CANCELLED, config.ST_DISPUTE):
        return challan.status
    challan.status = compute_status(challan.fine_amount, challan.amount_paid, challan.due_date,
                                    today or today_local())
    return challan.status


def refresh_overdue() -> int:
    """Flip Pending / Partially Paid challans past their due date to Overdue."""
    with session_scope() as s:
        res = s.execute(update(Challan).where(
            Challan.status.in_([config.ST_PENDING, config.ST_PARTIAL]),
            Challan.due_date < today_local()).values(status=config.ST_OVERDUE))
        return res.rowcount or 0


# --------------------------------------------------------------------------- fine calculation
def calculate_fine(session, zone_id, vtype_id, on_date):
    """Latest active rule effective on or before `on_date`. Returns (amount, rule_id) or None."""
    rule = session.scalars(
        select(FineRule).where(FineRule.zone_id == zone_id, FineRule.violation_type_id == vtype_id,
                               FineRule.is_active.is_(True), FineRule.effective_date <= on_date)
        .order_by(FineRule.effective_date.desc(), FineRule.id.desc()).limit(1)).first()
    return (rule.amount, rule.id) if rule else None


def preview_fine(zone_id, vtype_id, on_date):
    with session_scope() as s:
        res = calculate_fine(s, zone_id, vtype_id, on_date)
        return res[0] if res else None


# --------------------------------------------------------------------------- creation
def _next_number(session, prefix_code: str, model_col, day: date) -> str:
    prefix = f"{prefix_code}{day:%Y%m%d}-"
    last = session.scalar(select(func.max(model_col)).where(model_col.like(prefix + "%")))
    n = int(last.split("-")[-1]) + 1 if last else 1
    return f"{prefix}{n:04d}"


def _validate_evidence(evidence):
    errs = []
    evidence = evidence or []
    if len(evidence) > config.MAX_EVIDENCE_FILES:
        errs.append(f"Attach at most {config.MAX_EVIDENCE_FILES} evidence files.")
    for name, ctype, data in evidence:
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in config.EVIDENCE_TYPES:
            errs.append(f"'{name}': only PNG, JPG and PDF files are allowed.")
        if len(data) > config.MAX_EVIDENCE_MB * 1024 * 1024:
            errs.append(f"'{name}' exceeds {config.MAX_EVIDENCE_MB} MB.")
        if len(data) == 0:
            errs.append(f"'{name}' is empty.")
    return errs


def create_challan(actor, vehicle_id, zone_id, violation_type_id, violation_dt: datetime,
                   due_date: date, description, notes="", evidence=None) -> dict:
    require_permission(actor, "issue_challan")
    description, notes = clean_text(description), clean_text(notes)
    issue_date, now = today_local(), now_local()
    errs = _validate_evidence(evidence)
    if len(description) < 5:
        errs.append("Describe the violation (at least 5 characters).")
    if len(description) > 1000 or len(notes) > 1000:
        errs.append("Description and notes must be 1000 characters or fewer.")
    if violation_dt > now + timedelta(minutes=5):
        errs.append("Violation date/time cannot be in the future.")
    if due_date < issue_date:
        errs.append("Due date cannot be before the issue date.")
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        v, z, vt = s.get(Vehicle, vehicle_id), s.get(ParkingZone, zone_id), s.get(ViolationType, violation_type_id)
        if v is None or z is None or vt is None:
            raise ValidationError("Select a valid vehicle, zone and violation type.")
        if not v.is_active:
            errs.append("This vehicle record is inactive.")
        if not z.is_active:
            errs.append("This parking zone is inactive.")
        if not vt.is_active:
            errs.append("This violation type is inactive.")
        if errs:
            raise ValidationError(errs)
        fine = calculate_fine(s, zone_id, violation_type_id, violation_dt.date())
        if fine is None:
            raise ValidationError("No active fine rule applies to this zone/violation on that date. "
                                  "An administrator must configure one first.")
        dup = s.scalar(select(Challan).where(
            Challan.vehicle_id == vehicle_id, Challan.zone_id == zone_id,
            Challan.violation_type_id == violation_type_id,
            func.date(Challan.violation_datetime) == violation_dt.date().isoformat(),
            Challan.status != config.ST_CANCELLED))
        if dup:
            raise ValidationError(f"Duplicate prevented: challan {dup.challan_no} already exists for this "
                                  "vehicle, zone and violation on the same day.")
        challan = None
        for _ in range(5):
            challan = Challan(
                challan_no=_next_number(s, "CH", Challan.challan_no, issue_date),
                verification_token=secrets.token_urlsafe(9)[:12], vehicle_id=vehicle_id,
                zone_id=zone_id, violation_type_id=violation_type_id, officer_id=actor["id"],
                fine_rule_id=fine[1], violation_datetime=violation_dt, issue_date=issue_date,
                due_date=due_date, fine_amount=money(fine[0]), amount_paid=0.0,
                status=config.ST_PENDING, description=description, notes=notes)
            try:
                with s.begin_nested():
                    s.add(challan)
                    s.flush()
                break
            except IntegrityError:
                challan = None
        if challan is None:
            raise ValidationError("Could not generate a unique challan. Please try again.")
        for name, ctype, data in (evidence or []):
            ext = name.rsplit(".", 1)[-1].lower()
            s.add(ChallanEvidence(challan_id=challan.id, filename=name[:200],
                                  content_type=config.EVIDENCE_TYPES[ext], data=data,
                                  uploaded_by=actor["id"]))
        recompute_status(challan)
        add_audit(s, actor, "VIOLATION_RECORDED", "challans", challan.id, challan.challan_no,
                  f"{v.registration_no} / {z.code} / {vt.code}")
        add_audit(s, actor, "CHALLAN_GENERATED", "challans", challan.id, challan.challan_no,
                  f"fine={challan.fine_amount}")
        add_notification(s, v.owner.user_id, "New challan issued",
                         f"Challan {challan.challan_no} for {v.registration_no}: "
                         f"Rs. {challan.fine_amount:,.2f}, due {due_date:%d %b %Y}.")
        return {"id": challan.id, "challan_no": challan.challan_no, "fine_amount": challan.fine_amount}


# --------------------------------------------------------------------------- queries
def list_challans(search="", statuses=None, zone_id=None, vtype_id=None, date_from=None, date_to=None,
                  owner_user_id=None, vehicle_id=None) -> pd.DataFrame:
    refresh_overdue()
    with session_scope() as s:
        stmt = (select(Challan.id, Challan.challan_no, Vehicle.registration_no.label("registration_no"),
                       Vehicle.vehicle_type, ParkingZone.code.label("zone_code"),
                       ParkingZone.name.label("zone_name"), ViolationType.name.label("violation"),
                       ViolationType.category, Challan.violation_datetime, Challan.issue_date,
                       Challan.due_date, Challan.fine_amount, Challan.amount_paid, Challan.status,
                       Challan.violation_status, User.full_name.label("officer"))
                .join(Vehicle, Challan.vehicle_id == Vehicle.id)
                .join(VehicleOwner, Vehicle.owner_id == VehicleOwner.id)
                .join(ParkingZone, Challan.zone_id == ParkingZone.id)
                .join(ViolationType, Challan.violation_type_id == ViolationType.id)
                .join(User, Challan.officer_id == User.id)
                .order_by(Challan.id.desc()))
        if owner_user_id is not None:
            stmt = stmt.where(VehicleOwner.user_id == owner_user_id)
        if search and search.strip():
            like = f"%{search.strip()}%"
            stmt = stmt.where((Challan.challan_no.ilike(like)) | (Vehicle.registration_no.ilike(like.replace(" ", ""))))
        if statuses:
            stmt = stmt.where(Challan.status.in_(list(statuses)))
        if zone_id:
            stmt = stmt.where(Challan.zone_id == zone_id)
        if vtype_id:
            stmt = stmt.where(Challan.violation_type_id == vtype_id)
        if vehicle_id:
            stmt = stmt.where(Challan.vehicle_id == vehicle_id)
        if date_from:
            stmt = stmt.where(Challan.issue_date >= date_from)
        if date_to:
            stmt = stmt.where(Challan.issue_date <= date_to)
        df = _df(s, stmt)
    df["balance"] = (df["fine_amount"] - df["amount_paid"]).round(2)
    df.loc[df["status"] == config.ST_CANCELLED, "balance"] = 0.0
    return df


def _owns(session, challan: Challan, user) -> bool:
    if user["role"] in config.STAFF_ROLES:
        return True
    return challan.vehicle.owner.user_id == user["id"]


def get_challan_detail(challan_id, user) -> dict:
    """Full challan record for display/PDF. Vehicle owners can only open their own challans."""
    refresh_overdue()
    with session_scope() as s:
        c = s.get(Challan, challan_id)
        if c is None or not _owns(s, c, user):
            raise ValidationError("Challan not found.")
        staff = user["role"] in config.STAFF_ROLES
        d = {
            "id": c.id, "challan_no": c.challan_no, "token": c.verification_token,
            "registration_no": c.vehicle.registration_no, "vehicle_type": c.vehicle.vehicle_type,
            "owner_name": c.vehicle.owner.name,
            "owner_contact": c.vehicle.owner.contact if staff else "",
            "zone_code": c.zone.code, "zone_name": c.zone.name, "zone_location": c.zone.location,
            "violation": c.violation_type.name, "category": c.violation_type.category,
            "violation_datetime": c.violation_datetime, "issue_date": c.issue_date,
            "due_date": c.due_date, "fine_amount": c.fine_amount, "amount_paid": c.amount_paid,
            "balance": 0.0 if c.status == config.ST_CANCELLED else round(c.fine_amount - c.amount_paid, 2),
            "status": c.status, "violation_status": c.violation_status,
            "description": c.description, "notes": c.notes, "officer": c.officer.full_name,
        }
        d["payments"] = [{"payment_ref": p.payment_ref, "amount": p.amount, "payment_date": p.payment_date,
                          "method": p.method, "transaction_ref": p.transaction_ref or "",
                          "status": p.status, "id": p.id}
                         for p in s.scalars(select(Payment).where(Payment.challan_id == c.id)
                                            .order_by(Payment.id))]
        d["disputes"] = [{"dispute_no": x.dispute_no, "status": x.status, "reason": x.reason,
                          "review_remarks": x.review_remarks, "created_at": x.created_at}
                         for x in s.scalars(select(Dispute).where(Dispute.challan_id == c.id)
                                            .order_by(Dispute.id))]
        d["evidence"] = [{"id": e.id, "filename": e.filename, "size": len(e.data)}
                         for e in s.scalars(select(ChallanEvidence).where(ChallanEvidence.challan_id == c.id))]
        d["history"] = [{"when": a.created_at, "who": a.username, "action": a.action, "details": a.details}
                        for a in s.scalars(select(AuditLog).where(AuditLog.reference == c.challan_no)
                                           .order_by(AuditLog.id))]
        return d


def get_evidence(evidence_id, user):
    with session_scope() as s:
        e = s.get(ChallanEvidence, evidence_id)
        if e is None or not _owns(s, s.get(Challan, e.challan_id), user):
            raise ValidationError("Evidence not found.")
        return e.filename, e.content_type, e.data


def add_evidence(actor, challan_id, evidence):
    require_permission(actor, "issue_challan")
    errs = _validate_evidence(evidence)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        c = s.get(Challan, challan_id)
        if c is None:
            raise ValidationError("Challan not found.")
        have = s.scalar(select(func.count(ChallanEvidence.id)).where(ChallanEvidence.challan_id == challan_id))
        if have + len(evidence) > config.MAX_EVIDENCE_FILES:
            raise ValidationError(f"A challan can hold at most {config.MAX_EVIDENCE_FILES} evidence files.")
        for name, _ctype, data in evidence:
            ext = name.rsplit(".", 1)[-1].lower()
            s.add(ChallanEvidence(challan_id=challan_id, filename=name[:200],
                                  content_type=config.EVIDENCE_TYPES[ext], data=data, uploaded_by=actor["id"]))
        add_audit(s, actor, "EVIDENCE_ADDED", "challans", challan_id, c.challan_no, f"{len(evidence)} file(s)")


def cancel_challan(actor, challan_id, reason):
    require_permission(actor, "cancel_challan")
    reason = clean_text(reason)
    if len(reason) < 5:
        raise ValidationError("Give a reason of at least 5 characters.")
    with session_scope() as s:
        c = s.get(Challan, challan_id)
        if c is None:
            raise ValidationError("Challan not found.")
        if c.status == config.ST_CANCELLED:
            raise ValidationError("Challan is already cancelled.")
        if c.amount_paid > 0:
            raise ValidationError("Payments exist on this challan. Reverse them before cancelling.")
        c.status = config.ST_CANCELLED
        add_audit(s, actor, "CHALLAN_CANCELLED", "challans", c.id, c.challan_no, reason)
        add_notification(s, c.vehicle.owner.user_id, "Challan cancelled", f"Challan {c.challan_no} was cancelled.")


def update_violation_status(actor, challan_id, status):
    require_permission(actor, "cancel_challan")
    if status not in config.VIOLATION_STATUSES:
        raise ValidationError("Invalid violation status.")
    with session_scope() as s:
        c = s.get(Challan, challan_id)
        if c is None:
            raise ValidationError("Challan not found.")
        c.violation_status = status
        add_audit(s, actor, "VIOLATION_STATUS", "challans", c.id, c.challan_no, status)


def verify_challan(number, token=None, staff=False):
    """Public-safe verification. Returns limited, non-personal details, or None."""
    refresh_overdue()
    number = (number or "").strip()
    with session_scope() as s:
        c = s.scalar(select(Challan).where(Challan.challan_no == number))
        if c is None or not (staff or (token and secrets.compare_digest(token, c.verification_token))):
            return None
        return {"challan_no": c.challan_no, "registration_no": c.vehicle.registration_no if staff
                else mask_reg(c.vehicle.registration_no), "zone": c.zone.name, "violation": c.violation_type.name,
                "issue_date": c.issue_date, "due_date": c.due_date, "fine_amount": c.fine_amount,
                "amount_paid": c.amount_paid, "status": c.status}


def outstanding_challans(owner_user_id=None) -> pd.DataFrame:
    df = list_challans(statuses=config.PAYABLE_STATUSES, owner_user_id=owner_user_id)
    return df[df["balance"] > 0].reset_index(drop=True)
