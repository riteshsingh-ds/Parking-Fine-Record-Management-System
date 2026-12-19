"""Dispute workflow: Submitted -> Under Review -> Accepted/Rejected -> Resolved."""
from __future__ import annotations

import pandas as pd
from sqlalchemy import select

import config
from auth import require_permission
from db import (Challan, Dispute, User, Vehicle, VehicleOwner, add_audit, add_notification, now_local,
                session_scope, today_local)
from services.challan_service import _next_number, recompute_status
from utils import ValidationError, clean_text


def _validate_reason(reason: str):
    reason = clean_text(reason)
    words = reason.split()
    errs = []
    if len(reason) < 20:
        errs.append("Reason must be at least 20 characters.")
    if len(reason) > 1000:
        errs.append("Reason must be 1000 characters or fewer.")
    if len(words) < 4 or len(set(w.lower() for w in words)) < 3:
        errs.append("Reason must be a meaningful explanation (at least 4 words).")
    if errs:
        raise ValidationError(errs)
    return reason


def submit_dispute(actor, challan_id, reason) -> dict:
    require_permission(actor, "submit_dispute")
    reason = _validate_reason(reason)
    with session_scope() as s:
        c = s.get(Challan, challan_id)
        if c is None or (actor["role"] == config.ROLE_OWNER and c.vehicle.owner.user_id != actor["id"]):
            raise ValidationError("Challan not found.")
        if c.status in (config.ST_CANCELLED, config.ST_PAID):
            raise ValidationError(f"A '{c.status}' challan cannot be disputed.")
        if s.scalar(select(Dispute.id).where(Dispute.challan_id == c.id,
                                             Dispute.status.in_(config.OPEN_DISPUTE_STATUSES))):
            raise ValidationError("An open dispute already exists for this challan.")
        d = Dispute(dispute_no=_next_number(s, "DSP", Dispute.dispute_no, today_local()),
                    challan_id=c.id, submitted_by=actor["id"], reason=reason, status=config.DS_SUBMITTED)
        s.add(d)
        c.status = config.ST_DISPUTE
        s.flush()
        add_audit(s, actor, "DISPUTE_SUBMITTED", "disputes", d.id, c.challan_no, d.dispute_no)
        return {"id": d.id, "dispute_no": d.dispute_no}


def start_review(actor, dispute_id):
    require_permission(actor, "review_dispute")
    with session_scope() as s:
        d = s.get(Dispute, dispute_id)
        if d is None:
            raise ValidationError("Dispute not found.")
        if d.status != config.DS_SUBMITTED:
            raise ValidationError("Only submitted disputes can be moved to review.")
        d.status, d.reviewed_by = config.DS_REVIEW, actor["id"]
        add_audit(s, actor, "DISPUTE_REVIEW_STARTED", "disputes", d.id, d.challan.challan_no, d.dispute_no)


def decide(actor, dispute_id, accept: bool, remarks):
    require_permission(actor, "review_dispute")
    remarks = clean_text(remarks)
    if len(remarks) < 5:
        raise ValidationError("Review remarks (at least 5 characters) are required.")
    with session_scope() as s:
        d = s.get(Dispute, dispute_id)
        if d is None:
            raise ValidationError("Dispute not found.")
        if d.status not in config.OPEN_DISPUTE_STATUSES:
            raise ValidationError("This dispute has already been decided.")
        c = d.challan
        d.status = config.DS_ACCEPTED if accept else config.DS_REJECTED
        d.reviewed_by, d.review_remarks, d.reviewed_at = actor["id"], remarks, now_local()
        if accept:
            c.status = config.ST_CANCELLED
        else:
            c.status = config.ST_PENDING  # release the dispute hold, then recompute from payments
            recompute_status(c)
        add_audit(s, actor, "DISPUTE_ACCEPTED" if accept else "DISPUTE_REJECTED", "disputes", d.id,
                  c.challan_no, f"{d.dispute_no}: {remarks}")
        add_notification(s, d.submitted_by, f"Dispute {d.status.lower()}",
                         f"Your dispute {d.dispute_no} for challan {c.challan_no} was {d.status.lower()}. "
                         f"Remarks: {remarks}")
        return {"status": d.status, "challan_status": c.status, "paid": c.amount_paid}


def resolve(actor, dispute_id, remarks=""):
    require_permission(actor, "review_dispute")
    with session_scope() as s:
        d = s.get(Dispute, dispute_id)
        if d is None:
            raise ValidationError("Dispute not found.")
        if d.status not in (config.DS_ACCEPTED, config.DS_REJECTED):
            raise ValidationError("Only accepted or rejected disputes can be marked resolved.")
        d.status = config.DS_RESOLVED
        if clean_text(remarks):
            d.review_remarks = f"{d.review_remarks}\nResolution: {clean_text(remarks)}"
        add_audit(s, actor, "DISPUTE_RESOLVED", "disputes", d.id, d.challan.challan_no, d.dispute_no)


def list_disputes(statuses=None, owner_user_id=None, date_from=None, date_to=None, challan_id=None) -> pd.DataFrame:
    with session_scope() as s:
        stmt = (select(Dispute.id, Dispute.dispute_no, Challan.challan_no, Vehicle.registration_no,
                       Dispute.status, Dispute.reason, Dispute.review_remarks, Dispute.created_at,
                       Dispute.reviewed_at, User.full_name.label("submitted_by"))
                .join(Challan, Dispute.challan_id == Challan.id)
                .join(Vehicle, Challan.vehicle_id == Vehicle.id)
                .join(VehicleOwner, Vehicle.owner_id == VehicleOwner.id)
                .join(User, Dispute.submitted_by == User.id).order_by(Dispute.id.desc()))
        if owner_user_id is not None:
            stmt = stmt.where(VehicleOwner.user_id == owner_user_id)
        if statuses:
            stmt = stmt.where(Dispute.status.in_(list(statuses)))
        if date_from:
            stmt = stmt.where(Dispute.created_at >= pd.Timestamp(date_from).to_pydatetime())
        if date_to:
            stmt = stmt.where(Dispute.created_at < pd.Timestamp(date_to).to_pydatetime() + pd.Timedelta(days=1))
        if challan_id:
            stmt = stmt.where(Dispute.challan_id == challan_id)
        return pd.read_sql_query(stmt, s.connection())
