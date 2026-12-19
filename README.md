# Parking Fine Record Management System

**Smart Parking • Digital Challans • Fine Management**
Presented by **Piyush Kumar** — Technocrats Institute of Technology, Bhopal
*(name and institute are set in `config.py` → `PRESENTED_BY`, `INSTITUTE`; they appear in the app header.)*

A Python 3.11 + Streamlit + SQLite (SQLAlchemy) application for recording parking violations, issuing digital
challans with QR codes, taking manual payments, handling disputes and reporting. No external database or backend.

## Features
- First-time setup screen creates the Super Admin (no default credentials). bcrypt passwords, lockout after 5 failed
  logins, 60-minute session timeout, role-based access (Super Admin, Administrator, Parking Officer, Cashier, Vehicle Owner).
- Zones, vehicles/owners, violation types, **admin-configurable zone-wise fine rules** (fine calculated automatically
  from zone + violation + date; issued challans keep their fine as a snapshot).
- Challans with automatic numbers (`CH<YYYYMMDD>-NNNN`), duplicate prevention, optional evidence (PNG/JPG/PDF ≤ 5 MB),
  statuses Pending / Paid / Partially Paid / Overdue / Under Dispute / Cancelled.
- PDF challans and receipts; QR codes carry only the challan number and a random token (no personal data); public
  verification page (`/?verify=<no>&t=<token>`) shows a masked plate and no owner data; in-app **Verify** tab.
- Manual payments (partial payments, balances, duplicate prevention, receipts, admin reversal). No payment gateway.
- Disputes: Submitted → Under Review → Accepted/Rejected → Resolved, with remarks and notifications.
- Dashboard with live statistics and Plotly charts; reports with date filters and CSV / Excel / PDF export;
  audit log; database backup download.
- Database startup never deletes or resets data (`create_all` only adds missing tables).

Statistics definitions: *Total violations* = all violation records (each is one challan row, including cancelled);
*Total challans* excludes cancelled ones. Amounts are stored as floats rounded to 2 decimals.

## Project layout
See the repository tree: `app.py` (router/login/setup/public verify), `db.py`, `auth.py`, `config.py`, `utils.py`,
`pages/` (5 pages), `services/` (challan, payment, dispute, report, master data), `components/` (UI, sidebar, cards,
PDF), `tests/`. `pages_home.py` holds the Home page. `.streamlit/config.toml` sets the dark navy theme.

## Run locally
```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```
Open the app, create the Super Admin on the setup screen, then sign in. Suggested order: add zones → violation types →
fine rules → register vehicles → issue challans. Create staff/owner logins under **User Management**
(a Vehicle Owner login is linked to vehicles by matching email or by choosing the owner record).

## Deploy on Streamlit Community Cloud (only)
1. Create a GitHub repository and upload the whole project (keep `data/.gitkeep`; `.gitignore` excludes `*.db`).
2. Open https://share.streamlit.io and sign in with GitHub.
3. **Create app** → pick the repository and branch.
4. **Main file path:** `app.py`.
5. **Advanced settings → Python version: 3.11.** (Community Cloud takes the Python version from this setting;
   `runtime.txt` is included as requested but is not what Community Cloud reads.)
6. Optional secret for QR links: `APP_BASE_URL = "https://your-app.streamlit.app"` (Advanced settings → Secrets).
   Without it, QR codes hold a plain verification code that can be pasted into the **Verify** tab.
7. Deploy, open the app, create the Super Admin, and test login and each module.

### ⚠ SQLite persistence limitation
Streamlit Community Cloud **does not guarantee that local files persist** across restarts, sleeping/wake-ups,
reboots or redeployments. `data/parking_fines.db` may be reset, which would erase users, challans and payments.
Use **User Management → Backup** and the Reports exports regularly. Do not treat this deployment as permanent
storage. All database access goes through `db.py` (engine URL + session scope), so a persistent database could be
adopted later by changing that layer; no external database is configured or used now.

## Tests
```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```
Covers database initialisation/constraints, setup/login/lockout/permissions, zone & vehicle CRUD, fine calculation,
challans, duplicates, partial payments, disputes, PDF + QR, reports/exports, dashboard figures, and Streamlit
`AppTest` smoke tests of the app and every page. Mobile layout is CSS-based (responsive grid, stacked columns) and
should still be checked by eye on a phone after deploying.
