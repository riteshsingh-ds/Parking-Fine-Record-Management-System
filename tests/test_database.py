import sqlite3
from datetime import date

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

import config
import db
from db import ParkingZone, session_scope

EXPECTED = {"users", "roles", "parking_zones", "vehicles", "vehicle_owners", "violation_types", "fine_rules",
            "challans", "challan_evidence", "payments", "disputes", "notifications", "audit_logs"}


def test_all_13_tables_created(tmp_db):
    assert EXPECTED <= set(inspect(db.get_engine()).get_table_names())


def test_roles_seeded_once(tmp_db):
    db.init_db()
    db.init_db()
    with session_scope() as s:
        names = [r.name for r in s.query(db.Role).all()]
    assert sorted(names) == sorted(config.ALL_ROLES)


def test_init_never_deletes_existing_data(tmp_db):
    with session_scope() as s:
        s.add(ParkingZone(code="KEEP", name="Keep", location="x", capacity=5, parking_type="Campus"))
    db.init_db()
    db.configure(tmp_db)  # simulate app restart
    db.init_db()
    with session_scope() as s:
        assert s.query(ParkingZone).filter_by(code="KEEP").count() == 1


def test_unique_and_check_constraints(tmp_db):
    with session_scope() as s:
        s.add(ParkingZone(code="A", name="A", location="x", capacity=5, parking_type="Campus"))
    with pytest.raises(IntegrityError):
        with session_scope() as s:
            s.add(ParkingZone(code="A", name="B", location="x", capacity=5, parking_type="Campus"))
    with pytest.raises(IntegrityError):
        with session_scope() as s:
            s.add(ParkingZone(code="B", name="B", location="x", capacity=0, parking_type="Campus"))


def test_foreign_keys_enforced_and_rollback(tmp_db):
    with pytest.raises(IntegrityError):
        with session_scope() as s:
            s.add(db.Vehicle(registration_no="X1234", vehicle_type="Car", owner_id=999, registration_date=date.today()))
    with session_scope() as s:
        assert s.query(db.Vehicle).count() == 0


def test_backup_is_valid_sqlite(tmp_db, tmp_path):
    p = tmp_path / "b.db"
    p.write_bytes(db.backup_bytes())
    con = sqlite3.connect(p)
    assert con.execute("select count(*) from roles").fetchone()[0] == 5
    con.close()


def test_timestamps_set(tmp_db):
    with session_scope() as s:
        z = ParkingZone(code="T", name="T", location="x", capacity=1, parking_type="Campus")
        s.add(z)
        s.flush()
        assert z.created_at and z.updated_at
