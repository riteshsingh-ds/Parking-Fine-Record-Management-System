"""Central configuration for the Parking Fine Record Management System."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("PARKING_DB_PATH", str(DATA_DIR / "parking_fines.db")))
TIMEZONE = os.environ.get("APP_TIMEZONE", "Asia/Kolkata")

APP_TITLE = "PARKING FINE RECORD MANAGEMENT SYSTEM"
APP_TAGLINE = "Smart Parking • Digital Challans • Fine Management"
PRESENTED_BY = "Piyush Kumar"
INSTITUTE = "Technocrats Institute of Technology, Bhopal"

# Roles
ROLE_SUPER_ADMIN = "Super Admin"
ROLE_ADMIN = "Administrator"
ROLE_OFFICER = "Parking Officer"
ROLE_CASHIER = "Cashier"
ROLE_OWNER = "Vehicle Owner"
ALL_ROLES = [ROLE_SUPER_ADMIN, ROLE_ADMIN, ROLE_OFFICER, ROLE_CASHIER, ROLE_OWNER]
ROLE_DESCRIPTIONS = {
    ROLE_SUPER_ADMIN: "Full control, including managing administrators",
    ROLE_ADMIN: "Manages zones, rules, challans, payments, disputes and staff users",
    ROLE_OFFICER: "Registers vehicles and issues challans",
    ROLE_CASHIER: "Records payments and issues receipts",
    ROLE_OWNER: "Views own challans, pays records and submits disputes",
}
ADMIN_ROLES = (ROLE_SUPER_ADMIN, ROLE_ADMIN)
STAFF_ROLES = (ROLE_SUPER_ADMIN, ROLE_ADMIN, ROLE_OFFICER, ROLE_CASHIER)

# Option lists (configuration choices, not data)
VEHICLE_TYPES = ["Two Wheeler", "Car", "SUV", "Van", "Bus", "Truck", "Auto Rickshaw", "Other"]
PARKING_TYPES = ["Campus", "Street", "Commercial", "Residential", "Event", "Reserved", "Other"]
VIOLATION_CATEGORIES = ["Illegal Parking", "Overstay", "Blocking Access", "Reserved Slot Misuse",
                        "No Permit", "Safety", "Other"]
PAYMENT_METHODS = ["Cash", "UPI", "Card", "Bank Transfer", "Cheque", "Other"]
NON_CASH_METHODS = [m for m in PAYMENT_METHODS if m != "Cash"]

# Challan statuses
ST_PENDING = "Pending"
ST_PAID = "Paid"
ST_PARTIAL = "Partially Paid"
ST_OVERDUE = "Overdue"
ST_DISPUTE = "Under Dispute"
ST_CANCELLED = "Cancelled"
CHALLAN_STATUSES = [ST_PENDING, ST_PAID, ST_PARTIAL, ST_OVERDUE, ST_DISPUTE, ST_CANCELLED]
PAYABLE_STATUSES = (ST_PENDING, ST_PARTIAL, ST_OVERDUE)
VIOLATION_STATUSES = ["Recorded", "Verified", "Closed"]

# Dispute statuses
DS_SUBMITTED = "Submitted"
DS_REVIEW = "Under Review"
DS_ACCEPTED = "Accepted"
DS_REJECTED = "Rejected"
DS_RESOLVED = "Resolved"
DISPUTE_STATUSES = [DS_SUBMITTED, DS_REVIEW, DS_ACCEPTED, DS_REJECTED, DS_RESOLVED]
OPEN_DISPUTE_STATUSES = (DS_SUBMITTED, DS_REVIEW)

DEFAULT_DUE_DAYS = 15
MAX_EVIDENCE_MB = 5
MAX_EVIDENCE_FILES = 5
EVIDENCE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "pdf": "application/pdf"}

SESSION_TIMEOUT_MIN = 60
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 10


def get_base_url() -> str:
    """Public URL of the deployed app (optional). Used to build QR verification links.

    Set APP_BASE_URL as an environment variable or in Streamlit secrets
    (e.g. https://your-app.streamlit.app). If unset, QR codes carry a plain
    verification code that can be pasted into the in-app Verify tab.
    """
    val = os.environ.get("APP_BASE_URL", "")
    if not val:
        try:
            import streamlit as st

            val = str(st.secrets.get("APP_BASE_URL", ""))
        except Exception:
            val = ""
    return val.strip().rstrip("/")
