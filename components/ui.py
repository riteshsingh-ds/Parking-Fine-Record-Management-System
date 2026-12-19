"""Shared UI helpers: theme CSS, header, flash messages, validation display, downloads."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import config

CSS = """
<style>
.stApp { background: #0b1426; }
[data-testid="stSidebar"] { background: #0f1b33; border-right: 1px solid #1e2f52; }
.block-container { padding-top: 1.2rem; max-width: 1250px; }
.app-header { background: linear-gradient(135deg,#10234a 0%,#1d4ed8 100%); border: 1px solid #2a4585;
  border-radius: 14px; padding: 1.1rem 1.4rem; margin-bottom: 1rem; }
.app-title { font-size: 1.45rem; font-weight: 800; letter-spacing: .04em; color: #fff; line-height: 1.25; }
.app-tagline { color: #bcd2ff; font-size: .95rem; margin-top: .15rem; }
.app-presented { color: #dbe7ff; font-size: .85rem; margin-top: .55rem; padding-top: .5rem;
  border-top: 1px solid rgba(255,255,255,.2); }
.metric-grid { display: grid; grid-template-columns: repeat(auto-fit,minmax(180px,1fr)); gap: .75rem;
  margin: .4rem 0 1rem 0; }
.metric-card { background: #111d35; border: 1px solid #1e2f52; border-left: 4px solid #3b82f6;
  border-radius: 12px; padding: .85rem 1rem; }
.metric-card.warn { border-left-color: #f59e0b; } .metric-card.bad { border-left-color: #ef4444; }
.metric-card.good { border-left-color: #22c55e; }
.metric-label { color: #8ea6d1; font-size: .72rem; text-transform: uppercase; letter-spacing: .06em; }
.metric-value { color: #fff; font-size: 1.55rem; font-weight: 700; margin-top: .15rem; }
.metric-sub { color: #8ea6d1; font-size: .75rem; }
.status-chip { display:inline-block; padding: .1rem .6rem; border-radius: 999px; font-size: .78rem;
  font-weight: 600; background:#1e3a8a; color:#dbeafe; }
.verify-box { background:#111d35; border:1px solid #1e2f52; border-radius:12px; padding:1rem 1.2rem; }
@media (max-width: 640px) {
  .block-container { padding: .6rem .6rem 3rem .6rem; }
  .app-title { font-size: 1.05rem; } .app-tagline { font-size: .8rem; }
  .app-presented { font-size: .75rem; }
  .metric-grid { grid-template-columns: repeat(2,1fr); gap:.5rem; }
  .metric-value { font-size: 1.15rem; }
}
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


def render_header():
    e = html.escape
    st.markdown(
        f"""<div class="app-header">
        <div class="app-title">{e(config.APP_TITLE)}</div>
        <div class="app-tagline">{e(config.APP_TAGLINE)}</div>
        <div class="app-presented">Presented by <b>{e(config.PRESENTED_BY)}</b>
        &nbsp;|&nbsp; {e(config.INSTITUTE)}</div></div>""", unsafe_allow_html=True)


def metric_cards(items):
    """items: list of (label, value, sub, tone) - rendered as one responsive grid."""
    e = html.escape
    cards = "".join(
        f'<div class="metric-card {tone}"><div class="metric-label">{e(label)}</div>'
        f'<div class="metric-value">{e(str(value))}</div>'
        f'<div class="metric-sub">{e(sub)}</div></div>' for label, value, sub, tone in items)
    st.markdown(f'<div class="metric-grid">{cards}</div>', unsafe_allow_html=True)


def flash(kind: str, message: str):
    st.session_state.setdefault("_flash", []).append((kind, message))


def show_flash():
    for kind, msg in st.session_state.pop("_flash", []):
        {"success": st.success, "error": st.error, "warning": st.warning}.get(kind, st.info)(msg)
    warn = st.session_state.pop("flash_warning", None)
    if warn:
        st.warning(warn)


def show_errors(exc) -> None:
    errors = getattr(exc, "errors", None) or [str(exc)]
    for msg in errors:
        st.error(msg)


def download_row(df: pd.DataFrame, base_name: str, title: str = "", key: str = ""):
    """CSV / Excel / PDF download buttons for a DataFrame."""
    from services import report_service as rs

    c1, c2, c3 = st.columns(3)
    c1.download_button("⬇ CSV", rs.export_csv(df), f"{base_name}.csv", "text/csv", key=f"csv_{key or base_name}",
                       width="stretch")
    c2.download_button("⬇ Excel", rs.export_excel(df, base_name[:31]), f"{base_name}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       key=f"xlsx_{key or base_name}", width="stretch")
    c3.download_button("⬇ PDF", rs.export_pdf(title or base_name, df), f"{base_name}.pdf", "application/pdf",
                       key=f"pdf_{key or base_name}", width="stretch")


def pick(label, df, label_fn, key, index=None, placeholder="Select..."):
    """Searchable selectbox over a DataFrame. Returns the selected row id or None."""
    if df is None or df.empty:
        st.info(f"No records available for: {label}")
        return None
    ids = df["id"].tolist()
    labels = {int(r["id"]): label_fn(r) for _, r in df.iterrows()}
    return st.selectbox(label, ids, index=index, format_func=lambda i: labels[int(i)], key=key,
                        placeholder=placeholder)


def table(df: pd.DataFrame, hide=("id",), money_cols=(), height=None):
    cfg = {c: st.column_config.NumberColumn(c.replace("_", " ").title(), format="₹%.2f") for c in money_cols
           if c in df.columns}
    kwargs = {"height": height} if height else {}
    st.dataframe(df, hide_index=True, width="stretch", column_config=cfg, **kwargs,
                 column_order=[c for c in df.columns if c not in hide])
