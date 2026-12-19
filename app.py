"""Entry point: first-time setup, login, public challan verification and role-based navigation."""
from __future__ import annotations

import streamlit as st

import auth
import config
import db
from components.ui import flash, inject_css, render_header, show_errors, show_flash
from components.sidebar import render_sidebar
from services import challan_service
from utils import ValidationError, fmt_date, fmt_money, parse_qr_payload

st.set_page_config(page_title="Parking Fine Record Management System", page_icon="🅿️", layout="wide",
                   initial_sidebar_state="auto")
inject_css()

if not st.session_state.get("_db_ready"):
    db.init_db()  # creates missing tables only; never deletes data
    st.session_state["_db_ready"] = True

render_header()


def public_verify():
    """Public QR landing page: shows limited, non-personal challan facts."""
    params = st.query_params
    number, token = params.get("verify", ""), params.get("t", "")
    st.subheader("🔎 Challan verification")
    res = challan_service.verify_challan(number, token)
    if not res:
        st.error("This challan could not be verified. The link is invalid or incomplete.")
    else:
        st.markdown('<div class="verify-box">', unsafe_allow_html=True)
        st.success("✔ Genuine challan found")
        st.write(f"**Challan no.:** {res['challan_no']}  \n**Vehicle:** {res['registration_no']}  \n"
                 f"**Zone:** {res['zone']}  \n**Violation:** {res['violation']}  \n"
                 f"**Issued:** {fmt_date(res['issue_date'])} · **Due:** {fmt_date(res['due_date'])}  \n"
                 f"**Fine:** {fmt_money(res['fine_amount'])} · **Paid:** {fmt_money(res['amount_paid'])}  \n"
                 f"**Status:** {res['status']}")
        st.markdown("</div>", unsafe_allow_html=True)
    if st.button("Go to sign in"):
        st.query_params.clear()
        st.rerun()


def setup_screen():
    st.subheader("🛠 First-time setup")
    st.info("No accounts exist yet. Create the Super Admin account. There are no default credentials.")
    with st.form("setup_form"):
        full_name = st.text_input("Full name")
        username = st.text_input("Username")
        email = st.text_input("Email")
        pw = st.text_input("Password", type="password",
                           help="Min 8 chars with upper, lower, digit and special character.")
        pw2 = st.text_input("Confirm password", type="password")
        ok = st.form_submit_button("Create Super Admin", type="primary")
    if ok:
        try:
            if pw != pw2:
                raise ValidationError("Passwords do not match.")
            auth.create_user(None, username, email, full_name, pw, config.ROLE_SUPER_ADMIN,
                             initial_setup=True)
            flash("success", "Super Admin created. Please sign in.")
            st.rerun()
        except ValidationError as exc:
            show_errors(exc)


def login_screen():
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.subheader("🔐 Sign in")
        with st.form("login_form"):
            ident = st.text_input("Username or email")
            pw = st.text_input("Password", type="password")
            ok = st.form_submit_button("Sign in", type="primary", width="stretch")
        if ok:
            try:
                auth.login_user(auth.authenticate(ident, pw))
                st.rerun()
            except ValidationError as exc:
                show_errors(exc)
        st.caption("Vehicle owners: your account is created by an administrator.")


def home():
    from pages_home import render_home  # noqa: WPS433 (kept local to keep app.py small)
    render_home(st.session_state["auth_user"])


show_flash()
if st.query_params.get("verify"):
    public_verify()
    st.stop()
if auth.needs_setup():
    setup_screen()
    st.stop()
user = auth.get_current_user()
if not user:
    login_screen()
    st.stop()

render_sidebar(user)
role = user["role"]
A, STAFF = config.ADMIN_ROLES, config.STAFF_ROLES
nav = [st.Page(home, title="Home", icon="🏠", url_path="home", default=True),
       st.Page("pages/1_Dashboard.py", title="Dashboard", icon="📊", url_path="dashboard"),
       st.Page("pages/2_Parking_Management.py", title="Parking Management", icon="🅿️", url_path="parking"),
       st.Page("pages/3_Challan_Management.py", title="Challan Management", icon="🧾", url_path="challans")]
if role in STAFF:
    nav.append(st.Page("pages/4_Reports.py", title="Reports", icon="📑", url_path="reports"))
if role in A:
    nav.append(st.Page("pages/5_User_Management.py", title="User Management", icon="👥", url_path="users"))
st.navigation(nav).run()
