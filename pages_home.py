"""Home page content (notifications, account, quick guidance)."""
from __future__ import annotations

import streamlit as st
from sqlalchemy import select, update

import auth
import config
from components.ui import flash, show_errors, show_flash
from db import Notification, session_scope
from utils import ValidationError, fmt_dt


def render_home(user: dict):
    st.subheader(f"Welcome, {user['full_name']}")
    st.caption(f"Signed in as **{user['role']}** — {config.ROLE_DESCRIPTIONS[user['role']]}")
    st.markdown("Use the navigation on the left: **Dashboard** for live statistics, **Parking Management** for "
                "zones, vehicles, violation types and fine rules, **Challan Management** for issuing challans, "
                "payments, disputes and verification.")
    with session_scope() as s:
        rows = s.scalars(select(Notification).where(Notification.user_id == user["id"])
                         .order_by(Notification.id.desc()).limit(25)).all()
        notes = [(n.id, n.title, n.message, n.created_at, n.is_read) for n in rows]
    st.markdown("### 🔔 Notifications")
    if not notes:
        st.caption("No notifications yet.")
    else:
        for nid, title, msg, created, is_read in notes:
            st.markdown(f"{'▫️' if is_read else '🔵'} **{title}** — {msg}  \n<small>{fmt_dt(created)}</small>",
                        unsafe_allow_html=True)
        if any(not n[4] for n in notes) and st.button("Mark all as read"):
            with session_scope() as s:
                s.execute(update(Notification).where(Notification.user_id == user["id"]).values(is_read=True))
            st.rerun()
    with st.expander("🔑 Change my password"):
        with st.form("pw_form", clear_on_submit=True):
            cur = st.text_input("Current password", type="password")
            new = st.text_input("New password", type="password")
            new2 = st.text_input("Confirm new password", type="password")
            go = st.form_submit_button("Update password")
        if go:
            try:
                if new != new2:
                    raise ValidationError("New passwords do not match.")
                auth.change_password(user, cur, new)
                st.success("Password updated.")
            except ValidationError as exc:
                show_errors(exc)
