"""Issue challans, search/view them, record payments, handle disputes and verify challans."""
from __future__ import annotations

from datetime import datetime, time, timedelta

import streamlit as st

import auth
import config
from components import pdf_generator as pdf
from components.ui import download_row, flash, pick, show_errors, show_flash, table
from db import today_local
from services import challan_service as cs, dispute_service as ds, master_service as ms
from services import payment_service as ps
from utils import ValidationError, fmt_dt, fmt_money, parse_qr_payload

user = auth.guard(config.ALL_ROLES)
is_owner = user["role"] == config.ROLE_OWNER
owner_scope = user["id"] if is_owner else None
show_flash()
st.subheader("🧾 Challan Management")

tab_names = []
if auth.can(user, "issue_challan"):
    tab_names.append("Issue Challan")
tab_names += ["Challans", "Payments", "Disputes", "Verify"]
tabs = dict(zip(tab_names, st.tabs(tab_names)))


def evidence_from(files):
    return [(f.name, f.type, f.getvalue()) for f in (files or [])]


# ------------------------------------------------------------------------------------ issue
if "Issue Challan" in tabs:
    with tabs["Issue Challan"]:
        vehicles = ms.list_vehicles(active_only=True)
        zones, vts = ms.list_zones(active_only=True), ms.list_violation_types(active_only=True)
        if vehicles.empty or zones.empty or vts.empty:
            st.info("Before issuing a challan you need at least one active vehicle, parking zone and violation "
                    "type (plus a fine rule). Add them under Parking Management.")
        else:
            vid = pick("Vehicle", vehicles, lambda r: f"{r['registration_no']} — {r['owner_name']}", "is_veh")
            c1, c2 = st.columns(2)
            with c1:
                zid = pick("Parking zone", zones, lambda r: f"{r['code']} — {r['name']}", "is_zone")
            with c2:
                vtid = pick("Violation", vts, lambda r: f"{r['name']} ({r['category']})", "is_vt")
            c3, c4, c5 = st.columns(3)
            vdate = c3.date_input("Violation date", today_local(), max_value=today_local(), key="is_vdate")
            vtime = c4.time_input("Violation time", datetime.now().time().replace(second=0, microsecond=0), key="is_vtime")
            due = c5.date_input("Due date", today_local() + timedelta(days=config.DEFAULT_DUE_DAYS),
                                min_value=today_local(), key="is_due")
            desc = st.text_area("Violation description", key="is_desc", max_chars=1000)
            notes = st.text_area("Notes (optional)", key="is_notes", max_chars=1000)
            files = st.file_uploader("Evidence (optional — PNG, JPG or PDF, max 5 MB each)", accept_multiple_files=True,
                                     type=list(config.EVIDENCE_TYPES), key="is_files")
            fine = cs.preview_fine(zid, vtid, vdate) if zid and vtid else None
            if zid and vtid:
                st.success(f"Applicable fine: **{fmt_money(fine)}**") if fine else st.warning(
                    "No active fine rule for this zone/violation on that date — an administrator must add one.")
            st.markdown(f"Reporting officer: **{user['full_name']}**")
            if st.button("Issue challan", type="primary", disabled=not (vid and zid and vtid)):
                try:
                    res = cs.create_challan(user, vid, zid, vtid, datetime.combine(vdate, vtime), due, desc, notes,
                                            evidence_from(files))
                    st.session_state["last_challan"] = res["id"]
                    flash("success", f"Challan {res['challan_no']} issued — fine {fmt_money(res['fine_amount'])}.")
                    st.rerun()
                except ValidationError as exc:
                    show_errors(exc)
        last = st.session_state.get("last_challan")
        if last:
            d = cs.get_challan_detail(last, user)
            st.info(f"Last issued: **{d['challan_no']}**")
            st.download_button("⬇ Download challan PDF", pdf.challan_pdf(d), f"{d['challan_no']}.pdf",
                               "application/pdf", key="last_pdf")


# ------------------------------------------------------------------------------------ challans
def render_detail(cid):
    d = cs.get_challan_detail(cid, user)
    st.markdown(f"#### {d['challan_no']} — <span class='status-chip'>{d['status']}</span>", unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    c1.metric("Fine", fmt_money(d["fine_amount"]))
    c2.metric("Paid", fmt_money(d["amount_paid"]))
    c3.metric("Balance", fmt_money(d["balance"]))
    st.write(f"**Vehicle:** {d['registration_no']} ({d['vehicle_type']}) · **Owner:** {d['owner_name']}"
             + (f" · {d['owner_contact']}" if d["owner_contact"] else ""))
    st.write(f"**Zone:** {d['zone_name']} ({d['zone_code']}) — {d['zone_location']}")
    st.write(f"**Violation:** {d['violation']} · {d['category']} · {fmt_dt(d['violation_datetime'])}")
    st.write(f"**Issued:** {d['issue_date']:%d %b %Y} · **Due:** {d['due_date']:%d %b %Y} · "
             f"**Officer:** {d['officer']} · **Violation status:** {d['violation_status']}")
    st.write(f"**Description:** {d['description']}")
    if d["notes"]:
        st.write(f"**Notes:** {d['notes']}")
    st.download_button("⬇ Challan PDF", pdf.challan_pdf(d), f"{d['challan_no']}.pdf", "application/pdf",
                       key=f"pdf_{cid}")
    for e in d["evidence"]:
        name, ctype, data = cs.get_evidence(e["id"], user)
        st.download_button(f"📎 {name} ({e['size'] // 1024} KB)", data, name, ctype, key=f"ev_{e['id']}")
    if d["payments"]:
        st.markdown("**Payments**")
        table(__import__("pandas").DataFrame(d["payments"]), money_cols=("amount",))
    if d["disputes"]:
        st.markdown("**Disputes**")
        table(__import__("pandas").DataFrame(d["disputes"]), hide=())
    if d["history"]:
        with st.expander("Challan history"):
            table(__import__("pandas").DataFrame(d["history"]), hide=())
    if auth.can(user, "issue_challan"):
        with st.expander("📎 Add evidence"):
            up = st.file_uploader("Files", accept_multiple_files=True, type=list(config.EVIDENCE_TYPES), key=f"addev_{cid}")
            if st.button("Upload", key=f"addev_btn_{cid}") and up:
                try:
                    cs.add_evidence(user, cid, evidence_from(up))
                    flash("success", "Evidence added.")
                    st.rerun()
                except ValidationError as exc:
                    show_errors(exc)
    if auth.can(user, "cancel_challan"):
        with st.expander("⚙ Admin actions"):
            vs = st.selectbox("Violation status", config.VIOLATION_STATUSES,
                              index=config.VIOLATION_STATUSES.index(d["violation_status"]), key=f"vs_{cid}")
            if st.button("Update violation status", key=f"vs_btn_{cid}"):
                try:
                    cs.update_violation_status(user, cid, vs)
                    flash("success", "Violation status updated.")
                    st.rerun()
                except ValidationError as exc:
                    show_errors(exc)
            st.markdown("**Cancel challan** (destructive)")
            reason = st.text_input("Reason", key=f"cr_{cid}")
            ok = st.checkbox("I confirm I want to cancel this challan", key=f"cc_{cid}")
            if st.button("Cancel challan", key=f"cb_{cid}", disabled=not ok):
                try:
                    cs.cancel_challan(user, cid, reason)
                    flash("success", "Challan cancelled.")
                    st.rerun()
                except ValidationError as exc:
                    show_errors(exc)


with tabs["Challans"]:
    zones, vts = ms.list_zones(), ms.list_violation_types()
    f1, f2 = st.columns([2, 2])
    q = f1.text_input("Search", placeholder="challan no. or registration", key="ch_q")
    sts = f2.multiselect("Status", config.CHALLAN_STATUSES, key="ch_st")
    f3, f4 = st.columns(2)
    zf = f3.selectbox("Zone", [None] + zones["id"].tolist(), format_func=lambda i: "All zones" if i is None else
                      zones.loc[zones["id"] == i, "code"].iloc[0], key="ch_zone") if not is_owner else None
    vf = f4.selectbox("Violation", [None] + vts["id"].tolist(), format_func=lambda i: "All violations" if i is None else
                      vts.loc[vts["id"] == i, "name"].iloc[0], key="ch_vt")
    use_dates = st.checkbox("Filter by issue date", key="ch_usedate")
    dfrom = dto = None
    if use_dates:
        d1, d2 = st.columns(2)
        dfrom = d1.date_input("From", today_local() - timedelta(days=30), key="ch_from")
        dto = d2.date_input("To", today_local(), key="ch_to")
    df = cs.list_challans(q, sts, zf, vf, dfrom, dto, owner_scope)
    table(df, hide=("id", "zone_name", "vehicle_type"), money_cols=("fine_amount", "amount_paid", "balance"))
    st.caption(f"{len(df)} challan(s)")
    if not df.empty:
        if not is_owner:
            download_row(df.drop(columns=["id"]), "challans", "Challans", "ch")
        cid = pick("Open challan", df, lambda r: f"{r['challan_no']} — {r['registration_no']} — {r['status']}",
                   "ch_open", index=None)
        if cid:
            render_detail(cid)

# ------------------------------------------------------------------------------------ payments
with tabs["Payments"]:
    if auth.can(user, "record_payment"):
        st.markdown("##### Record a payment")
        out = cs.outstanding_challans()
        cid = pick("Challan with outstanding balance", out,
                   lambda r: f"{r['challan_no']} — {r['registration_no']} — due {fmt_money(r['balance'])}", "pay_ch")
        if cid:
            bal = float(out.loc[out["id"] == cid, "balance"].iloc[0])
            st.info(f"Outstanding balance: **{fmt_money(bal)}**")
            with st.form(f"pay_form_{cid}"):
                c1, c2 = st.columns(2)
                amount = c1.number_input("Amount (₹)", min_value=0.01, max_value=bal, value=bal, step=1.0)
                pdate = c2.date_input("Payment date", today_local(), max_value=today_local())
                c3, c4 = st.columns(2)
                method = c3.selectbox("Method", config.PAYMENT_METHODS)
                txn = c4.text_input("Transaction reference", help="Required for non-cash payments")
                notes = st.text_area("Notes (optional)")
                if st.form_submit_button("Record payment", type="primary"):
                    try:
                        res = ps.record_payment(user, cid, amount, pdate, method, txn, notes)
                        flash("success", f"Payment {res['payment_ref']} recorded. Challan is now {res['status']}; "
                                         f"balance {fmt_money(res['balance'])}.")
                        st.rerun()
                    except ValidationError as exc:
                        show_errors(exc)
        st.divider()
    st.markdown("##### Payment history")
    p1, p2, p3 = st.columns(3)
    psearch = p1.text_input("Search", key="pay_q", placeholder="ref, challan, vehicle")
    pmethod = p2.selectbox("Method", [None] + config.PAYMENT_METHODS, format_func=lambda m: m or "All", key="pay_m")
    pdates = p3.checkbox("Filter by date", key="pay_usedate")
    pf = pt = None
    if pdates:
        pf = st.date_input("From", today_local() - timedelta(days=30), key="pay_from")
        pt = st.date_input("To", today_local(), key="pay_to")
    pays = ps.list_payments(pf, pt, pmethod, psearch, owner_scope)
    table(pays, money_cols=("amount",))
    if not pays.empty:
        if not is_owner:
            download_row(pays.drop(columns=["id"]), "payments", "Payments", "pay")
        pid = pick("Receipt for payment", pays, lambda r: f"{r['payment_ref']} — {r['challan_no']} — {fmt_money(r['amount'])}",
                   "rc_pick", index=None)
        if pid:
            r = ps.receipt_data(pid, user)
            st.download_button("⬇ Download receipt PDF", pdf.receipt_pdf(r), f"{r['payment_ref']}.pdf",
                               "application/pdf", key=f"rc_{pid}")
            if auth.can(user, "reverse_payment") and r["status"] == "Completed":
                with st.expander("↩ Reverse this payment (destructive)"):
                    reason = st.text_input("Reason", key=f"rv_reason_{pid}")
                    ok = st.checkbox("I confirm I want to reverse this payment", key=f"rv_ok_{pid}")
                    if st.button("Reverse payment", disabled=not ok, key=f"rv_btn_{pid}"):
                        try:
                            ps.reverse_payment(user, pid, reason)
                            flash("success", "Payment reversed.")
                            st.rerun()
                        except ValidationError as exc:
                            show_errors(exc)

# ------------------------------------------------------------------------------------ disputes
with tabs["Disputes"]:
    if auth.can(user, "submit_dispute"):
        st.markdown("##### Submit a dispute")
        base = cs.list_challans(owner_user_id=owner_scope)
        base = base[~base["status"].isin([config.ST_CANCELLED, config.ST_PAID, config.ST_DISPUTE])]
        did = pick("Challan to dispute", base, lambda r: f"{r['challan_no']} — {r['registration_no']} — {r['violation']}", "ds_ch")
        reason = st.text_area("Reason for dispute (min 20 characters)", key="ds_reason", max_chars=1000)
        if st.button("Submit dispute", type="primary", disabled=not did):
            try:
                res = ds.submit_dispute(user, did, reason)
                flash("success", f"Dispute {res['dispute_no']} submitted. The challan is on hold while it is reviewed.")
                st.rerun()
            except ValidationError as exc:
                show_errors(exc)
        st.divider()
    st.markdown("##### Dispute history")
    dst = st.multiselect("Status", config.DISPUTE_STATUSES, key="ds_status")
    dis = ds.list_disputes(dst, owner_scope)
    table(dis, hide=("id",))
    if not dis.empty and auth.can(user, "review_dispute"):
        did = pick("Review dispute", dis, lambda r: f"{r['dispute_no']} — {r['challan_no']} — {r['status']}", "ds_pick", index=None)
        if did:
            r = dis[dis["id"] == did].iloc[0]
            st.write(f"**Reason:** {r['reason']}")
            if r["review_remarks"]:
                st.write(f"**Remarks:** {r['review_remarks']}")
            if r["status"] == config.DS_SUBMITTED and st.button("Start review", key=f"sr_{did}"):
                try:
                    ds.start_review(user, did)
                    flash("success", "Dispute moved to Under Review.")
                    st.rerun()
                except ValidationError as exc:
                    show_errors(exc)
            if r["status"] in config.OPEN_DISPUTE_STATUSES:
                remarks = st.text_area("Review remarks (required)", key=f"rm_{did}")
                ok = st.checkbox("I confirm this decision", key=f"dc_{did}")
                a, b = st.columns(2)
                for col, label, accept in ((a, "✅ Accept (cancels challan)", True), (b, "❌ Reject", False)):
                    if col.button(label, key=f"dec_{accept}_{did}", disabled=not ok, width="stretch"):
                        try:
                            res = ds.decide(user, did, accept, remarks)
                            msg = f"Dispute {res['status'].lower()}. Challan is now {res['challan_status']}."
                            if accept and res["paid"] > 0:
                                msg += f" Note: {fmt_money(res['paid'])} was already paid and must be refunded outside this system."
                            flash("success", msg)
                            st.rerun()
                        except ValidationError as exc:
                            show_errors(exc)
            if r["status"] in (config.DS_ACCEPTED, config.DS_REJECTED) and st.button("Mark resolved", key=f"rs_{did}"):
                try:
                    ds.resolve(user, did)
                    flash("success", "Dispute marked as resolved.")
                    st.rerun()
                except ValidationError as exc:
                    show_errors(exc)

# ------------------------------------------------------------------------------------ verify
with tabs["Verify"]:
    st.caption("Paste a challan number, or the text/link read from a challan's QR code.")
    code = st.text_input("Challan number or QR content", key="vf_code")
    if st.button("Verify", key="vf_btn") and code:
        number, token = parse_qr_payload(code)
        res = cs.verify_challan(number, token, staff=not is_owner)
        if res:
            st.success("✔ Challan found")
            st.write(res)
        else:
            st.error("No matching challan found (or the verification code is wrong).")
