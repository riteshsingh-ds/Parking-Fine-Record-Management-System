"""Dashboard: live statistics and interactive charts from the SQLite database."""
from __future__ import annotations

from datetime import timedelta

import streamlit as st

import auth
import config
from components.dashboard_cards import charts, stat_cards
from components.ui import show_flash
from db import today_local
from services import report_service

user = auth.guard(config.ALL_ROLES)
owner_view = user["role"] == config.ROLE_OWNER
show_flash()
st.subheader("📊 Dashboard" + (" — my records" if owner_view else ""))

data = report_service.dashboard_data(owner_user_id=user["id"] if owner_view else None)
stat_cards(data["stats"], owner_view)

period = st.selectbox("Chart period", ["Last 30 days", "Last 90 days", "Last 12 months", "All time"], index=3)
days = {"Last 30 days": 30, "Last 90 days": 90, "Last 12 months": 365}.get(period)
charts(data["challans"], data["payments"], today_local() - timedelta(days=days) if days else None)
if data["challans"].empty:
    st.info("No challans have been issued yet. Charts fill in automatically as real records are created.")
