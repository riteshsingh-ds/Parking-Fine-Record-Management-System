"""Authentication, password handling, role-based access control and user administration."""
from __future__ import annotations

import re
import time
from datetime import timedelta

import bcrypt
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

import config
from db import (Role, User, VehicleOwner, add_audit, now_local, session_scope)
from utils import EMAIL_RE, USERNAME_RE, ValidationError, clean

R = config
PERMISSIONS = {
    "view_dashboard": R.ALL_ROLES,
    "manage_zones": R.ADMIN_ROLES,
    "manage_vehicles": (*R.ADMIN_ROLES, R.ROLE_OFFICER),
    "manage_violation_types": R.ADMIN_ROLES,
    "manage_fine_rules": R.ADMIN_ROLES,
    "issue_challan": (*R.ADMIN_ROLES, R.ROLE_OFFICER),
    "view_all_challans": R.STAFF_ROLES,
    "cancel_challan": R.ADMIN_ROLES,
    "record_payment": (*R.ADMIN_ROLES, R.ROLE_CASHIER),
    "reverse_payment": R.ADMIN_ROLES,
    "submit_dispute": (*R.ADMIN_ROLES, R.ROLE_OWNER),
    "review_dispute": R.ADMIN_ROLES,
    "view_reports": R.STAFF_ROLES,
    "manage_users": R.ADMIN_ROLES,
    "view_audit": R.ADMIN_ROLES,
    "backup_database": R.ADMIN_ROLES,
}


def can(user, permission: str) -> bool:
    return bool(user) and user.get("role") in PERMISSIONS.get(permission, ())


def require_permission(user, permission: str):
    if not can(user, permission):
        raise ValidationError("You do not have permission to perform this action.")


# --------------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def check_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = bcrypt.hashpw(b"timing-equaliser", bcrypt.gensalt()).decode()


def validate_password(password: str, username: str = "") -> list[str]:
    errs = []
    if len(password) < 8:
        errs.append("Password must be at least 8 characters.")
    if len(password.encode("utf-8")) > 72:
        errs.append("Password must be at most 72 bytes.")
    if not re.search(r"[A-Z]", password):
        errs.append("Password needs an uppercase letter.")
    if not re.search(r"[a-z]", password):
        errs.append("Password needs a lowercase letter.")
    if not re.search(r"[0-9]", password):
        errs.append("Password needs a digit.")
    if not re.search(r"[^A-Za-z0-9]", password):
        errs.append("Password needs a special character.")
    if username and len(username) >= 3 and username.lower() in password.lower():
        errs.append("Password must not contain the username.")
    return errs


def assignable_roles(actor_role: str) -> list[str]:
    if actor_role == R.ROLE_SUPER_ADMIN:
        return list(R.ALL_ROLES)
    if actor_role == R.ROLE_ADMIN:
        return [R.ROLE_OFFICER, R.ROLE_CASHIER, R.ROLE_OWNER]
    return []


# --------------------------------------------------------------------------- users
def needs_setup() -> bool:
    with session_scope() as s:
        return (s.scalar(select(func.count(User.id))) or 0) == 0


def _validate_identity(username, email, full_name):
    errs = []
    if not USERNAME_RE.match(username):
        errs.append("Username must be 3-30 characters: letters, digits, . _ -")
    if not EMAIL_RE.match(email) or len(email) > 120:
        errs.append("Enter a valid email address.")
    if len(full_name) < 2 or len(full_name) > 100:
        errs.append("Full name must be 2-100 characters.")
    return errs


def create_user(actor, username, email, full_name, password, role_name, is_active=True,
                owner_id=None, *, initial_setup=False) -> int:
    username, email, full_name = clean(username).lower(), clean(email).lower(), clean(full_name)
    errs = _validate_identity(username, email, full_name)
    errs += validate_password(password or "", username)
    if role_name not in R.ALL_ROLES:
        errs.append("Invalid role.")
    elif initial_setup:
        if role_name != R.ROLE_SUPER_ADMIN:
            errs.append("The first account must be a Super Admin.")
    elif actor is None or role_name not in assignable_roles(actor["role"]):
        errs.append("You are not allowed to assign this role.")
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        if initial_setup and (s.scalar(select(func.count(User.id))) or 0) > 0:
            raise ValidationError("Initial setup has already been completed.")
        if s.scalar(select(User.id).where(User.username == username)):
            errs.append("Username already exists.")
        if s.scalar(select(User.id).where(User.email == email)):
            errs.append("Email already exists.")
        if errs:
            raise ValidationError(errs)
        role = s.scalar(select(Role).where(Role.name == role_name))
        user = User(username=username, email=email, full_name=full_name,
                    password_hash=hash_password(password), role_id=role.id, is_active=bool(is_active))
        s.add(user)
        try:
            s.flush()
        except IntegrityError:
            raise ValidationError("Username or email already exists.")
        if role_name == R.ROLE_OWNER:
            _link_owner(s, user, owner_id)
        add_audit(s, actor or {"id": user.id, "username": user.username},
                  "INITIAL_SETUP" if initial_setup else "USER_CREATED", "users", user.id,
                  username, f"role={role_name}")
        return user.id


def _link_owner(session, user: User, owner_id):
    """Link a login to a vehicle-owner record (explicit id, else match by email)."""
    if owner_id:
        owner = session.get(VehicleOwner, owner_id)
        if owner and (owner.user_id in (None, user.id)):
            owner.user_id = user.id
            return
    for owner in session.scalars(select(VehicleOwner).where(
            func.lower(VehicleOwner.email) == user.email, VehicleOwner.user_id.is_(None))):
        owner.user_id = user.id


def _active_super_admins(session, excluding_id=None) -> int:
    q = (select(func.count(User.id)).join(Role).where(Role.name == R.ROLE_SUPER_ADMIN,
                                                      User.is_active.is_(True)))
    if excluding_id:
        q = q.where(User.id != excluding_id)
    return session.scalar(q) or 0


def update_user(actor, user_id, full_name, email, role_name, is_active, owner_id=None):
    full_name, email = clean(full_name), clean(email).lower()
    errs = [e for e in _validate_identity("valid_name", email, full_name)]
    if role_name not in R.ALL_ROLES:
        errs.append("Invalid role.")
    if errs:
        raise ValidationError(errs)
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            raise ValidationError("User not found.")
        current_role = u.role.name
        manageable = assignable_roles(actor["role"])
        if actor["role"] != R.ROLE_SUPER_ADMIN and current_role not in manageable:
            raise ValidationError("You cannot modify this account.")
        if role_name != current_role and role_name not in manageable:
            raise ValidationError("You are not allowed to assign this role.")
        if u.id == actor["id"] and (not is_active or role_name != current_role):
            raise ValidationError("You cannot deactivate or change the role of your own account.")
        if current_role == R.ROLE_SUPER_ADMIN and (not is_active or role_name != current_role) \
                and _active_super_admins(s, excluding_id=u.id) == 0:
            raise ValidationError("At least one active Super Admin must remain.")
        other = s.scalar(select(User.id).where(User.email == email, User.id != u.id))
        if other:
            raise ValidationError("Email already in use by another account.")
        role = s.scalar(select(Role).where(Role.name == role_name))
        changes = []
        if u.role_id != role.id:
            changes.append(f"role {current_role}->{role_name}")
        if u.is_active != bool(is_active):
            changes.append(f"active={bool(is_active)}")
        u.full_name, u.email, u.role_id, u.is_active = full_name, email, role.id, bool(is_active)
        if is_active:
            u.failed_attempts, u.locked_until = 0, None
        if role_name == R.ROLE_OWNER:
            _link_owner(s, u, owner_id)
        add_audit(s, actor, "USER_UPDATED", "users", u.id, u.username, "; ".join(changes) or "profile")


def reset_password(actor, user_id, new_password):
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            raise ValidationError("User not found.")
        if actor["role"] != R.ROLE_SUPER_ADMIN and u.role.name not in assignable_roles(actor["role"]):
            raise ValidationError("You cannot reset this account's password.")
        errs = validate_password(new_password, u.username)
        if errs:
            raise ValidationError(errs)
        u.password_hash = hash_password(new_password)
        u.failed_attempts, u.locked_until = 0, None
        add_audit(s, actor, "PASSWORD_RESET", "users", u.id, u.username)


def change_password(user, current_password, new_password):
    with session_scope() as s:
        u = s.get(User, user["id"])
        if u is None or not check_password(current_password or "", u.password_hash):
            raise ValidationError("Current password is incorrect.")
        errs = validate_password(new_password, u.username)
        if errs:
            raise ValidationError(errs)
        u.password_hash = hash_password(new_password)
        add_audit(s, user, "PASSWORD_CHANGED", "users", u.id, u.username)


def list_users():
    import pandas as pd

    with session_scope() as s:
        rows = s.execute(select(User, Role.name).join(Role, User.role_id == Role.id)
                         .order_by(User.id)).all()
        return pd.DataFrame([{
            "id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email,
            "role": r, "is_active": u.is_active, "last_login": u.last_login,
            "created_at": u.created_at} for u, r in rows],
            columns=["id", "username", "full_name", "email", "role", "is_active", "last_login",
                     "created_at"])


# --------------------------------------------------------------------------- login
def _authenticate_tx(identifier, password):
    """Returns (user_dict | None, error_message | None). Commits failure counters."""
    ident = clean(identifier).lower()
    with session_scope() as s:
        u = s.scalar(select(User).where(or_(User.username == ident, User.email == ident)))
        if u is None:
            check_password(password, _DUMMY_HASH)  # equalise timing
            return None, "Invalid username or password."
        now = now_local()
        if u.locked_until and u.locked_until > now:
            mins = int((u.locked_until - now).total_seconds() // 60) + 1
            return None, f"Too many failed attempts. Try again in about {mins} minute(s)."
        if not check_password(password, u.password_hash):
            u.failed_attempts += 1
            if u.failed_attempts >= R.MAX_FAILED_LOGINS:
                u.locked_until = now + timedelta(minutes=R.LOCKOUT_MINUTES)
                u.failed_attempts = 0
            add_audit(s, {"id": u.id, "username": u.username}, "LOGIN_FAILED", "users", u.id,
                      u.username)
            return None, "Invalid username or password."
        if not u.is_active:
            return None, "This account is deactivated. Contact an administrator."
        u.failed_attempts, u.locked_until, u.last_login = 0, None, now
        user = {"id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role.name}
        add_audit(s, user, "LOGIN", "users", u.id, u.username)
        return user, None


def authenticate(identifier, password) -> dict:
    if not clean(identifier) or not password:
        raise ValidationError("Enter your username/email and password.")
    user, err = _authenticate_tx(identifier, password)
    if err:
        raise ValidationError(err)
    return user


# --------------------------------------------------------------------------- session (Streamlit)
def login_user(user: dict):
    import streamlit as st

    st.session_state["auth_user"] = user
    st.session_state["last_active"] = time.time()


def logout():
    import streamlit as st

    user = st.session_state.get("auth_user")
    if user:
        with session_scope() as s:
            add_audit(s, user, "LOGOUT", "users", user["id"], user["username"])
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def get_current_user():
    """Return the logged-in user dict, or None if absent/expired/deactivated."""
    import streamlit as st

    u = st.session_state.get("auth_user")
    if not u:
        return None
    if time.time() - st.session_state.get("last_active", 0) > R.SESSION_TIMEOUT_MIN * 60:
        st.session_state.clear()
        st.session_state["flash_warning"] = "Your session expired. Please sign in again."
        return None
    with session_scope() as s:
        row = s.get(User, u["id"])
        if row is None or not row.is_active:
            st.session_state.clear()
            return None
        u = {"id": row.id, "username": row.username, "full_name": row.full_name,
             "role": row.role.name}
    st.session_state["auth_user"] = u
    st.session_state["last_active"] = time.time()
    return u


def guard(allowed=None):
    """Page-level access check. Stops the script if not signed in or role not allowed."""
    import streamlit as st

    user = get_current_user()
    if not user:
        st.warning("Please sign in to continue.")
        st.stop()
    if allowed is not None and user["role"] not in allowed:
        st.error("🚫 Access denied: your role cannot open this page.")
        st.stop()
    return user
