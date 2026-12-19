import pytest

import auth
import config
import db


@pytest.fixture()
def tmp_db(tmp_path):
    db.configure(tmp_path / "test.db")
    db.init_db()
    yield tmp_path / "test.db"


PW = "Str0ng!Pass"


@pytest.fixture()
def admin(tmp_db):
    auth.create_user(None, "root", "root@example.com", "Root User", PW, config.ROLE_SUPER_ADMIN, initial_setup=True)
    return auth.authenticate("root", PW)


def make_user(admin, username, role):
    auth.create_user(admin, username, f"{username}@example.com", username.title(), PW, role)
    return auth.authenticate(username, PW)


@pytest.fixture()
def world(admin):
    """Zone, vehicle, violation type and fine rule created through the real services."""
    from datetime import date, timedelta
    from services import master_service as ms

    officer = make_user(admin, "officer1", config.ROLE_OFFICER)
    cashier = make_user(admin, "cashier1", config.ROLE_CASHIER)
    owner = make_user(admin, "owner1", config.ROLE_OWNER)
    zid = ms.create_zone(admin, "Z1", "Main Gate", "Block A", 40, "Campus", "")
    vtid = ms.create_violation_type(admin, "NP", "No Parking", "Illegal Parking", "")
    ms.create_fine_rule(admin, zid, vtid, 500, date.today() - timedelta(days=30))
    vid = ms.register_vehicle(officer, "mp04 ab-1234", "Car", "Owner One", "9876543210", "owner1@example.com",
                              date.today() - timedelta(days=100))
    return dict(admin=admin, officer=officer, cashier=cashier, owner=owner, zid=zid, vtid=vtid, vid=vid)
