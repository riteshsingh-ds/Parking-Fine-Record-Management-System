"""Pure helper functions (no Streamlit dependency): validation and formatting."""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import parse_qs, urlparse

import config


class ValidationError(Exception):
    """Raised for user-correctable input problems. Holds a list of messages."""

    def __init__(self, errors):
        if isinstance(errors, str):
            errors = [errors]
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")
REG_RE = re.compile(r"^[A-Z0-9]{4,14}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,30}$")
CODE_RE = re.compile(r"^[A-Z0-9_\-]{2,20}$")


def clean(value) -> str:
    """Trim and collapse whitespace for single-line fields."""
    return " ".join(str(value or "").split())


def clean_text(value) -> str:
    """Trim a multi-line text field."""
    return str(value or "").strip()


def normalize_reg(value) -> str:
    return re.sub(r"[\s\-]", "", str(value or "")).upper()


def normalize_phone(value) -> str:
    return re.sub(r"[\s\-()]", "", str(value or ""))


def money(value) -> float:
    return round(float(value or 0), 2)


def fmt_money(value) -> str:
    return f"₹{float(value or 0):,.2f}"


def fmt_money_pdf(value) -> str:
    return f"Rs. {float(value or 0):,.2f}"


def fmt_date(value) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, (datetime, date)):
        return value.strftime("%d %b %Y")
    return str(value)


def fmt_dt(value) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%d %b %Y, %H:%M")
    return str(value)


def build_qr_payload(challan_no: str, token: str) -> str:
    """QR payload: only the public challan number and a random token. No personal data."""
    base = config.get_base_url()
    if base:
        return f"{base}/?verify={challan_no}&t={token}"
    return f"PFRMS-VERIFY|{challan_no}|{token}"


def parse_qr_payload(text: str):
    """Return (challan_no, token) from a scanned URL / code / plain challan number."""
    text = (text or "").strip()
    if not text:
        return "", ""
    if text.startswith("PFRMS-VERIFY|"):
        parts = text.split("|")
        return (parts[1] if len(parts) > 1 else ""), (parts[2] if len(parts) > 2 else "")
    if text.lower().startswith(("http://", "https://")):
        qs = parse_qs(urlparse(text).query)
        return (qs.get("verify", [""])[0]), (qs.get("t", [""])[0])
    return text, ""


def mask_reg(reg: str) -> str:
    reg = reg or ""
    if len(reg) <= 4:
        return "*" * len(reg)
    return reg[:2] + "*" * (len(reg) - 4) + reg[-2:]
