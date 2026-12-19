"""Streamlit AppTest smoke tests: the real app.py/pages run against a temporary database."""
import pytest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import auth
import config
from conftest import PW

ROOT = Path(__file__).resolve().parent.parent


def script(name):
    return str(ROOT / name)


def run_app():
    at = AppTest.from_file(script("app.py"), default_timeout=60)
    return at.run()


def header_text(at):
    return " ".join(m.value for m in at.markdown)


def test_startup_shows_setup_screen_with_header(tmp_db):
    at = run_app()
    assert not at.exception
    h = header_text(at)
    assert config.APP_TITLE in h and config.APP_TAGLINE in h
    assert "Piyush Kumar" in h and "Technocrats Institute of Technology, Bhopal" in h
    assert any("First-time setup" in s.value for s in at.subheader)


def test_setup_then_login_flow(tmp_db):
    at = run_app()
    at.text_input[0].set_value("Admin User")
    at.text_input[1].set_value("admin")
    at.text_input[2].set_value("admin@example.com")
    at.text_input[3].set_value(PW)
    at.text_input[4].set_value(PW)
    at.button[0].click()
    at.run()
    assert not at.exception and not auth.needs_setup()
    assert any("Sign in" in s.value for s in at.subheader)
    at.text_input[0].set_value("admin")
    at.text_input[1].set_value("wrong")
    at.button[0].click()
    at.run()
    assert any("Invalid" in e.value for e in at.error)
    at.text_input[1].set_value(PW)
    at.button[0].click()
    at.run()
    assert not at.exception
    assert at.session_state["auth_user"]["role"] == config.ROLE_SUPER_ADMIN
    assert "Piyush Kumar" in header_text(at)


@pytest.mark.parametrize("page", ["pages/1_Dashboard.py", "pages/2_Parking_Management.py",
                                  "pages/3_Challan_Management.py", "pages/4_Reports.py",
                                  "pages/5_User_Management.py"])
def test_pages_render_for_admin(world, page):
    at = AppTest.from_file(script(page), default_timeout=60)
    at.session_state["auth_user"] = world["admin"]
    at.session_state["last_active"] = __import__("time").time()
    at.run()
    assert not at.exception, [e.value for e in at.exception]


def test_pages_blocked_without_login_and_by_role(world):
    at = AppTest.from_file(script("pages/5_User_Management.py"), default_timeout=60).run()
    assert any("sign in" in w.value.lower() for w in at.warning)
    at = AppTest.from_file(script("pages/5_User_Management.py"), default_timeout=60)
    at.session_state["auth_user"] = world["cashier"]
    at.session_state["last_active"] = __import__("time").time()
    at.run()
    assert any("Access denied" in e.value for e in at.error)


def test_owner_pages_render(world):
    for page in ("pages/1_Dashboard.py", "pages/2_Parking_Management.py", "pages/3_Challan_Management.py"):
        at = AppTest.from_file(script(page), default_timeout=60)
        at.session_state["auth_user"] = world["owner"]
        at.session_state["last_active"] = __import__("time").time()
        at.run()
        assert not at.exception, (page, [e.value for e in at.exception])
