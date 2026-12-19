"""PDF generation (ReportLab) and QR code images (qrcode + Pillow)."""
from __future__ import annotations

from io import BytesIO

import pandas as pd
import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import config
from utils import build_qr_payload, fmt_date, fmt_dt, fmt_money_pdf

NAVY = colors.HexColor("#0b1f4a")
BLUE = colors.HexColor("#1d4ed8")
LIGHT = colors.HexColor("#e8eefc")
_styles = getSampleStyleSheet()
SMALL = ParagraphStyle("small", parent=_styles["BodyText"], fontSize=8, leading=10)
CELL = ParagraphStyle("cell", parent=_styles["BodyText"], fontSize=9, leading=11)
LABEL = ParagraphStyle("label", parent=CELL, textColor=colors.HexColor("#334155"), fontName="Helvetica-Bold")


def qr_png(text: str, box_size=6) -> bytes:
    qr = qrcode.QRCode(box_size=box_size, border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    buf = BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
    return buf.getvalue()


def _kv_table(rows, col_widths):
    data = [[Paragraph(k, LABEL), Paragraph(str(v), CELL)] for k, v in rows]
    t = Table(data, colWidths=col_widths)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, 0), (0, -1), LIGHT), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return t


def _banner(title, subtitle):
    t = Table([[Paragraph(f"<font color='white' size=13><b>{config.APP_TITLE}</b></font><br/>"
                          f"<font color='#bcd2ff' size=8>{config.APP_TAGLINE}</font>", CELL),
                Paragraph(f"<para align='right'><font color='white' size=14><b>{title}</b></font><br/>"
                          f"<font color='#bcd2ff' size=9>{subtitle}</font></para>", CELL)]],
              colWidths=[110 * mm, 70 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
    return t


def challan_pdf(d: dict) -> bytes:
    """Professional challan PDF. The QR holds only the challan number + random token."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=f"Challan {d['challan_no']}")
    story = [_banner("PARKING CHALLAN", f"No. {d['challan_no']}"), Spacer(1, 6 * mm)]
    qr = Image(BytesIO(qr_png(build_qr_payload(d["challan_no"], d["token"]))), 34 * mm, 34 * mm)
    status_color = {"Paid": "#15803d", "Cancelled": "#64748b", "Overdue": "#b91c1c"}.get(d["status"], "#b45309")
    head = Table([[Paragraph(f"<b>Payment status:</b> <font color='{status_color}'><b>{d['status']}</b></font><br/>"
                             f"<b>Issue date:</b> {fmt_date(d['issue_date'])}<br/>"
                             f"<b>Due date:</b> {fmt_date(d['due_date'])}<br/>"
                             f"<b>Fine amount:</b> {fmt_money_pdf(d['fine_amount'])}<br/>"
                             f"<b>Paid:</b> {fmt_money_pdf(d['amount_paid'])} &nbsp; "
                             f"<b>Balance:</b> {fmt_money_pdf(d['balance'])}", CELL), qr]],
                 colWidths=[140 * mm, 40 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [head, Spacer(1, 4 * mm)]
    w = [45 * mm, 135 * mm]
    story += [Paragraph("<b>Vehicle information</b>", _styles["Heading4"]),
              _kv_table([("Registration no.", d["registration_no"]), ("Vehicle type", d["vehicle_type"]),
                         ("Owner", d["owner_name"])], w), Spacer(1, 3 * mm),
              Paragraph("<b>Parking zone</b>", _styles["Heading4"]),
              _kv_table([("Zone", f"{d['zone_name']} ({d['zone_code']})"), ("Location", d["zone_location"])], w),
              Spacer(1, 3 * mm), Paragraph("<b>Violation details</b>", _styles["Heading4"]),
              _kv_table([("Violation", d["violation"]), ("Category", d["category"]),
                         ("Date & time", fmt_dt(d["violation_datetime"])), ("Reporting officer", d["officer"]),
                         ("Description", d["description"].replace("\n", "<br/>")),
                         ("Notes", (d["notes"] or "-").replace("\n", "<br/>"))], w),
              Spacer(1, 6 * mm),
              Paragraph("Scan the QR code or use the Verify tab in the application to confirm the "
                        "authenticity and current status of this challan. Fine amounts are configured by the "
                        "administrator of this system. Payments are recorded manually; no online payment "
                        "gateway is integrated.", SMALL)]
    doc.build(story)
    return buf.getvalue()


def receipt_pdf(r: dict) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=f"Receipt {r['payment_ref']}")
    w = [55 * mm, 125 * mm]
    rows = [("Receipt / payment ref.", r["payment_ref"]), ("Challan no.", r["challan_no"]),
            ("Vehicle", r["registration_no"]), ("Owner", r["owner_name"]), ("Zone", r["zone"]),
            ("Violation", r["violation"]), ("Amount received", fmt_money_pdf(r["amount"])),
            ("Payment date", fmt_date(r["payment_date"])), ("Method", r["method"]),
            ("Transaction ref.", r["transaction_ref"] or "-"), ("Payment status", r["status"]),
            ("Received by", r["received_by"]), ("Challan fine", fmt_money_pdf(r["fine_amount"])),
            ("Total paid to date", fmt_money_pdf(r["total_paid"])),
            ("Outstanding balance", fmt_money_pdf(r["balance"])), ("Challan status", r["challan_status"])]
    doc.build([_banner("PAYMENT RECEIPT", r["payment_ref"]), Spacer(1, 8 * mm), _kv_table(rows, w),
               Spacer(1, 8 * mm), Paragraph("This is a system-generated receipt for a manually recorded "
                                            "payment.", SMALL)])
    return buf.getvalue()


def table_pdf(title: str, df: pd.DataFrame, subtitle: str = "") -> bytes:
    """Landscape table export used by the Reports page."""
    buf = BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=10 * mm, bottomMargin=10 * mm, title=title)
    tiny = ParagraphStyle("tiny", parent=SMALL, fontSize=6.5, leading=8)
    head = ParagraphStyle("head", parent=tiny, textColor=colors.white, fontName="Helvetica-Bold")
    story = [Paragraph(f"<b>{config.APP_TITLE}</b>", _styles["Heading3"]),
             Paragraph(f"<b>{title}</b> {subtitle}", _styles["BodyText"]), Spacer(1, 3 * mm)]
    if df.empty:
        story.append(Paragraph("No records for the selected filters.", _styles["BodyText"]))
    else:
        cols = list(df.columns)
        data = [[Paragraph(str(c).replace("_", " ").title(), head) for c in cols]]
        for row in df.itertuples(index=False):
            data.append([Paragraph(_cell(v)[:160], tiny) for v in row])
        width = (page[0] - 20 * mm) / len(cols)
        t = Table(data, colWidths=[width] * len(cols), repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(t)
    doc.build(story)
    return buf.getvalue()


def _cell(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "-"
    if isinstance(v, (pd.Timestamp,)):
        return v.strftime("%d %b %Y %H:%M") if (v.hour or v.minute) else v.strftime("%d %b %Y")
    if isinstance(v, float):
        return f"{v:,.2f}"
    text = str(v)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
