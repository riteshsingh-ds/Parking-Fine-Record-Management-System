"""Reports, exports (CSV / Excel / PDF) and dashboard analytics - all from live database rows."""
from __future__ import annotations

from io import BytesIO

import pandas as pd
from sqlalchemy import func, select

import config
from components.pdf_generator import table_pdf
from db import (Challan, Dispute, ParkingZone, Payment, Vehicle, VehicleOwner, session_scope)
from services import challan_service, dispute_service, master_service, payment_service

REPORT_ROLES = {
    "Challan Report": config.STAFF_ROLES,
    "Vehicle Report": config.STAFF_ROLES,
    "Payment Report": (*config.ADMIN_ROLES, config.ROLE_CASHIER),
    "Violation Report": (*config.ADMIN_ROLES, config.ROLE_OFFICER),
    "Zone Report": config.ADMIN_ROLES,
    "Dispute Report": config.ADMIN_ROLES,
}


def challan_report(date_from=None, date_to=None, status=None) -> pd.DataFrame:
    df = challan_service.list_challans(statuses=status, date_from=date_from, date_to=date_to)
    return df.drop(columns=["id", "zone_name"], errors="ignore")


def vehicle_report(date_from=None, date_to=None) -> pd.DataFrame:
    veh = master_service.list_vehicles().drop(columns=["email"], errors="ignore")
    ch = challan_service.list_challans(date_from=date_from, date_to=date_to)
    ch = ch[ch["status"] != config.ST_CANCELLED]
    agg = ch.groupby("registration_no").agg(challans=("id", "count"), total_fine=("fine_amount", "sum"),
                                            total_paid=("amount_paid", "sum")).reset_index()
    out = veh.merge(agg, on="registration_no", how="left").fillna({"challans": 0, "total_fine": 0.0, "total_paid": 0.0})
    out["challans"] = out["challans"].astype(int)
    out["outstanding"] = (out["total_fine"] - out["total_paid"]).round(2)
    return out.drop(columns=["id"])


def payment_report(date_from=None, date_to=None, method=None) -> pd.DataFrame:
    return payment_service.list_payments(date_from=date_from, date_to=date_to, method=method).drop(columns=["id"])


def violation_report(date_from=None, date_to=None) -> pd.DataFrame:
    ch = challan_service.list_challans(date_from=date_from, date_to=date_to)
    cols = ["category", "violation", "violations", "total_fine", "collected", "outstanding"]
    if ch.empty:
        return pd.DataFrame(columns=cols)
    ch = ch[ch["status"] != config.ST_CANCELLED]
    g = ch.groupby(["category", "violation"]).agg(violations=("id", "count"), total_fine=("fine_amount", "sum"),
                                                  collected=("amount_paid", "sum")).reset_index()
    g["outstanding"] = (g["total_fine"] - g["collected"]).round(2)
    return g.sort_values("violations", ascending=False)[cols]


def zone_report(date_from=None, date_to=None) -> pd.DataFrame:
    zones = master_service.list_zones()[["code", "name", "parking_type", "capacity", "is_active"]]
    ch = challan_service.list_challans(date_from=date_from, date_to=date_to)
    ch = ch[ch["status"] != config.ST_CANCELLED]
    agg = ch.groupby("zone_code").agg(violations=("id", "count"), total_fine=("fine_amount", "sum"),
                                      collected=("amount_paid", "sum")).reset_index().rename(columns={"zone_code": "code"})
    out = zones.merge(agg, on="code", how="left").fillna({"violations": 0, "total_fine": 0.0, "collected": 0.0})
    out["violations"] = out["violations"].astype(int)
    out["outstanding"] = (out["total_fine"] - out["collected"]).round(2)
    return out


def dispute_report(date_from=None, date_to=None, statuses=None) -> pd.DataFrame:
    return dispute_service.list_disputes(statuses=statuses, date_from=date_from, date_to=date_to).drop(columns=["id"])


REPORT_FUNCS = {"Challan Report": challan_report, "Vehicle Report": vehicle_report,
                "Payment Report": payment_report, "Violation Report": violation_report,
                "Zone Report": zone_report, "Dispute Report": dispute_report}


# --------------------------------------------------------------------------- exports
def export_csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8-sig")


def export_excel(df: pd.DataFrame, sheet="Report") -> bytes:
    buf = BytesIO()
    out = df.copy()
    for col in out.columns:  # Excel cannot store timezone-aware or object-mixed values safely
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].dt.tz_localize(None) if getattr(out[col].dt, "tz", None) else out[col]
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        out.to_excel(xw, index=False, sheet_name=sheet[:31])
        ws = xw.sheets[sheet[:31]]
        for i, col in enumerate(out.columns, start=1):
            width = max([len(str(col))] + [len(str(v)) for v in out[col].head(200)]) + 2
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(width, 45)
    return buf.getvalue()


def export_pdf(title: str, df: pd.DataFrame, subtitle="") -> bytes:
    return table_pdf(title, df, subtitle)


# --------------------------------------------------------------------------- dashboard
def dashboard_data(owner_user_id=None) -> dict:
    """Real statistics. owner_user_id scopes everything to one vehicle owner's records."""
    ch = challan_service.list_challans(owner_user_id=owner_user_id)
    live = ch[ch["status"] != config.ST_CANCELLED]
    pay = payment_service.list_payments(owner_user_id=owner_user_id)
    pay = pay[pay["status"] == "Completed"]
    with session_scope() as s:
        if owner_user_id is None:
            zones = s.scalar(select(func.count(ParkingZone.id))) or 0
            vehicles = s.scalar(select(func.count(Vehicle.id))) or 0
            open_disputes = s.scalar(select(func.count(Dispute.id)).where(
                Dispute.status.in_(config.OPEN_DISPUTE_STATUSES))) or 0
        else:
            zones = None
            vehicles = s.scalar(select(func.count(Vehicle.id)).join(VehicleOwner, Vehicle.owner_id == VehicleOwner.id)
                                .where(VehicleOwner.user_id == owner_user_id)) or 0
            open_disputes = s.scalar(select(func.count(Dispute.id)).join(Challan, Dispute.challan_id == Challan.id)
                                     .join(Vehicle, Challan.vehicle_id == Vehicle.id)
                                     .join(VehicleOwner, Vehicle.owner_id == VehicleOwner.id)
                                     .where(VehicleOwner.user_id == owner_user_id,
                                            Dispute.status.in_(config.OPEN_DISPUTE_STATUSES))) or 0
    stats = {
        "zones": zones, "vehicles": vehicles, "violations": int(len(ch)), "challans": int(len(live)),
        "pending": int((ch["status"] == config.ST_PENDING).sum()),
        "paid": int((ch["status"] == config.ST_PAID).sum()),
        "overdue": int((ch["status"] == config.ST_OVERDUE).sum()),
        "total_fine": float(live["fine_amount"].sum()), "collected": float(pay["amount"].sum()),
        "outstanding": float(live["balance"].sum()), "open_disputes": int(open_disputes),
    }
    return {"stats": stats, "challans": ch, "payments": pay}
