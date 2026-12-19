import sys
from datetime import date, datetime, timedelta
from io import BytesIO

import pandas as pd
import pytest

import auth
import config
from components import pdf_generator as pdf
from db import Challan, session_scope
from services import challan_service as cs, dispute_service as ds, master_service as ms, payment_service as ps
from services import report_service as rs
from utils import ValidationError, build_qr_payload, parse_qr_payload


def issue(w, **kw):
    args = dict(vehicle_id=w["vid"], zone_id=w["zid"], violation_type_id=w["vtid"],
                violation_dt=datetime.now() - timedelta(hours=2), due_date=date.today() + timedelta(days=10),
                description="Parked in a no parking bay")
    args.update(kw)
    return cs.create_challan(w["officer"], **args)


# ---------------------------------------------------------------- zones / vehicles / rules
def test_zone_crud_and_duplicates(world):
    a = world["admin"]
    zid = ms.create_zone(a, "z2", "Library", "Block B", 20, "Campus")
    with pytest.raises(ValidationError):
        ms.create_zone(a, "Z2", "Again", "Block B", 20, "Campus")
    ms.update_zone(a, zid, "Z2", "Library Lot", "Block B", 25, "Street", "d", False)
    z = ms.list_zones().query("code=='Z2'").iloc[0]
    assert z["name"] == "Library Lot" and z["capacity"] == 25 and not z["is_active"]
    assert "Z2" not in ms.list_zones(active_only=True)["code"].tolist()


def test_zone_validation(world):
    with pytest.raises(ValidationError) as e:
        ms.create_zone(world["admin"], "!", "", "", 0, "Nope")
    assert len(e.value.errors) >= 4


def test_vehicle_register_edit_search_history(world):
    assert ms.list_vehicles("mp04ab1234").shape[0] == 1          # normalised registration
    assert ms.list_vehicles("Owner One").shape[0] == 1
    with pytest.raises(ValidationError):
        ms.register_vehicle(world["officer"], "MP04-AB-1234", "Car", "X Person", "9876543210", "", date.today())
    with pytest.raises(ValidationError):
        ms.register_vehicle(world["officer"], "bad!", "Car", "X Person", "12", "bad-email", date.today() + timedelta(days=1))
    ms.update_vehicle(world["officer"], world["vid"], "MP04AB1234", "SUV", "Owner One", "9876543210",
                      "owner1@example.com", date.today(), True)
    assert ms.list_vehicles("MP04AB1234").iloc[0]["vehicle_type"] == "SUV"
    issue(world)
    assert len(ms.vehicle_history(world["vid"])) == 1


def test_vehicle_email_links_owner_login(world):
    mine = ms.list_vehicles(owner_user_id=world["owner"]["id"])
    assert len(mine) == 1 and mine.iloc[0]["registration_no"] == "MP04AB1234"


def test_fine_rule_unique_and_latest_rule_applies(world):
    a, zid, vtid = world["admin"], world["zid"], world["vtid"]
    with pytest.raises(ValidationError):
        ms.create_fine_rule(a, zid, vtid, 600, date.today() - timedelta(days=30))
    with pytest.raises(ValidationError):
        ms.create_fine_rule(a, zid, vtid, -5, date.today())
    ms.create_fine_rule(a, zid, vtid, 800, date.today())
    assert cs.preview_fine(zid, vtid, date.today() - timedelta(days=1)) == 500
    assert cs.preview_fine(zid, vtid, date.today()) == 800
    assert cs.preview_fine(zid, vtid, date.today() - timedelta(days=60)) is None


# ---------------------------------------------------------------- challans
def test_challan_creation_uses_configured_fine_and_number_format(world):
    r = issue(world)
    assert r["fine_amount"] == 500
    assert r["challan_no"].startswith("CH" + date.today().strftime("%Y%m%d") + "-")
    r2 = issue(world, violation_dt=datetime.now() - timedelta(days=1, hours=3))
    assert r2["challan_no"] != r["challan_no"]


def test_challan_fine_is_snapshot(world):
    r = issue(world)
    ms.create_fine_rule(world["admin"], world["zid"], world["vtid"], 900, date.today() + timedelta(days=1))
    ms.update_fine_rule(world["admin"], 1, 700, True)
    assert cs.get_challan_detail(r["id"], world["admin"])["fine_amount"] == 500


def test_duplicate_challan_prevented(world):
    issue(world)
    with pytest.raises(ValidationError) as e:
        issue(world, violation_dt=datetime.now() - timedelta(hours=1))
    assert "Duplicate" in str(e.value)


def test_challan_validations(world):
    with pytest.raises(ValidationError):
        issue(world, violation_dt=datetime.now() + timedelta(days=2))
    with pytest.raises(ValidationError):
        issue(world, due_date=date.today() - timedelta(days=1))
    with pytest.raises(ValidationError):
        issue(world, description="x")
    z2 = ms.create_zone(world["admin"], "NR", "No Rule Zone", "Somewhere", 5, "Street")
    with pytest.raises(ValidationError) as e:
        issue(world, zone_id=z2)
    assert "fine rule" in str(e.value)
    with pytest.raises(ValidationError):  # cashier cannot issue
        cs.create_challan(world["cashier"], world["vid"], world["zid"], world["vtid"], datetime.now(),
                          date.today() + timedelta(days=3), "valid description")


def test_inactive_zone_blocks_challan(world):
    ms.update_zone(world["admin"], world["zid"], "Z1", "Main Gate", "Block A", 40, "Campus", "", False)
    with pytest.raises(ValidationError):
        issue(world)


def test_evidence_upload_and_validation(world):
    r = issue(world, evidence=[("proof.png", "image/png", b"\x89PNG fake-bytes")])
    d = cs.get_challan_detail(r["id"], world["officer"])
    name, ctype, data = cs.get_evidence(d["evidence"][0]["id"], world["officer"])
    assert name == "proof.png" and data.startswith(b"\x89PNG")
    with pytest.raises(ValidationError):
        issue(world, violation_dt=datetime.now() - timedelta(days=3), evidence=[("x.exe", "x", b"abc")])


def test_overdue_status_refresh(world):
    r = issue(world)
    with session_scope() as s:
        c = s.get(Challan, r["id"])
        c.due_date = date.today() - timedelta(days=1)
    assert cs.list_challans().iloc[0]["status"] == config.ST_OVERDUE


def test_search_and_filters(world):
    r = issue(world)
    assert len(cs.list_challans(search=r["challan_no"])) == 1
    assert len(cs.list_challans(search="mp04ab")) == 1
    assert len(cs.list_challans(statuses=[config.ST_PAID])) == 0
    assert len(cs.list_challans(zone_id=world["zid"], date_from=date.today(), date_to=date.today())) == 1


def test_owner_sees_only_own_challans(world):
    r = issue(world)
    other = auth.create_user(world["admin"], "owner2", "owner2@example.com", "Owner Two", "Str0ng!Pass", config.ROLE_OWNER)
    o2 = auth.authenticate("owner2", "Str0ng!Pass")
    assert len(cs.list_challans(owner_user_id=world["owner"]["id"])) == 1
    assert len(cs.list_challans(owner_user_id=o2["id"])) == 0
    assert cs.get_challan_detail(r["id"], world["owner"])["challan_no"] == r["challan_no"]
    with pytest.raises(ValidationError):
        cs.get_challan_detail(r["id"], o2)


def test_cancel_challan_rules(world):
    r = issue(world)
    with pytest.raises(ValidationError):
        cs.cancel_challan(world["officer"], r["id"], "not allowed for officers")
    cs.cancel_challan(world["admin"], r["id"], "Issued in error")
    assert cs.get_challan_detail(r["id"], world["admin"])["status"] == config.ST_CANCELLED


# ---------------------------------------------------------------- payments
def test_partial_then_full_payment_and_balance(world):
    r = issue(world)
    p1 = ps.record_payment(world["cashier"], r["id"], 200, date.today(), "Cash")
    assert p1["status"] == config.ST_PARTIAL and p1["balance"] == 300
    p2 = ps.record_payment(world["cashier"], r["id"], 300, date.today(), "UPI", "UPI-TXN-1001")
    assert p2["status"] == config.ST_PAID and p2["balance"] == 0
    with pytest.raises(ValidationError):
        ps.record_payment(world["cashier"], r["id"], 10, date.today(), "Cash")  # fully paid already
    assert len(ps.list_payments()) == 2


def test_payment_validations_and_duplicates(world):
    r = issue(world)
    with pytest.raises(ValidationError):
        ps.record_payment(world["cashier"], r["id"], 600, date.today(), "Cash")      # exceeds balance
    with pytest.raises(ValidationError):
        ps.record_payment(world["cashier"], r["id"], 100, date.today(), "UPI", "")   # txn ref required
    with pytest.raises(ValidationError):
        ps.record_payment(world["cashier"], r["id"], 0, date.today(), "Cash")
    with pytest.raises(ValidationError):
        ps.record_payment(world["cashier"], r["id"], 100, date.today() + timedelta(days=1), "Cash")
    with pytest.raises(ValidationError):
        ps.record_payment(world["officer"], r["id"], 100, date.today(), "Cash")      # no permission
    ps.record_payment(world["cashier"], r["id"], 100, date.today(), "UPI", "TXN-ABC-1")
    with pytest.raises(ValidationError) as e:
        ps.record_payment(world["cashier"], r["id"], 50, date.today(), "UPI", "txn-abc-1")
    assert "Duplicate" in str(e.value)
    ps.record_payment(world["cashier"], r["id"], 50, date.today(), "Cash")
    with pytest.raises(ValidationError) as e:
        ps.record_payment(world["cashier"], r["id"], 50, date.today(), "Cash")      # identical, moments later
    assert "Duplicate" in str(e.value)


def test_reverse_payment_restores_balance(world):
    r = issue(world)
    ps.record_payment(world["cashier"], r["id"], 500, date.today(), "Cash")
    pid = int(ps.list_payments().iloc[0]["id"])
    with pytest.raises(ValidationError):
        ps.reverse_payment(world["cashier"], pid, "cashier may not reverse")
    ps.reverse_payment(world["admin"], pid, "Recorded by mistake")
    d = cs.get_challan_detail(r["id"], world["admin"])
    assert d["amount_paid"] == 0 and d["status"] == config.ST_PENDING


def test_receipt_data_and_access(world):
    r = issue(world)
    ps.record_payment(world["cashier"], r["id"], 150, date.today(), "Cash")
    pid = int(ps.list_payments().iloc[0]["id"])
    rec = ps.receipt_data(pid, world["owner"])
    assert rec["balance"] == 350 and rec["amount"] == 150
    assert pdf.receipt_pdf(rec).startswith(b"%PDF")


# ---------------------------------------------------------------- disputes
def test_dispute_accept_cancels_and_reject_restores(world):
    r = issue(world)
    with pytest.raises(ValidationError):
        ds.submit_dispute(world["owner"], r["id"], "too short")
    d = ds.submit_dispute(world["owner"], r["id"], "My vehicle was not at this location at that time at all.")
    assert cs.get_challan_detail(r["id"], world["admin"])["status"] == config.ST_DISPUTE
    with pytest.raises(ValidationError):
        ds.submit_dispute(world["owner"], r["id"], "Another valid long reason for the same challan here.")
    with pytest.raises(ValidationError):
        ps.record_payment(world["cashier"], r["id"], 100, date.today(), "Cash")   # payments blocked in dispute
    ds.start_review(world["admin"], d["id"])
    with pytest.raises(ValidationError):
        ds.decide(world["admin"], d["id"], False, "")                             # remarks required
    with pytest.raises(ValidationError):
        ds.decide(world["owner"], d["id"], True, "owners cannot decide")
    res = ds.decide(world["admin"], d["id"], False, "Evidence confirms the violation")
    assert res["status"] == config.DS_REJECTED and res["challan_status"] == config.ST_PENDING
    ds.resolve(world["admin"], d["id"])
    d2 = ds.submit_dispute(world["owner"], r["id"], "I have a valid parking permit that was displayed.")
    assert ds.decide(world["admin"], d2["id"], True, "Permit verified")["challan_status"] == config.ST_CANCELLED
    assert set(ds.list_disputes()["status"]) == {config.DS_RESOLVED, config.DS_ACCEPTED}


def test_owner_cannot_dispute_other_challan(world):
    r = issue(world)
    auth.create_user(world["admin"], "owner3", "owner3@example.com", "Owner Three", "Str0ng!Pass", config.ROLE_OWNER)
    o3 = auth.authenticate("owner3", "Str0ng!Pass")
    with pytest.raises(ValidationError):
        ds.submit_dispute(o3, r["id"], "This is not my vehicle but I want to dispute it anyway.")


def test_notifications_created(world):
    from sqlalchemy import select
    from db import Notification
    r = issue(world)
    ps.record_payment(world["cashier"], r["id"], 100, date.today(), "Cash")
    with session_scope() as s:
        titles = [t for (t,) in s.execute(select(Notification.title).where(Notification.user_id == world["owner"]["id"]))]
    assert "New challan issued" in titles and "Payment received" in titles


# ---------------------------------------------------------------- PDF / QR
def test_qr_contains_no_personal_data_and_roundtrips(world):
    r = issue(world)
    d = cs.get_challan_detail(r["id"], world["admin"])
    payload = build_qr_payload(d["challan_no"], d["token"])
    for secret in ("Owner One", "9876543210", "owner1@example.com", "MP04AB1234"):
        assert secret not in payload
    assert parse_qr_payload(payload) == (d["challan_no"], d["token"])
    url = f"https://x.streamlit.app/?verify={d['challan_no']}&t={d['token']}"
    assert parse_qr_payload(url) == (d["challan_no"], d["token"])
    assert pdf.qr_png(payload)[:8] == b"\x89PNG\r\n\x1a\n"


def test_verification_requires_valid_token_and_masks_plate(world):
    r = issue(world)
    d = cs.get_challan_detail(r["id"], world["admin"])
    assert cs.verify_challan(d["challan_no"], "wrong") is None
    assert cs.verify_challan(d["challan_no"], None) is None
    pub = cs.verify_challan(d["challan_no"], d["token"])
    assert pub["registration_no"] != "MP04AB1234" and "*" in pub["registration_no"]
    assert "owner_name" not in pub
    assert cs.verify_challan(d["challan_no"], staff=True)["registration_no"] == "MP04AB1234"


def test_challan_pdf_generation(world):
    r = issue(world)
    d = cs.get_challan_detail(r["id"], world["admin"])
    data = pdf.challan_pdf(d)
    assert data.startswith(b"%PDF") and len(data) > 3000
    from pypdf import PdfReader
    text = " ".join(pg.extract_text() for pg in PdfReader(BytesIO(data)).pages)
    for expected in (config.APP_TITLE, d["challan_no"], "MP04AB1234", "Rs. 500.00", "Main Gate", "No Parking"):
        assert expected in text.replace("\n", " ")


# ---------------------------------------------------------------- dashboard / reports / exports
def test_dashboard_stats_are_real_and_not_fabricated(world):
    empty = rs.dashboard_data()["stats"]
    assert empty["challans"] == 0 and empty["collected"] == 0 and empty["outstanding"] == 0
    assert empty["zones"] == 1 and empty["vehicles"] == 1
    r = issue(world)
    issue(world, violation_dt=datetime.now() - timedelta(days=2))
    ps.record_payment(world["cashier"], r["id"], 500, date.today(), "Cash")
    s = rs.dashboard_data()["stats"]
    assert s["violations"] == 2 and s["challans"] == 2 and s["paid"] == 1 and s["pending"] == 1
    assert s["total_fine"] == 1000 and s["collected"] == 500 and s["outstanding"] == 500
    assert rs.dashboard_data(owner_user_id=world["owner"]["id"])["stats"]["challans"] == 2


def test_reports_filters_and_exports(world):
    r = issue(world)
    ps.record_payment(world["cashier"], r["id"], 200, date.today(), "Cash")
    d = ds.submit_dispute(world["owner"], issue(world, violation_dt=datetime.now() - timedelta(days=2))["id"],
                          "The signage at this spot was missing and not visible.")
    today = date.today()
    for name, fn in rs.REPORT_FUNCS.items():
        df = fn(today, today)
        assert isinstance(df, pd.DataFrame), name
        assert len(df) >= 1, name
        csv = rs.export_csv(df)
        assert csv and b"\n" in csv
        xl = pd.read_excel(BytesIO(rs.export_excel(df, name)))
        assert list(xl.columns) == list(df.columns)
        assert rs.export_pdf(name, df, "(test)").startswith(b"%PDF")
    assert len(rs.challan_report(today + timedelta(days=5), today + timedelta(days=9))) == 0
    assert rs.export_pdf("Empty", pd.DataFrame()).startswith(b"%PDF")
    z = rs.zone_report().iloc[0]
    assert z["violations"] == 2 and z["collected"] == 200
