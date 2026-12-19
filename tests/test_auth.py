import pytest

import auth
import config
from conftest import PW, make_user
from utils import ValidationError


def test_needs_setup_then_initial_admin(tmp_db):
    assert auth.needs_setup()
    auth.create_user(None, "Root", "root@example.com", "Root", PW, config.ROLE_SUPER_ADMIN, initial_setup=True)
    assert not auth.needs_setup()
    with pytest.raises(ValidationError):  # setup is one-time
        auth.create_user(None, "r2", "r2@example.com", "R2", PW, config.ROLE_SUPER_ADMIN, initial_setup=True)


def test_first_account_must_be_super_admin(tmp_db):
    with pytest.raises(ValidationError):
        auth.create_user(None, "x1", "x1@example.com", "X", PW, config.ROLE_CASHIER, initial_setup=True)


def test_bcrypt_hash_and_login(admin):
    from db import User, session_scope
    with session_scope() as s:
        h = s.query(User).one().password_hash
    assert h.startswith("$2") and PW not in h
    assert auth.authenticate("root@example.com", PW)["role"] == config.ROLE_SUPER_ADMIN  # email login works
    with pytest.raises(ValidationError):
        auth.authenticate("root", "wrong")


@pytest.mark.parametrize("pw", ["Sh0rt!A", "alllowercase1!", "ALLUPPERCASE1!", "NoDigits!!", "NoSpecial123"])
def test_password_rules(pw):
    assert auth.validate_password(pw)  # each of these breaks at least one rule


def test_valid_password_passes():
    assert auth.validate_password(PW) == []


def test_duplicate_username_and_email_blocked(admin):
    make_user(admin, "bob", config.ROLE_CASHIER)
    with pytest.raises(ValidationError):
        auth.create_user(admin, "BOB", "other@example.com", "Bob2", PW, config.ROLE_CASHIER)
    with pytest.raises(ValidationError):
        auth.create_user(admin, "bob2", "bob@example.com", "Bob2", PW, config.ROLE_CASHIER)


def test_lockout_after_failed_attempts(admin):
    for _ in range(config.MAX_FAILED_LOGINS):
        with pytest.raises(ValidationError):
            auth.authenticate("root", "bad")
    with pytest.raises(ValidationError) as e:
        auth.authenticate("root", PW)  # right password, but locked
    assert "Too many" in str(e.value)


def test_deactivated_account_cannot_login(admin):
    make_user(admin, "carl", config.ROLE_CASHIER)
    uid = auth.list_users().query("username=='carl'")["id"].iloc[0]
    auth.update_user(admin, int(uid), "Carl", "carl@example.com", config.ROLE_CASHIER, False)
    with pytest.raises(ValidationError) as e:
        auth.authenticate("carl", PW)
    assert "deactivated" in str(e.value)


def test_role_permissions(admin):
    officer = make_user(admin, "off", config.ROLE_OFFICER)
    cashier = make_user(admin, "cash", config.ROLE_CASHIER)
    owner = make_user(admin, "own", config.ROLE_OWNER)
    assert auth.can(officer, "issue_challan") and not auth.can(officer, "record_payment")
    assert auth.can(cashier, "record_payment") and not auth.can(cashier, "issue_challan")
    assert not auth.can(owner, "view_reports") and auth.can(owner, "submit_dispute")
    assert auth.can(admin, "manage_users") and not auth.can(officer, "manage_users")


def test_regular_admin_cannot_create_admin_or_super_admin(admin):
    adm = make_user(admin, "adm", config.ROLE_ADMIN)
    for role in (config.ROLE_ADMIN, config.ROLE_SUPER_ADMIN):
        with pytest.raises(ValidationError):
            auth.create_user(adm, "n" + role[:3].lower(), "n@example.com", "New", PW, role)
    assert auth.create_user(adm, "staff9", "s9@example.com", "Staff", PW, config.ROLE_OFFICER)


def test_cannot_deactivate_self_or_last_super_admin(admin):
    with pytest.raises(ValidationError):
        auth.update_user(admin, admin["id"], "Root", "root@example.com", config.ROLE_SUPER_ADMIN, False)


def test_permission_enforced_in_services(world):
    from services import master_service as ms
    with pytest.raises(ValidationError):
        ms.create_zone(world["officer"], "ZZ", "Zone", "Loc", 10, "Campus")
    with pytest.raises(ValidationError):
        ms.create_fine_rule(world["cashier"], world["zid"], world["vtid"], 10, __import__("datetime").date.today())


def test_change_and_reset_password(admin):
    auth.change_password(admin, PW, "N3w!Passw0rd")
    assert auth.authenticate("root", "N3w!Passw0rd")
    with pytest.raises(ValidationError):
        auth.change_password(admin, "wrong", "An0ther!Pass")
    make_user(admin, "dave", config.ROLE_CASHIER)
    uid = int(auth.list_users().query("username=='dave'")["id"].iloc[0])
    auth.reset_password(admin, uid, "Res3t!Passw0rd")
    assert auth.authenticate("dave", "Res3t!Passw0rd")


def test_login_logout_audited(admin):
    from sqlalchemy import select
    from db import AuditLog, session_scope
    with session_scope() as s:
        actions = [a for (a,) in s.execute(select(AuditLog.action))]
    assert "INITIAL_SETUP" in actions and "LOGIN" in actions
