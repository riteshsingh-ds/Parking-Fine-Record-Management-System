"""CRUD for master data: zones, vehicles/owners, violation types and fine rules."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

import config
from auth import require_permission
from db import (Challan, FineRule, ParkingZone, User, Vehicle, VehicleOwner, ViolationType, Role,
                add_audit, session_scope, today_local)
from utils import (CODE_RE, EMAIL_RE, PHONE_RE, REG_RE, ValidationError, clean, clean_text, money,
                   normalize_phone, normalize_reg)


def _df(session, stmt) -> pd.DataFrame:
    return pd.read_sql_query(stmt, session.connection())


# --------------------------------------------------------------------------- zones
def _check_zone(code, name, location, capacity, parking_type):
    errs = []
    if not CODE_RE.match(code):
        errs.append("Zone code must be 2-20 characters: A-Z, 0-9, - or _.")
    if not 2 <= len(name) <= 100:
        errs.append("Zone name must be 2-100 characters.")
    if not 2 <= len(location) <= 200:
        errs.append("Location must be 2-200 characters.")
    try:
        if int(capacity) < 1 or int(capacity) > 100000:
            errs.append("Capacity must be between 1 and 100000.")
    except (TypeError, ValueError):
        errs.append("Capacity must be a whole number.")
    if parking_type not in config.PARKING_TYPES:
        errs.append("Select a valid parking type.")
    return errs


def create_zone(actor, code, name, location, capacity, parking_type, description="") -> int:
    require_permission(actor, "manage_zones")
    code, name, location = clean(code).upper(), clean(name), clean(location)
    errs = _check_zone(code, name, location, capacity, parking_type)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        if s.scalar(select(ParkingZone.id).where(ParkingZone.code == code)):
            raise ValidationError("A zone with this code already exists.")
        z = ParkingZone(code=code, name=name, location=location, capacity=int(capacity),
                        parking_type=parking_type, description=clean_text(description))
        s.add(z)
        s.flush()
        add_audit(s, actor, "ZONE_CREATED", "parking_zones", z.id, code, name)
        return z.id


def update_zone(actor, zone_id, code, name, location, capacity, parking_type, description, is_active):
    require_permission(actor, "manage_zones")
    code, name, location = clean(code).upper(), clean(name), clean(location)
    errs = _check_zone(code, name, location, capacity, parking_type)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        z = s.get(ParkingZone, zone_id)
        if z is None:
            raise ValidationError("Zone not found.")
        if s.scalar(select(ParkingZone.id).where(ParkingZone.code == code, ParkingZone.id != zone_id)):
            raise ValidationError("Another zone already uses this code.")
        z.code, z.name, z.location, z.capacity = code, name, location, int(capacity)
        z.parking_type, z.description, z.is_active = parking_type, clean_text(description), bool(is_active)
        add_audit(s, actor, "ZONE_UPDATED", "parking_zones", z.id, code,
                  f"active={bool(is_active)}")


def list_zones(active_only=False) -> pd.DataFrame:
    with session_scope() as s:
        stmt = select(ParkingZone.id, ParkingZone.code, ParkingZone.name, ParkingZone.location,
                      ParkingZone.capacity, ParkingZone.parking_type, ParkingZone.description,
                      ParkingZone.is_active).order_by(ParkingZone.code)
        if active_only:
            stmt = stmt.where(ParkingZone.is_active.is_(True))
        return _df(s, stmt)


# --------------------------------------------------------------------------- vehicles
def _check_vehicle(reg, vehicle_type, owner_name, contact, email, reg_date):
    errs = []
    if not REG_RE.match(reg):
        errs.append("Registration number must be 4-14 letters/digits (spaces and hyphens ignored).")
    if vehicle_type not in config.VEHICLE_TYPES:
        errs.append("Select a valid vehicle type.")
    if not 2 <= len(owner_name) <= 100:
        errs.append("Owner name must be 2-100 characters.")
    if not PHONE_RE.match(contact):
        errs.append("Contact number must be 10-15 digits (optional leading +).")
    if email and (not EMAIL_RE.match(email) or len(email) > 120):
        errs.append("Enter a valid email address or leave it blank.")
    if not isinstance(reg_date, date) or reg_date > today_local():
        errs.append("Registration date cannot be in the future.")
    return errs


def register_vehicle(actor, registration_no, vehicle_type, owner_name, contact, email,
                     registration_date) -> int:
    require_permission(actor, "manage_vehicles")
    reg, owner_name = normalize_reg(registration_no), clean(owner_name)
    contact, email = normalize_phone(contact), clean(email).lower()
    errs = _check_vehicle(reg, vehicle_type, owner_name, contact, email, registration_date)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        if s.scalar(select(Vehicle.id).where(Vehicle.registration_no == reg)):
            raise ValidationError("This registration number is already registered.")
        owner = None
        if email:
            owner = s.scalar(select(VehicleOwner).where(func.lower(VehicleOwner.email) == email))
        if owner is None:
            owner = s.scalar(select(VehicleOwner).where(VehicleOwner.contact == contact,
                                                        func.lower(VehicleOwner.name) == owner_name.lower()))
        if owner is None:
            owner = VehicleOwner(name=owner_name, contact=contact, email=email or None)
            s.add(owner)
            s.flush()
            if email:  # link to an existing Vehicle Owner login with the same email
                login = s.scalar(select(User).join(Role).where(User.email == email,
                                                               Role.name == config.ROLE_OWNER))
                if login:
                    owner.user_id = login.id
        v = Vehicle(registration_no=reg, vehicle_type=vehicle_type, owner_id=owner.id,
                    registration_date=registration_date)
        s.add(v)
        s.flush()
        add_audit(s, actor, "VEHICLE_REGISTERED", "vehicles", v.id, reg, f"owner={owner_name}")
        return v.id


def update_vehicle(actor, vehicle_id, registration_no, vehicle_type, owner_name, contact, email,
                   registration_date, is_active):
    require_permission(actor, "manage_vehicles")
    reg, owner_name = normalize_reg(registration_no), clean(owner_name)
    contact, email = normalize_phone(contact), clean(email).lower()
    errs = _check_vehicle(reg, vehicle_type, owner_name, contact, email, registration_date)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        v = s.get(Vehicle, vehicle_id)
        if v is None:
            raise ValidationError("Vehicle not found.")
        if s.scalar(select(Vehicle.id).where(Vehicle.registration_no == reg, Vehicle.id != vehicle_id)):
            raise ValidationError("Another vehicle already has this registration number.")
        v.registration_no, v.vehicle_type = reg, vehicle_type
        v.registration_date, v.is_active = registration_date, bool(is_active)
        v.owner.name, v.owner.contact, v.owner.email = owner_name, contact, email or None
        add_audit(s, actor, "VEHICLE_UPDATED", "vehicles", v.id, reg, f"active={bool(is_active)}")


def list_vehicles(search="", owner_user_id=None, active_only=False) -> pd.DataFrame:
    with session_scope() as s:
        stmt = (select(Vehicle.id, Vehicle.registration_no, Vehicle.vehicle_type,
                       VehicleOwner.name.label("owner_name"), VehicleOwner.contact,
                       VehicleOwner.email, Vehicle.registration_date, Vehicle.is_active)
                .join(VehicleOwner, Vehicle.owner_id == VehicleOwner.id)
                .order_by(Vehicle.registration_no))
        if owner_user_id is not None:
            stmt = stmt.where(VehicleOwner.user_id == owner_user_id)
        if active_only:
            stmt = stmt.where(Vehicle.is_active.is_(True))
        search = clean(search)
        if search:
            like = f"%{search}%"
            stmt = stmt.where(or_(Vehicle.registration_no.like(f"%{normalize_reg(search)}%"),
                                  VehicleOwner.name.ilike(like), VehicleOwner.contact.like(like),
                                  VehicleOwner.email.ilike(like)))
        return _df(s, stmt)


def vehicle_history(vehicle_id, owner_user_id=None) -> pd.DataFrame:
    with session_scope() as s:
        stmt = (select(Challan.challan_no, Challan.violation_datetime, ParkingZone.code.label("zone"),
                       ViolationType.name.label("violation"), Challan.fine_amount,
                       Challan.amount_paid, Challan.status, Challan.due_date)
                .join(ParkingZone, Challan.zone_id == ParkingZone.id)
                .join(ViolationType, Challan.violation_type_id == ViolationType.id)
                .join(Vehicle, Challan.vehicle_id == Vehicle.id)
                .join(VehicleOwner, Vehicle.owner_id == VehicleOwner.id)
                .where(Challan.vehicle_id == vehicle_id).order_by(Challan.violation_datetime.desc()))
        if owner_user_id is not None:
            stmt = stmt.where(VehicleOwner.user_id == owner_user_id)
        return _df(s, stmt)


def list_owner_records(unlinked_only=False) -> pd.DataFrame:
    with session_scope() as s:
        stmt = select(VehicleOwner.id, VehicleOwner.name, VehicleOwner.contact, VehicleOwner.email,
                      VehicleOwner.user_id).order_by(VehicleOwner.name)
        if unlinked_only:
            stmt = stmt.where(VehicleOwner.user_id.is_(None))
        return _df(s, stmt)


# --------------------------------------------------------------------------- violation types
def _check_vtype(code, name, category):
    errs = []
    if not CODE_RE.match(code):
        errs.append("Violation code must be 2-20 characters: A-Z, 0-9, - or _.")
    if not 2 <= len(name) <= 100:
        errs.append("Violation name must be 2-100 characters.")
    if category not in config.VIOLATION_CATEGORIES:
        errs.append("Select a valid category.")
    return errs


def create_violation_type(actor, code, name, category, description="") -> int:
    require_permission(actor, "manage_violation_types")
    code, name = clean(code).upper(), clean(name)
    errs = _check_vtype(code, name, category)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        if s.scalar(select(ViolationType.id).where(ViolationType.code == code)):
            raise ValidationError("A violation type with this code already exists.")
        vt = ViolationType(code=code, name=name, category=category, description=clean_text(description))
        s.add(vt)
        s.flush()
        add_audit(s, actor, "VIOLATION_TYPE_CREATED", "violation_types", vt.id, code, name)
        return vt.id


def update_violation_type(actor, vtype_id, code, name, category, description, is_active):
    require_permission(actor, "manage_violation_types")
    code, name = clean(code).upper(), clean(name)
    errs = _check_vtype(code, name, category)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        vt = s.get(ViolationType, vtype_id)
        if vt is None:
            raise ValidationError("Violation type not found.")
        if s.scalar(select(ViolationType.id).where(ViolationType.code == code, ViolationType.id != vtype_id)):
            raise ValidationError("Another violation type already uses this code.")
        vt.code, vt.name, vt.category = code, name, category
        vt.description, vt.is_active = clean_text(description), bool(is_active)
        add_audit(s, actor, "VIOLATION_TYPE_UPDATED", "violation_types", vt.id, code,
                  f"active={bool(is_active)}")


def list_violation_types(active_only=False) -> pd.DataFrame:
    with session_scope() as s:
        stmt = select(ViolationType.id, ViolationType.code, ViolationType.name, ViolationType.category,
                      ViolationType.description, ViolationType.is_active).order_by(ViolationType.code)
        if active_only:
            stmt = stmt.where(ViolationType.is_active.is_(True))
        return _df(s, stmt)


# --------------------------------------------------------------------------- fine rules
def _check_rule(amount, effective_date):
    errs = []
    try:
        if not 0 < money(amount) <= 1_000_000:
            errs.append("Fine amount must be greater than 0 and at most 1,000,000.")
    except (TypeError, ValueError):
        errs.append("Fine amount must be a number.")
    if not isinstance(effective_date, date):
        errs.append("Select an effective date.")
    return errs


def create_fine_rule(actor, zone_id, violation_type_id, amount, effective_date, is_active=True) -> int:
    require_permission(actor, "manage_fine_rules")
    errs = _check_rule(amount, effective_date)
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        z, vt = s.get(ParkingZone, zone_id), s.get(ViolationType, violation_type_id)
        if z is None or vt is None:
            raise ValidationError("Select a valid zone and violation type.")
        if s.scalar(select(FineRule.id).where(FineRule.zone_id == zone_id,
                                              FineRule.violation_type_id == violation_type_id,
                                              FineRule.effective_date == effective_date)):
            raise ValidationError("A rule for this zone, violation and effective date already exists.")
        r = FineRule(zone_id=zone_id, violation_type_id=violation_type_id, amount=money(amount),
                     effective_date=effective_date, is_active=bool(is_active))
        s.add(r)
        s.flush()
        add_audit(s, actor, "FINE_RULE_CREATED", "fine_rules", r.id, f"{z.code}/{vt.code}",
                  f"amount={money(amount)} from {effective_date}")
        return r.id


def update_fine_rule(actor, rule_id, amount, is_active):
    require_permission(actor, "manage_fine_rules")
    errs = _check_rule(amount, date.today())
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        r = s.get(FineRule, rule_id)
        if r is None:
            raise ValidationError("Rule not found.")
        old = r.amount
        r.amount, r.is_active = money(amount), bool(is_active)
        add_audit(s, actor, "FINE_RULE_UPDATED", "fine_rules", r.id, f"{r.zone.code}/{r.violation_type.code}",
                  f"amount {old}->{money(amount)}, active={bool(is_active)}")


def list_fine_rules() -> pd.DataFrame:
    with session_scope() as s:
        stmt = (select(FineRule.id, ParkingZone.code.label("zone"), ViolationType.name.label("violation"),
                       FineRule.amount, FineRule.effective_date, FineRule.is_active,
                       FineRule.zone_id, FineRule.violation_type_id)
                .join(ParkingZone, FineRule.zone_id == ParkingZone.id)
                .join(ViolationType, FineRule.violation_type_id == ViolationType.id)
                .order_by(ParkingZone.code, ViolationType.name, FineRule.effective_date.desc()))
        return _df(s, stmt)
