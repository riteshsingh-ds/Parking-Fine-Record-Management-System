"""Parking zones, vehicles, violation types and fine rules."""
from __future__ import annotations

from datetime import date

import streamlit as st

import auth
import config
from components.ui import download_row, flash, pick, show_errors, show_flash, table
from db import today_local
from services import challan_service, master_service as ms
from utils import ValidationError, fmt_money

user = auth.guard(config.ALL_ROLES)
show_flash()
st.subheader("🅿️ Parking Management")
is_owner = user["role"] == config.ROLE_OWNER
tabs = st.tabs(["Vehicles"] if is_owner else ["Zones", "Vehicles", "Violation Types", "Fine Rules"])

# ------------------------------------------------------------------------------------ owner view
if is_owner:
    with tabs[0]:
        mine = ms.list_vehicles(owner_user_id=user["id"])
        if mine.empty:
            st.info("No vehicles are linked to your account yet. Ask an administrator to link your vehicle.")
        else:
            table(mine)
            vid = pick("View history for", mine, lambda r: r["registration_no"], "own_hist")
            if vid:
                table(ms.vehicle_history(vid, owner_user_id=user["id"]), money_cols=("fine_amount", "amount_paid"))
    st.stop()

# ------------------------------------------------------------------------------------ zones
with tabs[0]:
    zones = ms.list_zones()
    search = st.text_input("Search zones", key="zone_search", placeholder="code, name or location")
    view = zones if not search else zones[zones.apply(lambda r: search.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
    table(view)
    if auth.can(user, "manage_zones"):
        with st.expander("➕ Add zone"):
            with st.form("zone_add", clear_on_submit=True):
                c1, c2 = st.columns(2)
                code, name = c1.text_input("Zone code"), c2.text_input("Zone name")
                loc = st.text_input("Location")
                c3, c4 = st.columns(2)
                cap = c3.number_input("Capacity", min_value=1, value=50, step=1)
                ptype = c4.selectbox("Parking type", config.PARKING_TYPES)
                desc = st.text_area("Description")
                if st.form_submit_button("Add zone", type="primary"):
                    try:
                        ms.create_zone(user, code, name, loc, cap, ptype, desc)
                        flash("success", f"Zone {code.upper()} added.")
                        st.rerun()
                    except ValidationError as exc:
                        show_errors(exc)
        with st.expander("✏️ Edit / activate / deactivate zone"):
            zid = pick("Zone", zones, lambda r: f"{r['code']} — {r['name']}", "zone_pick")
            if zid:
                z = zones[zones["id"] == zid].iloc[0]
                with st.form(f"zone_edit_{zid}"):
                    c1, c2 = st.columns(2)
                    code, name = c1.text_input("Zone code", z["code"]), c2.text_input("Zone name", z["name"])
                    loc = st.text_input("Location", z["location"])
                    c3, c4 = st.columns(2)
                    cap = c3.number_input("Capacity", min_value=1, value=int(z["capacity"]), step=1)
                    ptype = c4.selectbox("Parking type", config.PARKING_TYPES,
                                         index=config.PARKING_TYPES.index(z["parking_type"]))
                    desc = st.text_area("Description", z["description"])
                    active = st.checkbox("Active", bool(z["is_active"]))
                    confirm = st.checkbox("I confirm deactivating this zone (no new challans can use it)")
                    if st.form_submit_button("Save changes", type="primary"):
                        try:
                            if z["is_active"] and not active and not confirm:
                                raise ValidationError("Tick the confirmation box to deactivate this zone.")
                            ms.update_zone(user, zid, code, name, loc, cap, ptype, desc, active)
                            flash("success", "Zone updated.")
                            st.rerun()
                        except ValidationError as exc:
                            show_errors(exc)
    if not zones.empty:
        download_row(zones.drop(columns=["id"]), "parking_zones", "Parking Zones", "zones")

# ------------------------------------------------------------------------------------ vehicles
with tabs[1]:
    q = st.text_input("Search vehicles", key="veh_search", placeholder="registration, owner, contact or email")
    vehicles = ms.list_vehicles(q)
    table(vehicles)
    if auth.can(user, "manage_vehicles"):
        with st.expander("➕ Register vehicle"):
            with st.form("veh_add", clear_on_submit=True):
                c1, c2 = st.columns(2)
                reg = c1.text_input("Registration number", placeholder="e.g. MP04AB1234")
                vtype = c2.selectbox("Vehicle type", config.VEHICLE_TYPES)
                c3, c4 = st.columns(2)
                owner, contact = c3.text_input("Owner name"), c4.text_input("Contact number")
                c5, c6 = st.columns(2)
                email = c5.text_input("Email (optional)")
                rdate = c6.date_input("Registration date", today_local(), max_value=today_local())
                if st.form_submit_button("Register vehicle", type="primary"):
                    try:
                        ms.register_vehicle(user, reg, vtype, owner, contact, email, rdate)
                        flash("success", "Vehicle registered.")
                        st.rerun()
                    except ValidationError as exc:
                        show_errors(exc)
        with st.expander("✏️ Edit vehicle"):
            vid = pick("Vehicle", vehicles, lambda r: f"{r['registration_no']} — {r['owner_name']}", "veh_pick")
            if vid:
                v = vehicles[vehicles["id"] == vid].iloc[0]
                with st.form(f"veh_edit_{vid}"):
                    c1, c2 = st.columns(2)
                    reg = c1.text_input("Registration number", v["registration_no"])
                    vtype = c2.selectbox("Vehicle type", config.VEHICLE_TYPES,
                                         index=config.VEHICLE_TYPES.index(v["vehicle_type"]))
                    c3, c4 = st.columns(2)
                    owner, contact = c3.text_input("Owner name", v["owner_name"]), c4.text_input("Contact", v["contact"])
                    c5, c6 = st.columns(2)
                    email = c5.text_input("Email", v["email"] or "")
                    rdate = c6.date_input("Registration date", v["registration_date"], max_value=today_local())
                    active = st.checkbox("Active", bool(v["is_active"]))
                    if st.form_submit_button("Save changes", type="primary"):
                        try:
                            ms.update_vehicle(user, vid, reg, vtype, owner, contact, email, rdate, active)
                            flash("success", "Vehicle updated.")
                            st.rerun()
                        except ValidationError as exc:
                            show_errors(exc)
    with st.expander("📜 Vehicle history"):
        hid = pick("Vehicle", vehicles, lambda r: f"{r['registration_no']} — {r['owner_name']}", "veh_hist")
        if hid:
            hist = ms.vehicle_history(hid)
            if hist.empty:
                st.caption("No violations recorded for this vehicle.")
            else:
                c1, c2, c3 = st.columns(3)
                c1.metric("Challans", len(hist))
                c2.metric("Total fines", fmt_money(hist["fine_amount"].sum()))
                c3.metric("Paid", fmt_money(hist["amount_paid"].sum()))
                table(hist, money_cols=("fine_amount", "amount_paid"))
    if not vehicles.empty:
        download_row(vehicles.drop(columns=["id"]), "vehicles", "Vehicles", "veh")

# ------------------------------------------------------------------------------------ violation types
with tabs[2]:
    vts = ms.list_violation_types()
    table(vts)
    if auth.can(user, "manage_violation_types"):
        with st.expander("➕ Add violation type"):
            with st.form("vt_add", clear_on_submit=True):
                c1, c2 = st.columns(2)
                code, name = c1.text_input("Code"), c2.text_input("Name")
                cat = st.selectbox("Category", config.VIOLATION_CATEGORIES)
                desc = st.text_area("Description")
                if st.form_submit_button("Add violation type", type="primary"):
                    try:
                        ms.create_violation_type(user, code, name, cat, desc)
                        flash("success", "Violation type added.")
                        st.rerun()
                    except ValidationError as exc:
                        show_errors(exc)
        with st.expander("✏️ Edit violation type"):
            tid = pick("Violation type", vts, lambda r: f"{r['code']} — {r['name']}", "vt_pick")
            if tid:
                r = vts[vts["id"] == tid].iloc[0]
                with st.form(f"vt_edit_{tid}"):
                    c1, c2 = st.columns(2)
                    code, name = c1.text_input("Code", r["code"]), c2.text_input("Name", r["name"])
                    cat = st.selectbox("Category", config.VIOLATION_CATEGORIES,
                                       index=config.VIOLATION_CATEGORIES.index(r["category"]))
                    desc = st.text_area("Description", r["description"])
                    active = st.checkbox("Active", bool(r["is_active"]))
                    if st.form_submit_button("Save changes", type="primary"):
                        try:
                            ms.update_violation_type(user, tid, code, name, cat, desc, active)
                            flash("success", "Violation type updated.")
                            st.rerun()
                        except ValidationError as exc:
                            show_errors(exc)

# ------------------------------------------------------------------------------------ fine rules
with tabs[3]:
    st.caption("Fine amounts are set by the administrator. The latest active rule effective on the violation "
               "date applies.")
    rules = ms.list_fine_rules()
    table(rules, hide=("id", "zone_id", "violation_type_id"), money_cols=("amount",))
    zones_a, vts_a = ms.list_zones(active_only=True), ms.list_violation_types(active_only=True)
    with st.expander("🧮 Check applicable fine"):
        zc = pick("Zone", zones_a, lambda r: f"{r['code']} — {r['name']}", "calc_zone")
        vc = pick("Violation", vts_a, lambda r: f"{r['code']} — {r['name']}", "calc_vt")
        on = st.date_input("On date", today_local(), key="calc_date")
        if zc and vc:
            amt = challan_service.preview_fine(zc, vc, on)
            st.success(f"Applicable fine: **{fmt_money(amt)}**") if amt else st.warning("No active rule applies.")
    if auth.can(user, "manage_fine_rules"):
        with st.expander("➕ Add fine rule"):
            zr = pick("Zone", zones_a, lambda r: f"{r['code']} — {r['name']}", "rule_zone")
            vr = pick("Violation type", vts_a, lambda r: f"{r['code']} — {r['name']}", "rule_vt")
            with st.form("rule_add", clear_on_submit=False):
                amount = st.number_input("Fine amount (₹)", min_value=0.0, value=0.0, step=10.0)
                eff = st.date_input("Effective date", today_local())
                active = st.checkbox("Rule active", True)
                if st.form_submit_button("Add rule", type="primary"):
                    try:
                        if not zr or not vr:
                            raise ValidationError("Select a zone and a violation type first.")
                        ms.create_fine_rule(user, zr, vr, amount, eff, active)
                        flash("success", "Fine rule added.")
                        st.rerun()
                    except ValidationError as exc:
                        show_errors(exc)
        with st.expander("✏️ Edit rule amount / status"):
            rid = pick("Rule", rules, lambda r: f"{r['zone']} · {r['violation']} · from {r['effective_date']} · {fmt_money(r['amount'])}", "rule_pick")
            if rid:
                r = rules[rules["id"] == rid].iloc[0]
                with st.form(f"rule_edit_{rid}"):
                    amount = st.number_input("Fine amount (₹)", min_value=0.0, value=float(r["amount"]), step=10.0)
                    active = st.checkbox("Rule active", bool(r["is_active"]))
                    if st.form_submit_button("Save", type="primary"):
                        try:
                            ms.update_fine_rule(user, rid, amount, active)
                            flash("success", "Fine rule updated. Existing challans keep their issued amount.")
                            st.rerun()
                        except ValidationError as exc:
                            show_errors(exc)
