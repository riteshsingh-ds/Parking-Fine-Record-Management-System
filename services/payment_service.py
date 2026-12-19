"""Manual payment records, partial payments and receipts. No online gateway is integrated."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import func, select

import config
from auth import require_permission
from db import (Challan, ParkingZone, Payment, User, Vehicle, VehicleOwner, add_audit,
                add_notification, now_local, session_scope, today_local)
from services.challan_service import _next_number, recompute_status, refresh_overdue
from utils import ValidationError, clean, clean_text, money


def record_payment(actor, challan_id, amount, payment_date: date, method, transaction_ref="", notes="") -> dict:
    require_permission(actor, "record_payment")
    transaction_ref, notes = clean(transaction_ref), clean_text(notes)
    errs = []
    try:
        amount = money(amount)
        if amount <= 0:
            errs.append("Amount must be greater than zero.")
    except (TypeError, ValueError):
        errs.append("Amount must be a number.")
        amount = 0
    if method not in config.PAYMENT_METHODS:
        errs.append("Select a valid payment method.")
    if method in config.NON_CASH_METHODS and len(transaction_ref) < 4:
        errs.append("A transaction reference (at least 4 characters) is required for non-cash payments.")
    if len(transaction_ref) > 60:
        errs.append("Transaction reference is too long.")
    if not isinstance(payment_date, date) or payment_date > today_local():
        errs.append("Payment date cannot be in the future.")
    if errs:
        raise ValidationError(errs)
    refresh_overdue()
    with session_scope() as s:
        c = s.get(Challan, challan_id)
        if c is None:
            raise ValidationError("Challan not found.")
        if payment_date < c.issue_date:
            raise ValidationError("Payment date cannot be before the challan issue date.")
        if c.status not in config.PAYABLE_STATUSES:
            raise ValidationError(f"Payments cannot be recorded while the challan is '{c.status}'.")
        balance = round(c.fine_amount - c.amount_paid, 2)
        if balance <= 0:
            raise ValidationError("This challan is already fully paid.")
        if amount > balance + 0.005:
            raise ValidationError(f"Amount exceeds the outstanding balance of Rs. {balance:,.2f}.")
        if transaction_ref and s.scalar(select(Payment.id).where(
                func.lower(Payment.transaction_ref) == transaction_ref.lower())):
            raise ValidationError("Duplicate payment prevented: this transaction reference is already recorded.")
        recent = s.scalar(select(Payment.id).where(
            Payment.challan_id == challan_id, Payment.amount == amount, Payment.method == method,
            Payment.payment_date == payment_date, Payment.status == "Completed",
            Payment.created_at >= now_local() - timedelta(minutes=2)))
        if recent:
            raise ValidationError("Duplicate payment prevented: an identical payment was recorded moments ago.")
        p = Payment(payment_ref=_next_number(s, "PAY", Payment.payment_ref, today_local()), challan_id=c.id,
                    amount=amount, payment_date=payment_date, method=method,
                    transaction_ref=transaction_ref or None, received_by=actor["id"], notes=notes)
        s.add(p)
        c.amount_paid = round(c.amount_paid + amount, 2)
        recompute_status(c)
        s.flush()
        add_audit(s, actor, "PAYMENT_RECORDED", "payments", p.id, c.challan_no,
                  f"{p.payment_ref} amount={amount} method={method}")
        add_notification(s, c.vehicle.owner.user_id, "Payment received",
                         f"Rs. {amount:,.2f} received for challan {c.challan_no}. Status: {c.status}.")
        return {"id": p.id, "payment_ref": p.payment_ref, "status": c.status,
                "balance": round(c.fine_amount - c.amount_paid, 2)}


def reverse_payment(actor, payment_id, reason):
    require_permission(actor, "reverse_payment")
    reason = clean_text(reason)
    if len(reason) < 5:
        raise ValidationError("Give a reason of at least 5 characters.")
    with session_scope() as s:
        p = s.get(Payment, payment_id)
        if p is None:
            raise ValidationError("Payment not found.")
        if p.status != "Completed":
            raise ValidationError("This payment is already reversed.")
        c = p.challan
        p.status = "Reversed"
        c.amount_paid = max(0.0, round(c.amount_paid - p.amount, 2))
        recompute_status(c)
        add_audit(s, actor, "PAYMENT_REVERSED", "payments", p.id, c.challan_no, f"{p.payment_ref}: {reason}")


def list_payments(date_from=None, date_to=None, method=None, search="", owner_user_id=None,
                  challan_id=None) -> pd.DataFrame:
    with session_scope() as s:
        stmt = (select(Payment.id, Payment.payment_ref, Challan.challan_no, Vehicle.registration_no,
                       Payment.amount, Payment.payment_date, Payment.method, Payment.transaction_ref,
                       Payment.status, User.full_name.label("received_by"), Payment.notes)
                .join(Challan, Payment.challan_id == Challan.id)
                .join(Vehicle, Challan.vehicle_id == Vehicle.id)
                .join(VehicleOwner, Vehicle.owner_id == VehicleOwner.id)
                .join(User, Payment.received_by == User.id).order_by(Payment.id.desc()))
        if owner_user_id is not None:
            stmt = stmt.where(VehicleOwner.user_id == owner_user_id)
        if date_from:
            stmt = stmt.where(Payment.payment_date >= date_from)
        if date_to:
            stmt = stmt.where(Payment.payment_date <= date_to)
        if method:
            stmt = stmt.where(Payment.method == method)
        if challan_id:
            stmt = stmt.where(Payment.challan_id == challan_id)
        if search and search.strip():
            like = f"%{search.strip()}%"
            stmt = stmt.where(Payment.payment_ref.ilike(like) | Challan.challan_no.ilike(like)
                              | Vehicle.registration_no.ilike(like) | Payment.transaction_ref.ilike(like))
        return pd.read_sql_query(stmt, s.connection())


def receipt_data(payment_id, user) -> dict:
    with session_scope() as s:
        p = s.get(Payment, payment_id)
        if p is None:
            raise ValidationError("Payment not found.")
        c = p.challan
        if user["role"] not in config.STAFF_ROLES and c.vehicle.owner.user_id != user["id"]:
            raise ValidationError("Payment not found.")
        return {"payment_ref": p.payment_ref, "challan_no": c.challan_no,
                "registration_no": c.vehicle.registration_no, "owner_name": c.vehicle.owner.name,
                "zone": c.zone.name, "violation": c.violation_type.name, "amount": p.amount,
                "payment_date": p.payment_date, "method": p.method,
                "transaction_ref": p.transaction_ref or "", "status": p.status,
                "received_by": p.received_by and s.get(User, p.received_by).full_name,
                "fine_amount": c.fine_amount, "total_paid": c.amount_paid,
                "balance": 0.0 if c.status == config.ST_CANCELLED else round(c.fine_amount - c.amount_paid, 2),
                "challan_status": c.status}
