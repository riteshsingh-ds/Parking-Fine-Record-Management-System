"""User administration, audit logs and database backup."""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
import streamlit as st
from sqlalchemy import select

import auth
import config
import db
from components.ui import download_row, flash, pick, show_errors, show_flash, table
from db import AuditLog, session_scope, today_local
from services import master_service as ms
from utils import ValidationError

user = auth.guard(config.ADMIN_ROLES)
show_flash()
st.subheader("👥 User Management")
tabs = st.tabs(["Users", "Create user", "Edit user", "Audit logs", "Backup"])
users = auth.list_users()
roles_ok = auth.assignable_roles(user["role"])

with tabs[0]:
    table(users, hide=("id",))

with tabs[1]:
    with st.form("user_add", clear_on_submit=True):
        c1, c2 = st.columns(2)
        full, uname = c1.text_input("Full name"), c2.text_input("Username")
        email = st.text_input("Email")
        c3, c4 = st.columns(2)
        pw, pw2 = c3.text_input("Password", type="password"), c4.text_input("Confirm password", type="password")
        role = st.selectbox("Role", roles_ok)
        owners = ms.list_owner_records(unlinked_only=True)
        owner_id = None
        if role == config.ROLE_OWNER:
            opts = [None] + owners["id"].tolist()
            owner_id = st.selectbox("Link to existing owner record (optional; matched by email otherwise)", opts,
                                    format_func=lambda i: "— none —" if i is None else
                                    f"{owners.loc[owners['id'] == i, 'name'].iloc[0]} ({owners.loc[owners['id'] == i, 'contact'].iloc[0]})")
        active = st.checkbox("Account active", True)
        if st.form_submit_button("Create user", type="primary"):
            try:
                if pw != pw2:
                    raise ValidationError("Passwords do not match.")
                auth.create_user(user, uname, email, full, pw, role, active, owner_id)
                flash("success", f"User '{uname.strip().lower()}' created.")
                st.rerun()
            except ValidationError as exc:
                show_errors(exc)

with tabs[2]:
    uid = pick("User", users, lambda r: f"{r['username']} — {r['full_name']} ({r['role']})", "um_pick")
    if uid:
        u = users[users["id"] == uid].iloc[0]
        editable_roles = sorted(set(roles_ok) | {u["role"]}, key=config.ALL_ROLES.index)
        with st.form(f"user_edit_{uid}"):
            full, email = st.text_input("Full name", u["full_name"]), st.text_input("Email", u["email"])
            role = st.selectbox("Role", editable_roles, index=editable_roles.index(u["role"]))
            active = st.checkbox("Account active", bool(u["is_active"]))
            confirm = st.checkbox("I confirm deactivating this account")
            if st.form_submit_button("Save changes", type="primary"):
                try:
                    if u["is_active"] and not active and not confirm:
                        raise ValidationError("Tick the confirmation box to deactivate this account.")
                    auth.update_user(user, uid, full, email, role, active)
                    flash("success", "User updated.")
                    st.rerun()
                except ValidationError as exc:
                    show_errors(exc)
        with st.form(f"user_pw_{uid}", clear_on_submit=True):
            st.markdown("**Reset password**")
            npw = st.text_input("New password", type="password")
            if st.form_submit_button("Reset password"):
                try:
                    auth.reset_password(user, uid, npw)
                    st.success("Password reset.")
                except ValidationError as exc:
                    show_errors(exc)

with tabs[3]:
    a1, a2, a3 = st.columns(3)
    act = a1.text_input("Action contains", placeholder="e.g. LOGIN, PAYMENT")
    who = a2.text_input("User contains")
    days = a3.selectbox("Period", [7, 30, 90, 365], index=1, format_func=lambda d: f"Last {d} days")
    with session_scope() as s:
        stmt = select(AuditLog.created_at, AuditLog.username, AuditLog.action, AuditLog.entity,
                      AuditLog.entity_id, AuditLog.reference, AuditLog.details).where(
            AuditLog.created_at >= db.now_local() - timedelta(days=days)).order_by(AuditLog.id.desc()).limit(5000)
        if act:
            stmt = stmt.where(AuditLog.action.ilike(f"%{act}%"))
        if who:
            stmt = stmt.where(AuditLog.username.ilike(f"%{who}%"))
        logs = pd.read_sql_query(stmt, s.connection())
    st.caption(f"{len(logs)} entr(ies) (max 5000 shown)")
    table(logs, hide=())
    if not logs.empty:
        download_row(logs, "audit_logs", "Audit Logs", "audit")

with tabs[4]:
    st.write("Download a full copy of the SQLite database. Streamlit Community Cloud does not guarantee that "
             "local files survive restarts or redeployments, so keep regular backups.")
    if auth.can(user, "backup_database"):
        st.download_button("⬇ Download database backup", db.backup_bytes(), f"parking_fines_{today_local():%Y%m%d}.db",
                           "application/octet-stream", key="db_backup")
