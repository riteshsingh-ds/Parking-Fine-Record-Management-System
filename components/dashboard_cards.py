"""Dashboard KPI cards and Plotly charts (built only from real database rows)."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

import config
from components.ui import metric_cards
from utils import fmt_money

TEMPLATE = "plotly_dark"
BLUES = ["#3b82f6", "#60a5fa", "#1d4ed8", "#93c5fd", "#22c55e", "#f59e0b", "#ef4444", "#a78bfa"]


def stat_cards(stats: dict, owner_view: bool):
    items = []
    if not owner_view:
        items.append(("Parking zones", stats["zones"], "configured", ""))
    items += [("Vehicles", stats["vehicles"], "registered" if not owner_view else "yours", ""),
              ("Total violations", stats["violations"], "all records", ""),
              ("Total challans", stats["challans"], "excluding cancelled", ""),
              ("Pending challans", stats["pending"], "awaiting payment", "warn"),
              ("Paid challans", stats["paid"], "fully settled", "good"),
              ("Overdue challans", stats["overdue"], "past due date", "bad"),
              ("Total fine amount", fmt_money(stats["total_fine"]), "excluding cancelled", ""),
              ("Collected", fmt_money(stats["collected"]), "completed payments", "good"),
              ("Outstanding", fmt_money(stats["outstanding"]), "yet to collect", "bad"),
              ("Pending disputes", stats["open_disputes"], "submitted / under review", "warn")]
    metric_cards(items)


def _style(fig):
    fig.update_layout(template=TEMPLATE, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      margin=dict(l=10, r=10, t=45, b=10), legend_title_text="")
    return fig


def _empty(title):
    st.markdown(f"**{title}**")
    st.caption("No data yet for this chart.")


def charts(ch: pd.DataFrame, pay: pd.DataFrame, date_from=None):
    ch = ch.copy()
    if date_from is not None and not ch.empty:
        ch = ch[pd.to_datetime(ch["issue_date"]) >= pd.Timestamp(date_from)]
    if not pay.empty and date_from is not None:
        pay = pay[pd.to_datetime(pay["payment_date"]) >= pd.Timestamp(date_from)]
    live = ch[ch["status"] != config.ST_CANCELLED] if not ch.empty else ch
    c1, c2 = st.columns(2)
    with c1:
        if live.empty:
            _empty("Daily challan trends")
        else:
            d = live.groupby("issue_date").size().reset_index(name="challans")
            st.plotly_chart(_style(px.line(d, x="issue_date", y="challans", markers=True,
                                           title="Daily challan trends", color_discrete_sequence=BLUES)),
                            width="stretch")
    with c2:
        if pay.empty:
            _empty("Monthly collections")
        else:
            p = pay.copy()
            p["month"] = pd.to_datetime(p["payment_date"]).dt.to_period("M").astype(str)
            m = p.groupby("month")["amount"].sum().reset_index()
            st.plotly_chart(_style(px.bar(m, x="month", y="amount", title="Monthly collections (₹)",
                                          color_discrete_sequence=BLUES)), width="stretch")
    c3, c4 = st.columns(2)
    with c3:
        if live.empty:
            _empty("Zone-wise violations")
        else:
            z = live.groupby("zone_code").size().reset_index(name="violations")
            st.plotly_chart(_style(px.bar(z, x="zone_code", y="violations", title="Zone-wise violations",
                                          color_discrete_sequence=BLUES)), width="stretch")
    with c4:
        if live.empty:
            _empty("Violation category distribution")
        else:
            k = live.groupby("category").size().reset_index(name="count")
            st.plotly_chart(_style(px.pie(k, names="category", values="count", hole=.45,
                                          title="Violation category distribution",
                                          color_discrete_sequence=BLUES)), width="stretch")
    c5, c6 = st.columns(2)
    with c5:
        if ch.empty:
            _empty("Payment status")
        else:
            s = ch.groupby("status").size().reset_index(name="count")
            st.plotly_chart(_style(px.pie(s, names="status", values="count", hole=.45, title="Payment status",
                                          color_discrete_sequence=BLUES)), width="stretch")
    with c6:
        if pay.empty and live.empty:
            _empty("Revenue trends")
        else:
            frames = []
            if not live.empty:
                a = live.groupby("issue_date")["fine_amount"].sum().cumsum().reset_index()
                a.columns, a["series"] = ["date", "amount"], "Fines issued (cumulative)"
                frames.append(a)
            if not pay.empty:
                b = pay.groupby("payment_date")["amount"].sum().cumsum().reset_index()
                b.columns, b["series"] = ["date", "amount"], "Collected (cumulative)"
                frames.append(b)
            st.plotly_chart(_style(px.line(pd.concat(frames), x="date", y="amount", color="series",
                                           title="Revenue trends (₹)", color_discrete_sequence=BLUES)),
                            width="stretch")
