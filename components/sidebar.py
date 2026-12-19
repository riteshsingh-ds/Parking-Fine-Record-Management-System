"""Sidebar: signed-in user box, unread notifications, storage notice, logout."""
from __future__ import annotations

import streamlit as st
from sqlalchemy import func, select

import auth
import config
from db import Notification, session_scope


def unread_count(user_id: int) -> int:
    with session_scope() as s:
        return s.scalar(select(func.count(Notification.id)).where(
            Notification.user_id == user_id, Notification.is_read.is_(False))) or 0


def render_sidebar(user: dict):
    with st.sidebar:
        st.markdown(f"**👤 {user['full_name']}**")
        st.caption(f"{user['role']} · @{user['username']}")
        n = unread_count(user["id"])
        if n:
            st.info(f"🔔 {n} unread notification(s) — see Home")
        if st.button("Sign out", width="stretch", key="logout_btn"):
            auth.logout()
            st.rerun()
        st.divider()
        st.caption("💾 **Storage note:** this app uses a local SQLite file. Streamlit Community Cloud "
                   "may reset local files on restart or redeploy, so export backups regularly "
                   "(Reports / User Management → Backup).")
