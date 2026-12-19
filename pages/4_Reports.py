"""Reports with date filters and CSV / Excel / PDF export."""
from __future__ import annotations

from datetime import timedelta

import streamlit as st

import auth
import config
from components.ui import download_row, show_flash, table
from db import today_local
from services import report_service as rs

user = auth.guard(config.STAFF_ROLES)
show_flash()
st.subheader("📑 Reports")
allowed = [n for n, roles in rs.REPORT_ROLES.items() if user["role"] in roles]
name = st.selectbox("Report", allowed)
c1, c2, c3 = st.columns([1, 1, 1])
use = c1.checkbox("Filter by date range", value=False)
dfrom = dto = None
if use:
    dfrom = c2.date_input("From", today_local() - timedelta(days=30))
    dto = c3.date_input("To", today_local())
    if dfrom > dto:
        st.error("'From' date must not be after 'To' date.")
        st.stop()
extra = {}
if name == "Challan Report":
    extra["status"] = st.multiselect("Status", config.CHALLAN_STATUSES) or None
elif name == "Payment Report":
    extra["method"] = st.selectbox("Method", [None] + config.PAYMENT_METHODS, format_func=lambda m: m or "All")
elif name == "Dispute Report":
    extra["statuses"] = st.multiselect("Dispute status", config.DISPUTE_STATUSES) or None

df = rs.REPORT_FUNCS[name](dfrom, dto, **extra)
sub = f"({dfrom:%d %b %Y} to {dto:%d %b %Y})" if use else "(all dates)"
st.caption(f"{len(df)} row(s) {sub}")
if df.empty:
    st.info("No records match the selected filters.")
else:
    table(df, hide=(), money_cols=[c for c in df.columns if c in ("fine_amount", "amount_paid", "balance", "amount",
          "total_fine", "total_paid", "outstanding", "collected")])
    download_row(df, name.lower().replace(" ", "_"), name, "rep")
