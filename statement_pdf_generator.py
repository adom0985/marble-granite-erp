# -*- coding: utf-8 -*-
import html
import os
import sqlite3
from datetime import datetime
import pymupdf

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "marble_erp.db")


import re as _re

def _esc(val) -> str:
    if val is None:
        return ""
    s = html.escape(str(val))
    # Keep numeric fractions/dates like "23 / 9" or "2026/12/15" LTR inside RTL sentences
    s = _re.sub(r"(\d+\s*/\s*\d+(?:\s*/\s*\d+)?)", "\u200e\\1\u200e", s)
    # Anchor closing parentheses to RTL so PyMuPDF never detaches or mirrors them
    s = s.replace("(", "\u200f(").replace(")", ")\u200f")
    return s


def _fmt_date(val) -> str:
    return str(val or "-").strip().replace("-", "/")


def generate_client_statement_pdf(client_name: str, output_path: str = None, conn=None) -> bytes:
    """
    Generates an executive 1-page A4 Landscape PDF statement for Al-Qersh Marble & Granite
    (القرش للرخام والجرانيت) with true Right-to-Left visual column order in PyMuPDF.
    """
    close_conn = False
    if conn is None:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        close_conn = True

    c = conn.cursor()

    cl = c.execute("SELECT * FROM clients WHERE name = ?", (client_name,)).fetchone()
    raw_phone = str(cl["phone"]).strip() if cl and "phone" in cl.keys() and cl["phone"] else ""
    client_phone = "" if raw_phone in ("", "-", "01000000001", "01000000000") else raw_phone

    inv_rows = c.execute("""
        SELECT id, invoice_no, invoice_date, total_pieces, total_area, net_amount, notes, status
        FROM invoices
        WHERE client_name = ? AND (status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))
        ORDER BY invoice_date ASC, id ASC
    """, (client_name,)).fetchall()

    outside_rows = c.execute("""
        SELECT invoice_no, invoice_date, total_pieces, total_area, net_amount
        FROM invoices
        WHERE client_name = ? AND status = 'خارج الحساب'
        ORDER BY invoice_date ASC, id ASC
    """, (client_name,)).fetchall()

    pay_rows = c.execute("""
        SELECT id, payment_date, amount_egp, payment_method, notes
        FROM client_payments
        WHERE client_name = ? AND COALESCE(is_outside, 0) = 0
        ORDER BY payment_date ASC, id ASC
    """, (client_name,)).fetchall()

    outside_pay_rows = c.execute("""
        SELECT id, payment_date, amount_egp, payment_method, notes
        FROM client_payments
        WHERE client_name = ? AND COALESCE(is_outside, 0) = 1
        ORDER BY payment_date ASC, id ASC
    """, (client_name,)).fetchall()

    if close_conn:
        conn.close()

    total_invoices_amt = round(sum(float(r["net_amount"] or 0) for r in inv_rows), 2)
    total_area = sum(float(r["total_area"] or 0) for r in inv_rows)
    total_pcs = sum(float(r["total_pieces"] or 0) for r in inv_rows)
    total_paid_amt = round(sum(float(r["amount_egp"] or 0) for r in pay_rows), 2)
    net_remaining = round(total_invoices_amt - total_paid_amt, 2)

    today_str = datetime.now().strftime("%Y/%m/%d")
    acct_type = (cl["account_type"] if cl and "account_type" in cl.keys() and cl["account_type"] else "").strip().lower()
    is_supplier = (acct_type == "supplier") or (not acct_type and client_name.strip() == "عيسى")
    header_role = "كشف حساب المورد" if is_supplier else "كشف حساب العميل"
    debit_label = "إجمالي التوريدات المستحقة" if is_supplier else "إجمالي الفواتير المعتمدة"
    rem_label = f"صافي المبلغ المتبقي لـ {client_name}" if is_supplier else "صافي الرصيد المتبقي المستحق"

    inv_count = len(inv_rows)
    if inv_count > 18:
        inv_pad = "1.8px 4px"
        inv_font = "8.2px"
    elif inv_count > 12:
        inv_pad = "2.2px 4px"
        inv_font = "8.8px"
    else:
        inv_pad = "3.2px 5px"
        inv_font = "9.5px"

    # Visual L -> R columns so Arabic reader reads R -> L:
    # م (R) -> التاريخ -> رقم وبيان الفاتورة -> القطع -> المسطح -> المبلغ المستحق -> ملاحظات وبيان الصنف (L)
    inv_tr_list = []
    for idx, inv in enumerate(inv_rows, 1):
        inv_no = inv["invoice_no"] or "-"
        inv_dt = _fmt_date(inv["invoice_date"] or "-")
        ar = float(inv["total_area"] or 0)
        pcs = float(inv["total_pieces"] or 0)
        amt = float(inv["net_amount"] or 0)
        note = inv["notes"] or "-"
        if note == "حساب الحاج صلاح جديد":
            note = "فاتورة معتمدة"
        bg = "#ffffff" if idx % 2 == 1 else "#f8fafc"
        pcs_str = f"{pcs:,.0f}" if pcs.is_integer() else f"{pcs:,.1f}"

        inv_tr_list.append(f"""
        <tr style="background-color:{bg};">
            <td style="width:33%; text-align:left; direction:rtl; padding-right:8px; color:#475569; font-size:8.6px;">{_esc(note)}</td>
            <td style="width:15%; font-weight:900; color:#0f2942;">{amt:,.2f}</td>
            <td style="width:11%; font-weight:800; color:#1e3a5f;">{ar:,.3f}</td>
            <td style="width:8%; color:#334155; font-weight:700;">{pcs_str}</td>
            <td style="width:18%; font-weight:900; color:#0f2942; direction:rtl;">{_esc(inv_no)}</td>
            <td style="width:11%; color:#334155; font-weight:700; direction:ltr;">{_esc(inv_dt)}</td>
            <td style="width:4%; color:#64748b; font-weight:700;">{idx}</td>
        </tr>
        """)

    if not inv_tr_list:
        inv_tr_list.append('<tr><td colspan="7" style="padding:10px; color:#64748b; direction:rtl;">لا توجد فواتير معتمدة مسجلة</td></tr>')
    inv_rows_html = "".join(inv_tr_list)

    # Visual L -> R columns so Arabic reader reads R -> L:
    # م (R) -> التاريخ -> المبلغ -> طريقة السداد -> ملاحظات الدفعة (L)
    pay_tr_list = []
    for idx, pay in enumerate(pay_rows, 1):
        p_dt = _fmt_date(pay["payment_date"] or "-")
        p_amt = float(pay["amount_egp"] or 0)
        p_meth = pay["payment_method"] or "نقداً"
        p_note = pay["notes"] or "واصل (دفعة مسددة)"
        bg = "#ffffff" if idx % 2 == 1 else "#f2fcf6"

        pay_tr_list.append(f"""
        <tr style="background-color:{bg};">
            <td style="width:36%; text-align:left; direction:rtl; padding-right:7px; font-weight:700; color:#065f46; font-size:8.8px;">{_esc(p_note)}</td>
            <td style="width:16%; font-weight:700; color:#334155; direction:rtl;">{_esc(p_meth)}</td>
            <td style="width:24%; font-weight:900; color:#047857; direction:rtl;">‎{p_amt:,.2f}‎ ج</td>
            <td style="width:18%; font-weight:700; color:#334155; direction:ltr;">{_esc(p_dt)}</td>
            <td style="width:6%; color:#64748b; font-weight:700;">{idx}</td>
        </tr>
        """)

    if not pay_tr_list:
        pay_tr_list.append('<tr><td colspan="5" style="padding:8px; color:#64748b; direction:rtl;">لا توجد دفعات مسجلة حتى الآن</td></tr>')
    pay_rows_html = "".join(pay_tr_list)

    outside_note_html = ""
    if outside_rows:
        out_names = "، ".join(str(r["invoice_no"]) for r in outside_rows)
        outside_tot_inv = round(sum(float(r["net_amount"] or 0) for r in outside_rows), 2)
        outside_tot_paid = round(sum(float(r["amount_egp"] or 0) for r in outside_pay_rows), 2)
        outside_rem = round(outside_tot_inv - outside_tot_paid, 2)
        if outside_tot_paid > 0:
            extra_out = f" — إجمالي: {outside_tot_inv:,.2f} ج | واصل: {outside_tot_paid:,.2f} ج | متبقي: {outside_rem:,.2f} ج (حساب مستقل عن هذا الرصيد)."
        else:
            extra_out = " مسجلة بشكل مستقل وغير مضافة على هذا الرصيد."
        outside_note_html = f"""
        <div class="outside-footnote">
            ملاحظة للتوضيح: توجد ({len(outside_rows)}) فاتورة منفصلة خارج الحساب ({_esc(out_names)}){extra_out}
        </div>
        """

    phone_part = f" &nbsp;|&nbsp; هاتف: {_esc(client_phone)}" if client_phone else ""

    html_content = f"""
    <!DOCTYPE html>
    <html lang="ar">
    <head>
    <meta charset="utf-8">
    <style>
        body {{
            font-family: 'Segoe UI', Tahoma, Arial, sans-serif;
            margin: 0;
            padding: 0;
            color: #0f172a;
            line-height: 1.22;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
        }}
        .brand-banner {{
            background-color: #0f2942;
            color: #ffffff;
            border-bottom: 3px solid #c8943a;
            margin-bottom: 7px;
        }}
        .brand-banner td {{
            padding: 7px 12px;
            vertical-align: middle;
        }}
        .brand-title {{
            font-size: 15px;
            font-weight: 900;
            color: #ffffff;
            text-align: left;
            direction: rtl;
        }}
        .brand-sub {{
            font-size: 9px;
            color: #e8c47a;
            font-weight: 700;
            margin-top: 2px;
            text-align: left;
            direction: rtl;
        }}
        .status-pill {{
            background-color: #065f46;
            color: #ecfdf5;
            border: 1px solid #34d399;
            padding: 2px 7px;
            font-size: 9px;
            font-weight: 900;
            display: inline;
        }}
        .meta-pill {{
            color: #e2e8f0;
            font-size: 9.5px;
            font-weight: 700;
            text-align: left;
            direction: rtl;
        }}
        .kpi-strip {{
            margin-bottom: 7px;
            border-spacing: 6px 0;
            border-collapse: separate;
        }}
        .kpi-box {{
            border: 1px solid #cbd5e1;
            padding: 5px 10px;
            text-align: center;
            width: 33.33%;
        }}
        .kpi-box-debit {{
            background-color: #f0f6fc;
            border-top: 3px solid #0f2942;
        }}
        .kpi-box-credit {{
            background-color: #ecfdf5;
            border-top: 3px solid #047857;
        }}
        .kpi-box-rem {{
            background-color: #fef2f2;
            border-top: 3px solid #b91c1c;
        }}
        .kpi-box-lbl {{
            font-size: 8.8px;
            font-weight: 800;
            color: #475569;
            margin-bottom: 2px;
            direction: rtl;
        }}
        .kpi-box-val {{
            font-size: 13.5px;
            font-weight: 900;
            direction: rtl;
        }}
        .data-table {{
            border: 1px solid #94a3b8;
        }}
        .sec-hdr-navy {{
            background-color: #0f2942;
            color: #ffffff;
            border-bottom: 2px solid #c8943a;
            font-size: 10px;
            font-weight: 900;
            text-align: left;
            direction: rtl;
            padding: 4px 10px;
        }}
        .sec-hdr-green {{
            background-color: #065f46;
            color: #ffffff;
            border-bottom: 2px solid #34d399;
            font-size: 10px;
            font-weight: 900;
            text-align: left;
            direction: rtl;
            padding: 4px 10px;
        }}
        .data-table th.col-th {{
            background-color: #eef3f8;
            color: #1e293b;
            font-weight: 800;
            border: 1px solid #cbd5e1;
            padding: 3.2px 4px;
            text-align: center;
            font-size: 9px;
            direction: rtl;
        }}
        .data-table td {{
            border: 1px solid #cbd5e1;
            padding: {inv_pad};
            text-align: center;
            font-size: {inv_font};
        }}
        .tot-row-navy td {{
            background-color: #e6eff8;
            border-top: 1.5px solid #0f2942;
            color: #0f2942;
            font-weight: 900;
            font-size: 10px;
            padding: 4px 5px;
        }}
        .tot-row-green td {{
            background-color: #d1fae5;
            border-top: 1.5px solid #047857;
            color: #065f46;
            font-weight: 900;
            font-size: 10px;
            padding: 4px 5px;
        }}
        .summary-card {{
            border: 1.5px solid #0f2942;
            width: 100%;
        }}
        .sum-hdr {{
            background-color: #0f2942;
            color: #ffffff;
            border-bottom: 2px solid #c8943a;
            font-weight: 900;
            font-size: 10px;
            padding: 4.5px 8px;
            text-align: center;
            direction: rtl;
        }}
        .sum-lbl {{
            background-color: #f8fafc;
            color: #334155;
            font-weight: 800;
            border-bottom: 1px solid #cbd5e1;
            padding: 4.5px 8px;
            text-align: left;
            direction: rtl;
            font-size: 9.5px;
            width: 58%;
        }}
        .sum-val {{
            background-color: #ffffff;
            color: #0f2942;
            font-weight: 900;
            border-bottom: 1px solid #cbd5e1;
            padding: 4.5px 8px;
            text-align: center;
            direction: ltr;
            font-size: 11px;
            width: 42%;
        }}
        .sum-final-lbl {{
            background-color: #fbf3df;
            color: #0f2942;
            font-weight: 900;
            font-size: 10.5px;
            padding: 6px 8px;
            text-align: left;
            direction: rtl;
            border-top: 1.5px solid #c8943a;
        }}
        .sum-final-val {{
            background-color: #fbf3df;
            color: #b91c1c;
            font-weight: 900;
            font-size: 13px;
            padding: 6px 8px;
            text-align: center;
            direction: ltr;
            border-top: 1.5px solid #c8943a;
        }}
        .outside-footnote {{
            margin-top: 5px;
            padding: 4px 8px;
            background-color: #fffbeb;
            border: 1px solid #fcd34d;
            border-right: 3px solid #d97706;
            color: #92400e;
            font-size: 8.5px;
            font-weight: 800;
            text-align: left;
            direction: rtl;
        }}
    </style>
    </head>
    <body>
        <table class="brand-banner">
            <tr>
                <td style="text-align:left; width:40%;">
                    <div class="meta-pill">
                        <span class="status-pill">حساب نشط</span> &nbsp;|&nbsp; المسؤول: أحمد جلال &nbsp;|&nbsp; {today_str}
                    </div>
                </td>
                <td style="text-align:left; direction:rtl; width:60%;">
                    <div class="brand-title">{_esc(header_role)}: {_esc(client_name)}</div>
                    <div class="brand-sub">القرش للرخام والجرانيت • بيان مالي معتمد ومحدث تلقائياً من المنظومة{phone_part}</div>
                </td>
            </tr>
        </table>

        <!-- Visual L -> R so Arabic reads R -> L: الفواتير (يمين) -> الواصل (وسط) -> المتبقي (يسار) -->
        <table class="kpi-strip">
            <tr>
                <td class="kpi-box kpi-box-rem">
                    <div class="kpi-box-lbl">{_esc(rem_label)}</div>
                    <div class="kpi-box-val" style="color:#b91c1c;">‎{net_remaining:,.2f}‎ ج</div>
                </td>
                <td class="kpi-box kpi-box-credit">
                    <div class="kpi-box-lbl">إجمالي المبالغ المسددة / الواصل ‏({len(pay_rows)} دفعات)‏</div>
                    <div class="kpi-box-val" style="color:#047857;">‎{total_paid_amt:,.2f}‎ ج</div>
                </td>
                <td class="kpi-box kpi-box-debit">
                    <div class="kpi-box-lbl">{_esc(debit_label)} ‏({inv_count} فواتير)‏</div>
                    <div class="kpi-box-val" style="color:#0f2942;">‎{total_invoices_amt:,.2f}‎ ج</div>
                </td>
            </tr>
        </table>

        <table class="data-table">
            <thead>
                <tr>
                    <th colspan="7" class="sec-hdr-navy">
                        سجل الفواتير المعتمدة الصادرة ‏({inv_count} فواتير)‏
                    </th>
                </tr>
                <tr>
                    <th class="col-th">ملاحظات وبيان الصنف</th>
                    <th class="col-th">المبلغ المستحق ‏(ج)‏</th>
                    <th class="col-th">المسطح ‏(م²)‏</th>
                    <th class="col-th">القطع</th>
                    <th class="col-th">رقم وبيان الفاتورة</th>
                    <th class="col-th">التاريخ</th>
                    <th class="col-th">م</th>
                </tr>
            </thead>
            <tbody>
                {inv_rows_html}
                <tr class="tot-row-navy">
                    <td style="text-align:left; direction:rtl; padding-right:8px; font-size:8.8px;">إجمالي المسطح {total_area:,.3f} م² ({total_pcs:,.0f} قطعة/طاولة)</td>
                    <td style="font-size:11px;">{total_invoices_amt:,.2f}</td>
                    <td>{total_area:,.3f}</td>
                    <td>{total_pcs:,.0f}</td>
                    <td colspan="3" style="text-align:left; direction:rtl; padding-right:8px;">إجمالي الفواتير المعتمدة</td>
                </tr>
            </tbody>
        </table>

        <!-- Visual L -> R: Left = Summary Card (42%), Right = Payments Table (58%) -->
        <table style="width:100%; border:none; margin-top:7px;">
            <tr>
                <td style="width:42%; vertical-align:top; padding-right:9px;">
                    <table class="summary-card">
                        <tr>
                            <th colspan="2" class="sum-hdr">خلاصة الحساب المالي المعتمد</th>
                        </tr>
                        <tr>
                            <td class="sum-val">‎{total_invoices_amt:,.2f}‎ ج</td>
                            <td class="sum-lbl">{_esc(debit_label)} ({inv_count}):</td>
                        </tr>
                        <tr>
                            <td class="sum-val" style="color:#047857;">‎{total_paid_amt:,.2f}‎ ج</td>
                            <td class="sum-lbl">إجمالي المبالغ المسددة ‏(الواصل)‏:</td>
                        </tr>
                        <tr>
                            <td class="sum-final-val">‎{net_remaining:,.2f}‎ ج</td>
                            <td class="sum-final-lbl">{_esc(rem_label)}:</td>
                        </tr>
                    </table>
                    {outside_note_html}
                </td>
                <td style="width:58%; vertical-align:top;">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th colspan="5" class="sec-hdr-green">
                                    سجل الدفعات النقدية المسددة ‏(الواصل)‏ — ‏({len(pay_rows)} دفعات)‏
                                </th>
                            </tr>
                            <tr>
                                <th class="col-th">ملاحظات الدفعة</th>
                                <th class="col-th">طريقة السداد</th>
                                <th class="col-th">المبلغ ‏(ج)‏</th>
                                <th class="col-th">التاريخ</th>
                                <th class="col-th">م</th>
                            </tr>
                        </thead>
                        <tbody>
                            {pay_rows_html}
                            <tr class="tot-row-green">
                                <td colspan="3" style="text-align:left; direction:rtl; padding-right:10px; font-size:11px;">‎{total_paid_amt:,.2f}‎ جنيه مصري</td>
                                <td colspan="2" style="text-align:left; direction:rtl; padding-right:8px;">إجمالي الواصل</td>
                            </tr>
                        </tbody>
                    </table>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """

    if outside_rows:
        outside_tot_inv = round(sum(float(r["net_amount"] or 0) for r in outside_rows), 2)
        outside_tot_paid = round(sum(float(r["amount_egp"] or 0) for r in outside_pay_rows), 2)
        outside_rem = round(outside_tot_inv - outside_tot_paid, 2)
        outside_pcs = sum(float(r["total_pieces"] or 0) for r in outside_rows)
        outside_area = sum(float(r["total_area"] or 0) for r in outside_rows)
        out_names = "، ".join(str(r["invoice_no"]) for r in outside_rows)

        comb_inv = round(total_invoices_amt + outside_tot_inv, 2)
        comb_paid = round(total_paid_amt + outside_tot_paid, 2)
        comb_rem = round(comb_inv - comb_paid, 2)
        comb_pcs = total_pcs + outside_pcs
        comb_area = total_area + outside_area

        # Page 1: Brand header + Combined KPIs + Full Invoices Table (Main invoices + Volakas as 1 clear row)
        p1_html = f"""
        <!DOCTYPE html>
        <html lang="ar">
        <head>
        <meta charset="utf-8">
        <style>
            body {{ font-family: 'Segoe UI', Tahoma, Arial, sans-serif; margin: 0; padding: 0; color: #0f172a; line-height: 1.26; }}
            table {{ width: 100%; border-collapse: collapse; }}
            .brand-banner {{ background-color: #0f2942; color: #ffffff; border-bottom: 3px solid #c8943a; margin-bottom: 8px; }}
            .brand-banner td {{ padding: 8px 12px; vertical-align: middle; }}
            .brand-title {{ font-size: 15.5px; font-weight: 900; color: #ffffff; text-align: left; direction: rtl; }}
            .brand-sub {{ font-size: 9.2px; color: #e8c47a; font-weight: 700; margin-top: 2px; text-align: left; direction: rtl; }}
            .status-pill {{ background-color: #065f46; color: #ecfdf5; border: 1px solid #34d399; padding: 2px 7px; font-size: 9px; font-weight: 900; display: inline; }}
            .meta-pill {{ color: #e2e8f0; font-size: 9.5px; font-weight: 700; text-align: left; direction: rtl; }}
            .kpi-strip {{ margin-bottom: 9px; border-spacing: 6px 0; border-collapse: separate; }}
            .kpi-box {{ border: 1px solid #cbd5e1; padding: 6px 10px; text-align: center; width: 33.33%; }}
            .kpi-box-debit {{ background-color: #f0f6fc; border-top: 3px solid #0f2942; }}
            .kpi-box-credit {{ background-color: #ecfdf5; border-top: 3px solid #047857; }}
            .kpi-box-rem {{ background-color: #fef2f2; border-top: 3px solid #b91c1c; }}
            .kpi-box-lbl {{ font-size: 9px; font-weight: 800; color: #475569; margin-bottom: 2px; direction: rtl; }}
            .kpi-box-val {{ font-size: 14px; font-weight: 900; direction: rtl; }}
            .kpi-box-sub {{ font-size: 8px; font-weight: 700; color: #64748b; margin-top: 2px; direction: rtl; }}
            .data-table {{ border: 1px solid #94a3b8; }}
            .sec-hdr-navy {{ background-color: #0f2942; color: #ffffff; padding: 5px 10px; font-size: 10.5px; font-weight: 900; text-align: left; direction: rtl; border-bottom: 2px solid #c8943a; }}
            .col-th {{ background-color: #1e3a5f; color: #ffffff; font-size: 9px; font-weight: 800; padding: 4.5px 5px; border: 1px solid #33537a; text-align: center; direction: rtl; }}
            .data-table tbody td {{ font-size: 9.2px; padding: 3.4px 5px; border: 1px solid #cbd5e1; text-align: center; vertical-align: middle; direction: rtl; }}
            .sub-row {{ background-color: #f1f5f9; font-weight: 900; color: #0f2942; border-top: 1.5px solid #64748b; }}
            .vol-row {{ background-color: #fffbeb; font-weight: 800; color: #92400e; }}
            .tot-row-navy {{ background-color: #e6eff8; font-weight: 900; color: #0f2942; border-top: 2px solid #0f2942; }}
        </style>
        </head>
        <body>
            <table class="brand-banner">
                <tr>
                    <td style="text-align:left; width:40%;">
                        <div class="meta-pill">
                            <span class="status-pill">صفحة 1 من 2</span> &nbsp;|&nbsp; المسؤول: أحمد جلال &nbsp;|&nbsp; {today_str}
                        </div>
                    </td>
                    <td style="text-align:left; direction:rtl; width:60%;">
                        <div class="brand-title">{_esc(header_role)}: {_esc(client_name)} ‏(الشامل: العادي + الفولاكوس)‏</div>
                        <div class="brand-sub">القرش للرخام والجرانيت • بيان مالي موحد يوضح الحساب العادي + حساب الفولاكوس معاً{phone_part}</div>
                    </td>
                </tr>
            </table>

            <table class="kpi-strip">
                <tr>
                    <td class="kpi-box kpi-box-rem">
                        <div class="kpi-box-lbl">صافي المتبقي الكلي عند {_esc(client_name)}</div>
                        <div class="kpi-box-val" style="color:#b91c1c;">‎{comb_rem:,.2f}‎ ج</div>
                        <div class="kpi-box-sub">عادي: ‎{net_remaining:,.2f}‎ ج + فولاكوس: ‎{outside_rem:,.2f}‎ ج</div>
                    </td>
                    <td class="kpi-box kpi-box-credit">
                        <div class="kpi-box-lbl">إجمالي كل الواصل ‏({len(pay_rows) + len(outside_pay_rows)} دفعات)‏</div>
                        <div class="kpi-box-val" style="color:#047857;">‎{comb_paid:,.2f}‎ ج</div>
                        <div class="kpi-box-sub">عادي: ‎{total_paid_amt:,.2f}‎ ج + فولاكوس: ‎{outside_tot_paid:,.2f}‎ ج</div>
                    </td>
                    <td class="kpi-box kpi-box-debit">
                        <div class="kpi-box-lbl">إجمالي كل الفواتير ‏(عادي + فولاكوس)‏</div>
                        <div class="kpi-box-val" style="color:#0f2942;">‎{comb_inv:,.2f}‎ ج</div>
                        <div class="kpi-box-sub">عادي ‏({inv_count})‏: ‎{total_invoices_amt:,.2f}‎ ج + فولاكوس ‏({len(outside_rows)})‏: ‎{outside_tot_inv:,.2f}‎ ج</div>
                    </td>
                </tr>
            </table>

            <table class="data-table">
                <thead>
                    <tr>
                        <th colspan="7" class="sec-hdr-navy">
                            سجل فواتير {_esc(client_name)} — الحساب العادي ‏({inv_count} فواتير)‏ + بند الفولاكوس المجمع
                        </th>
                    </tr>
                    <tr>
                        <th class="col-th">ملاحظات وبيان الصنف</th>
                        <th class="col-th">المبلغ المستحق ‏(ج)‏</th>
                        <th class="col-th">المسطح ‏(م²)‏</th>
                        <th class="col-th">القطع</th>
                        <th class="col-th">رقم وبيان الفاتورة</th>
                        <th class="col-th">التاريخ</th>
                        <th class="col-th">م</th>
                    </tr>
                </thead>
                <tbody>
                    {inv_rows_html}
                    <tr class="sub-row">
                        <td style="text-align:left; direction:rtl; padding-right:8px; font-size:8.8px;">إجمالي الحساب العادي ({total_pcs:,.0f} قطعة • {total_area:,.3f} م²)</td>
                        <td style="font-size:10.5px;">{total_invoices_amt:,.2f}</td>
                        <td>{total_area:,.3f}</td>
                        <td>{total_pcs:,.0f}</td>
                        <td colspan="3" style="text-align:left; direction:rtl; padding-right:8px;">مجموع الحساب العادي ‏({inv_count} فواتير)‏</td>
                    </tr>
                    <tr class="vol-row">
                        <td style="text-align:left; direction:rtl; padding-right:8px; font-size:8.6px;">يشمل ({_esc(out_names)}) — واصل: {outside_tot_paid:,.2f} ج | متبقي: {outside_rem:,.2f} ج ‏(له كشف تفصيلي مستقل)‏</td>
                        <td style="font-size:10.5px; font-weight:900; color:#92400e;">{outside_tot_inv:,.2f}</td>
                        <td>{outside_area:,.3f}</td>
                        <td>{outside_pcs:,.0f}</td>
                        <td style="font-weight:900; color:#92400e; direction:rtl;">حساب الفولاكوس ‏(بند مجمع)‏</td>
                        <td style="direction:rtl; font-weight:800; color:#92400e;">{len(outside_rows)} فواتير</td>
                        <td style="color:#92400e; font-weight:900;">★</td>
                    </tr>
                    <tr class="tot-row-navy">
                        <td style="text-align:left; direction:rtl; padding-right:8px; font-size:9px;">الإجمالي الكلي على {_esc(client_name)} ({comb_pcs:,.0f} قطعة • {comb_area:,.3f} م²)</td>
                        <td style="font-size:11.5px;">{comb_inv:,.2f}</td>
                        <td>{comb_area:,.3f}</td>
                        <td>{comb_pcs:,.0f}</td>
                        <td colspan="3" style="text-align:left; direction:rtl; padding-right:8px;">إجمالي كل الفواتير ‏(العادي + الفولاكوس)‏</td>
                    </tr>
                </tbody>
            </table>
        </body>
        </html>
        """

        # Page 2: Payments ledger (Main payments + Volakas payments as 1 clear row) + Dual Account Breakdown Summary Table
        p2_html = f"""
        <!DOCTYPE html>
        <html lang="ar">
        <head>
        <meta charset="utf-8">
        <style>
            body {{ font-family: 'Segoe UI', Tahoma, Arial, sans-serif; margin: 0; padding: 0; color: #0f172a; line-height: 1.3; }}
            table {{ width: 100%; border-collapse: collapse; }}
            .brand-banner {{ background-color: #0f2942; color: #ffffff; border-bottom: 3px solid #c8943a; margin-bottom: 12px; }}
            .brand-banner td {{ padding: 8px 12px; vertical-align: middle; }}
            .brand-title {{ font-size: 14.5px; font-weight: 900; color: #ffffff; text-align: left; direction: rtl; }}
            .brand-sub {{ font-size: 9px; color: #e8c47a; font-weight: 700; margin-top: 2px; text-align: left; direction: rtl; }}
            .status-pill {{ background-color: #065f46; color: #ecfdf5; border: 1px solid #34d399; padding: 2px 7px; font-size: 9px; font-weight: 900; display: inline; }}
            .meta-pill {{ color: #e2e8f0; font-size: 9.5px; font-weight: 700; text-align: left; direction: rtl; }}
            .data-table {{ border: 1px solid #94a3b8; margin-bottom: 14px; }}
            .sec-hdr-green {{ background-color: #065f46; color: #ffffff; padding: 6px 10px; font-size: 11px; font-weight: 900; text-align: left; direction: rtl; border-bottom: 2px solid #34d399; }}
            .sec-hdr-navy {{ background-color: #0f2942; color: #ffffff; padding: 6px 10px; font-size: 11px; font-weight: 900; text-align: left; direction: rtl; border-bottom: 2px solid #c8943a; }}
            .col-th {{ background-color: #1e3a5f; color: #ffffff; font-size: 9.5px; font-weight: 800; padding: 5px 6px; border: 1px solid #33537a; text-align: center; direction: rtl; }}
            .data-table tbody td {{ font-size: 9.8px; padding: 5.5px 7px; border: 1px solid #cbd5e1; text-align: center; vertical-align: middle; direction: rtl; }}
            .vol-row {{ background-color: #fffbeb; font-weight: 800; color: #92400e; }}
            .tot-row-green {{ background-color: #dcfce7; font-weight: 900; color: #065f46; border-top: 2px solid #047857; }}
            .grand-row {{ background-color: #fbf3df; font-weight: 900; color: #0f2942; border-top: 2px solid #c8943a; font-size: 11.5px; }}
            .note-box {{ margin-top: 8px; padding: 7px 10px; background-color: #f8fafc; border: 1px solid #cbd5e1; border-right: 4px solid #0f2942; color: #334155; font-size: 9.2px; font-weight: 700; text-align: left; direction: rtl; }}
        </style>
        </head>
        <body>
            <table class="brand-banner">
                <tr>
                    <td style="text-align:left; width:38%;">
                        <div class="meta-pill">
                            <span class="status-pill">صفحة 2 من 2</span> &nbsp;|&nbsp; المسؤول: أحمد جلال &nbsp;|&nbsp; {today_str}
                        </div>
                    </td>
                    <td style="text-align:left; direction:rtl; width:62%;">
                        <div class="brand-title">سجل الواصل وخلاصة الحساب الشامل — {_esc(client_name)}</div>
                        <div class="brand-sub">توضيح الحساب العادي + حساب الفولاكوس والإجمالي الكلي المستحق عند {_esc(client_name)}</div>
                    </td>
                </tr>
            </table>

            <table class="data-table">
                <thead>
                    <tr>
                        <th colspan="5" class="sec-hdr-green">
                            سجل الدفعات النقدية المسددة ‏(الواصل)‏ — الحساب العادي ‏({len(pay_rows)} دفعات)‏ + إجمالي واصل الفولاكوس ‏({len(outside_pay_rows)} دفعات)‏
                        </th>
                    </tr>
                    <tr>
                        <th class="col-th">ملاحظات الدفعة</th>
                        <th class="col-th">طريقة السداد</th>
                        <th class="col-th">المبلغ ‏(ج)‏</th>
                        <th class="col-th">التاريخ</th>
                        <th class="col-th">م</th>
                    </tr>
                </thead>
                <tbody>
                    {pay_rows_html}
                    <tr style="background-color:#f1f5f9; font-weight:900;">
                        <td colspan="2" style="text-align:left; direction:rtl; padding-right:8px; color:#334155;">مجموع واصل الحساب العادي ‏({len(pay_rows)} دفعات)‏</td>
                        <td style="color:#047857; font-weight:900; direction:rtl;">‎{total_paid_amt:,.2f}‎ ج</td>
                        <td colspan="2" style="color:#475569;">الحساب العادي</td>
                    </tr>
                    <tr class="vol-row">
                        <td style="text-align:left; direction:rtl; padding-right:8px; font-weight:800; color:#92400e;">إجمالي الواصل في حساب الفولاكوس ({len(outside_pay_rows)} دفعات — بالتفصيل في كشف الفولاكوس المستقل)</td>
                        <td style="font-weight:700; color:#92400e;">نقداً</td>
                        <td style="font-weight:900; color:#047857; direction:rtl;">‎{outside_tot_paid:,.2f}‎ ج</td>
                        <td style="color:#92400e; font-weight:800;">{len(outside_pay_rows)} دفعات</td>
                        <td style="color:#92400e; font-weight:900;">★</td>
                    </tr>
                    <tr class="tot-row-green">
                        <td colspan="2" style="text-align:left; direction:rtl; padding-right:8px; font-size:10.5px;">إجمالي كل الواصل من {_esc(client_name)} ‏(العادي + الفولاكوس)‏</td>
                        <td style="font-size:12px; direction:rtl;">‎{comb_paid:,.2f}‎ ج</td>
                        <td colspan="2" style="font-size:10.5px;">الإجمالي الكلي للواصل</td>
                    </tr>
                </tbody>
            </table>

            <!-- Visual L -> R: المتبقي (L) -> الواصل -> إجمالي الفواتير -> الحساب (R) -->
            <table class="data-table">
                <thead>
                    <tr>
                        <th colspan="4" class="sec-hdr-navy">
                            الخلاصة المالية الموحدة — جميع المستحقات عند {_esc(client_name)} ‏(العادي + الفولاكوس)‏
                        </th>
                    </tr>
                    <tr>
                        <th class="col-th" style="width:24%;">صافي المتبقي ‏(ج)‏</th>
                        <th class="col-th" style="width:24%;">إجمالي الواصل ‏(ج)‏</th>
                        <th class="col-th" style="width:24%;">إجمالي الفواتير ‏(ج)‏</th>
                        <th class="col-th" style="width:28%;">الحساب / البيان</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td style="font-weight:900; color:#b91c1c; font-size:11px; direction:rtl;">‎{net_remaining:,.2f}‎ ج</td>
                        <td style="font-weight:900; color:#047857; font-size:11px; direction:rtl;">‎{total_paid_amt:,.2f}‎ ج</td>
                        <td style="font-weight:900; color:#0f2942; font-size:11px; direction:rtl;">‎{total_invoices_amt:,.2f}‎ ج</td>
                        <td style="font-weight:900; color:#0f2942; text-align:left; direction:rtl; padding-right:10px;">الحساب العادي ‏({inv_count} فواتير • {len(pay_rows)} دفعات)‏</td>
                    </tr>
                    <tr class="vol-row">
                        <td style="font-weight:900; color:#b91c1c; font-size:11px; direction:rtl;">‎{outside_rem:,.2f}‎ ج</td>
                        <td style="font-weight:900; color:#047857; font-size:11px; direction:rtl;">‎{outside_tot_paid:,.2f}‎ ج</td>
                        <td style="font-weight:900; color:#92400e; font-size:11px; direction:rtl;">‎{outside_tot_inv:,.2f}‎ ج</td>
                        <td style="font-weight:900; color:#92400e; text-align:left; direction:rtl; padding-right:10px;">حساب الفولاكوس — بند مجمع ‏({len(outside_rows)} فواتير • {len(outside_pay_rows)} دفعات)‏</td>
                    </tr>
                    <tr class="grand-row">
                        <td style="color:#b91c1c; font-size:13.5px; direction:rtl;">‎{comb_rem:,.2f}‎ ج</td>
                        <td style="color:#047857; font-size:12.5px; direction:rtl;">‎{comb_paid:,.2f}‎ ج</td>
                        <td style="color:#0f2942; font-size:12.5px; direction:rtl;">‎{comb_inv:,.2f}‎ ج</td>
                        <td style="color:#0f2942; font-size:11.5px; text-align:left; direction:rtl; padding-right:10px;">الإجمالي الكلي المستحق عند {_esc(client_name)}</td>
                    </tr>
                </tbody>
            </table>

            <div class="note-box">
                ملحوظة: حساب الفولاكوس ({_esc(out_names)}) مُدرج أعلاه كبند واحد مجمّع لتوضيح إجمالي الرصيد الكلي عند {_esc(client_name)}، كما يتوفر له كشف حساب مستقل مفصّل بالفواتير والدفعات.
            </div>
        </body>
        </html>
        """

        doc = pymupdf.open()
        rect = pymupdf.Rect(16, 14, 826, 581)
        p1 = doc.new_page(width=842, height=595)
        p1.insert_htmlbox(rect, p1_html)
        p2 = doc.new_page(width=842, height=595)
        p2.insert_htmlbox(rect, p2_html)
    elif len(inv_rows) + len(pay_rows) > 16:
        # Clean spacious 2-page layout for unified accounts with many invoices & payments
        sp1_html = f"""
        <!DOCTYPE html>
        <html lang="ar">
        <head>
        <meta charset="utf-8">
        <style>
            body {{ font-family: 'Segoe UI', Tahoma, Arial, sans-serif; margin: 0; padding: 0; color: #0f172a; line-height: 1.24; }}
            table {{ width: 100%; border-collapse: collapse; }}
            .brand-banner {{ background-color: #0f2942; color: #ffffff; border-bottom: 3px solid #c8943a; margin-bottom: 8px; }}
            .brand-banner td {{ padding: 8px 12px; vertical-align: middle; }}
            .brand-title {{ font-size: 15.5px; font-weight: 900; color: #ffffff; text-align: left; direction: rtl; }}
            .brand-sub {{ font-size: 9.2px; color: #e8c47a; font-weight: 700; margin-top: 2px; text-align: left; direction: rtl; }}
            .status-pill {{ background-color: #065f46; color: #ecfdf5; border: 1px solid #34d399; padding: 2px 7px; font-size: 9px; font-weight: 900; display: inline; }}
            .meta-pill {{ color: #e2e8f0; font-size: 9.5px; font-weight: 700; text-align: left; direction: rtl; }}
            .kpi-strip {{ margin-bottom: 9px; border-spacing: 6px 0; border-collapse: separate; }}
            .kpi-box {{ border: 1px solid #cbd5e1; padding: 6px 10px; text-align: center; width: 33.33%; }}
            .kpi-box-debit {{ background-color: #f0f6fc; border-top: 3px solid #0f2942; }}
            .kpi-box-credit {{ background-color: #ecfdf5; border-top: 3px solid #047857; }}
            .kpi-box-rem {{ background-color: #fef2f2; border-top: 3px solid #b91c1c; }}
            .kpi-box-lbl {{ font-size: 9px; font-weight: 800; color: #475569; margin-bottom: 2px; direction: rtl; }}
            .kpi-box-val {{ font-size: 14px; font-weight: 900; direction: rtl; }}
            .data-table {{ border: 1px solid #94a3b8; }}
            .sec-hdr-navy {{ background-color: #0f2942; color: #ffffff; padding: 5px 10px; font-size: 10.5px; font-weight: 900; text-align: left; direction: rtl; border-bottom: 2px solid #c8943a; }}
            .col-th {{ background-color: #1e3a5f; color: #ffffff; font-size: 9px; font-weight: 800; padding: 4.5px 5px; border: 1px solid #33537a; text-align: center; direction: rtl; }}
            .data-table tbody td {{ font-size: 9.1px; padding: 3.3px 5px; border: 1px solid #cbd5e1; text-align: center; vertical-align: middle; direction: rtl; }}
            .tot-row-navy {{ background-color: #e6eff8; font-weight: 900; color: #0f2942; border-top: 2px solid #0f2942; }}
        </style>
        </head>
        <body>
            <table class="brand-banner">
                <tr>
                    <td style="text-align:left; width:40%;">
                        <div class="meta-pill">
                            <span class="status-pill">صفحة 1 من 2</span> &nbsp;|&nbsp; المسؤول: أحمد جلال &nbsp;|&nbsp; {today_str}
                        </div>
                    </td>
                    <td style="text-align:left; direction:rtl; width:60%;">
                        <div class="brand-title">{_esc(header_role)}: {_esc(client_name)}</div>
                        <div class="brand-sub">القرش للرخام والجرانيت • بيان مالي موحد ومحدث تلقائياً من المنظومة{phone_part}</div>
                    </td>
                </tr>
            </table>
            <table class="kpi-strip">
                <tr>
                    <td class="kpi-box kpi-box-rem">
                        <div class="kpi-box-lbl">{_esc(rem_label)}</div>
                        <div class="kpi-box-val" style="color:#b91c1c;">‎{net_remaining:,.2f}‎ ج</div>
                    </td>
                    <td class="kpi-box kpi-box-credit">
                        <div class="kpi-box-lbl">إجمالي المبالغ المسددة / الواصل ‏({len(pay_rows)} دفعات)‏</div>
                        <div class="kpi-box-val" style="color:#047857;">‎{total_paid_amt:,.2f}‎ ج</div>
                    </td>
                    <td class="kpi-box kpi-box-debit">
                        <div class="kpi-box-lbl">{_esc(debit_label)} ‏({inv_count} فاتورة)‏</div>
                        <div class="kpi-box-val" style="color:#0f2942;">‎{total_invoices_amt:,.2f}‎ ج</div>
                    </td>
                </tr>
            </table>
            <table class="data-table">
                <thead>
                    <tr>
                        <th colspan="7" class="sec-hdr-navy">سجل الفواتير المعتمدة الصادرة ‏({inv_count} فاتورة)‏</th>
                    </tr>
                    <tr>
                        <th class="col-th">ملاحظات وبيان الصنف</th>
                        <th class="col-th">المبلغ المستحق ‏(ج)‏</th>
                        <th class="col-th">المسطح ‏(م²)‏</th>
                        <th class="col-th">القطع</th>
                        <th class="col-th">رقم وبيان الفاتورة</th>
                        <th class="col-th">التاريخ</th>
                        <th class="col-th">م</th>
                    </tr>
                </thead>
                <tbody>
                    {inv_rows_html}
                    <tr class="tot-row-navy">
                        <td style="text-align:left; direction:rtl; padding-right:8px; font-size:9px;">إجمالي المسطح {total_area:,.3f} م² ‏({total_pcs:,.0f} قطعة/طاولة)‏</td>
                        <td style="font-size:11px;">{total_invoices_amt:,.2f}</td>
                        <td>{total_area:,.3f}</td>
                        <td>{total_pcs:,.0f}</td>
                        <td colspan="3" style="text-align:left; direction:rtl; padding-right:8px;">إجمالي الفواتير المعتمدة</td>
                    </tr>
                </tbody>
            </table>
        </body>
        </html>
        """

        sp2_html = f"""
        <!DOCTYPE html>
        <html lang="ar">
        <head>
        <meta charset="utf-8">
        <style>
            body {{ font-family: 'Segoe UI', Tahoma, Arial, sans-serif; margin: 0; padding: 0; color: #0f172a; line-height: 1.28; }}
            table {{ width: 100%; border-collapse: collapse; }}
            .brand-banner {{ background-color: #0f2942; color: #ffffff; border-bottom: 3px solid #c8943a; margin-bottom: 12px; }}
            .brand-banner td {{ padding: 8px 12px; vertical-align: middle; }}
            .brand-title {{ font-size: 14.5px; font-weight: 900; color: #ffffff; text-align: left; direction: rtl; }}
            .brand-sub {{ font-size: 9px; color: #e8c47a; font-weight: 700; margin-top: 2px; text-align: left; direction: rtl; }}
            .status-pill {{ background-color: #065f46; color: #ecfdf5; border: 1px solid #34d399; padding: 2px 7px; font-size: 9px; font-weight: 900; display: inline; }}
            .meta-pill {{ color: #e2e8f0; font-size: 9.5px; font-weight: 700; text-align: left; direction: rtl; }}
            .data-table {{ border: 1px solid #94a3b8; margin-bottom: 14px; }}
            .sec-hdr-green {{ background-color: #065f46; color: #ffffff; padding: 6px 10px; font-size: 11px; font-weight: 900; text-align: left; direction: rtl; border-bottom: 2px solid #34d399; }}
            .col-th {{ background-color: #1e3a5f; color: #ffffff; font-size: 9.5px; font-weight: 800; padding: 5px 6px; border: 1px solid #33537a; text-align: center; direction: rtl; }}
            .data-table tbody td {{ font-size: 9.5px; padding: 5px 7px; border: 1px solid #cbd5e1; text-align: center; vertical-align: middle; direction: rtl; }}
            .tot-row-green {{ background-color: #dcfce7; font-weight: 900; color: #065f46; border-top: 2px solid #047857; }}
            .summary-card {{ border: 1.5px solid #0f2942; width: 62%; margin: 0 auto; }}
            .sum-hdr {{ background-color: #0f2942; color: #ffffff; padding: 6px 10px; font-size: 11px; font-weight: 900; text-align: center; border-bottom: 2px solid #c8943a; direction: rtl; }}
            .sum-lbl {{ background-color: #f8fafc; color: #334155; font-weight: 800; border-bottom: 1px solid #cbd5e1; padding: 6px 10px; text-align: left; direction: rtl; font-size: 10.5px; width: 58%; }}
            .sum-val {{ background-color: #ffffff; color: #0f2942; font-weight: 900; border-bottom: 1px solid #cbd5e1; padding: 6px 10px; text-align: center; direction: rtl; font-size: 12px; width: 42%; }}
            .sum-final-lbl {{ background-color: #fbf3df; color: #0f2942; font-weight: 900; font-size: 11.5px; padding: 8px 10px; text-align: left; direction: rtl; border-top: 1.5px solid #c8943a; }}
            .sum-final-val {{ background-color: #fbf3df; color: #b91c1c; font-weight: 900; font-size: 14px; padding: 8px 10px; text-align: center; direction: rtl; border-top: 1.5px solid #c8943a; }}
        </style>
        </head>
        <body>
            <table class="brand-banner">
                <tr>
                    <td style="text-align:left; width:38%;">
                        <div class="meta-pill">
                            <span class="status-pill">صفحة 2 من 2</span> &nbsp;|&nbsp; المسؤول: أحمد جلال &nbsp;|&nbsp; {today_str}
                        </div>
                    </td>
                    <td style="text-align:left; direction:rtl; width:62%;">
                        <div class="brand-title">سجل الواصل وخلاصة الحساب الموحد — {_esc(client_name)}</div>
                        <div class="brand-sub">القرش للرخام والجرانيت • كافة الدفعات الواصلة بالتواريخ وصافي الرصيد المستحق</div>
                    </td>
                </tr>
            </table>
            <table class="data-table">
                <thead>
                    <tr>
                        <th colspan="5" class="sec-hdr-green">سجل الدفعات النقدية المسددة ‏(الواصل)‏ — ‏({len(pay_rows)} دفعات)‏</th>
                    </tr>
                    <tr>
                        <th class="col-th">ملاحظات الدفعة والمستلم</th>
                        <th class="col-th">طريقة السداد</th>
                        <th class="col-th">المبلغ ‏(ج)‏</th>
                        <th class="col-th">التاريخ</th>
                        <th class="col-th">م</th>
                    </tr>
                </thead>
                <tbody>
                    {pay_rows_html}
                    <tr class="tot-row-green">
                        <td colspan="2" style="text-align:left; direction:rtl; padding-right:10px; font-size:10.5px;">إجمالي الواصل من {_esc(client_name)} ‏({len(pay_rows)} دفعات)‏</td>
                        <td style="font-size:12px;">‎{total_paid_amt:,.2f}‎ ج</td>
                        <td colspan="2" style="font-size:10.5px;">إجمالي الواصل</td>
                    </tr>
                </tbody>
            </table>
            <table class="summary-card">
                <tr><th colspan="2" class="sum-hdr">خلاصة الحساب المالي المعتمد — {_esc(client_name)}</th></tr>
                <tr>
                    <td class="sum-val">‎{total_invoices_amt:,.2f}‎ ج</td>
                    <td class="sum-lbl">{_esc(debit_label)} ‏({inv_count} فاتورة)‏:</td>
                </tr>
                <tr>
                    <td class="sum-val" style="color:#047857;">‎{total_paid_amt:,.2f}‎ ج</td>
                    <td class="sum-lbl">إجمالي المبالغ المسددة ‏(الواصل — {len(pay_rows)} دفعات)‏:</td>
                </tr>
                <tr>
                    <td class="sum-final-val">‎{net_remaining:,.2f}‎ ج</td>
                    <td class="sum-final-lbl">{_esc(rem_label)}:</td>
                </tr>
            </table>
        </body>
        </html>
        """

        doc = pymupdf.open()
        rect = pymupdf.Rect(16, 14, 826, 581)
        p1 = doc.new_page(width=842, height=595)
        p1.insert_htmlbox(rect, sp1_html)
        p2 = doc.new_page(width=842, height=595)
        p2.insert_htmlbox(rect, sp2_html)
    else:
        doc = pymupdf.open()
        page = doc.new_page(width=842, height=595)  # A4 Landscape
        rect = pymupdf.Rect(16, 14, 826, 581)
        page.insert_htmlbox(rect, html_content)

    pdf_bytes = doc.tobytes()

    if output_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path)

    doc.close()
    return pdf_bytes


if __name__ == "__main__":
    test_out = os.path.join(r"I:\خالي أحمد جلال\الحاج صلاح", "كشف حساب الحاج صلاح.pdf")
    generate_client_statement_pdf("الحاج صلاح", test_out)
    bundled_out = os.path.join(BASE_DIR, "bundled_files", "الحاج صلاح", "كشف حساب الحاج صلاح.pdf")
    generate_client_statement_pdf("الحاج صلاح", bundled_out)


def generate_outside_account_statement_pdf(client_name: str, conn=None) -> bytes:
    """
    Generates a standalone 1-page A4 Landscape executive PDF statement for a client's
    separate outside-account invoices & payments (e.g. Volakas / حساب الفولاكوس المنفصل).
    """
    close_conn = False
    if conn is None:
        conn = get_connection()
        close_conn = True

    c = conn.cursor()
    cl = c.execute("SELECT * FROM clients WHERE name = ?", (client_name,)).fetchone()
    client_phone = (cl["phone"] if cl and cl["phone"] not in (None, "", "01000000001", "01000000000") else "")

    out_invs = c.execute("""
        SELECT id, invoice_no, invoice_date, total_pieces, total_area, net_amount, notes
        FROM invoices
        WHERE client_name = ? AND status = 'خارج الحساب'
        ORDER BY invoice_date ASC, id ASC
    """, (client_name,)).fetchall()

    out_pays = c.execute("""
        SELECT id, payment_date, amount_egp, payment_method, notes
        FROM client_payments
        WHERE client_name = ? AND COALESCE(is_outside, 0) = 1
        ORDER BY payment_date ASC, id ASC
    """, (client_name,)).fetchall()

    if close_conn:
        conn.close()

    tot_inv = round(sum(float(r["net_amount"] or 0) for r in out_invs), 2)
    tot_area = sum(float(r["total_area"] or 0) for r in out_invs)
    tot_pcs = sum(float(r["total_pieces"] or 0) for r in out_invs)
    tot_paid = round(sum(float(r["amount_egp"] or 0) for r in out_pays), 2)
    rem = round(tot_inv - tot_paid, 2)
    today_str = datetime.now().strftime("%Y/%m/%d")

    inv_tr = []
    for idx, inv in enumerate(out_invs, 1):
        bg = "#ffffff" if idx % 2 == 1 else "#f8fafc"
        pcs_v = float(inv["total_pieces"] or 0)
        pcs_s = f"{pcs_v:,.0f}" if pcs_v.is_integer() else f"{pcs_v:,.2f}"
        inv_tr.append(f"""
        <tr style="background-color:{bg};">
            <td style="text-align:left; direction:rtl; color:#475569; font-size:9px; padding:4px 6px;">{_esc(inv["notes"] or "-")}</td>
            <td style="font-weight:900; color:#0f2942; font-size:10px; padding:4px 5px;">{float(inv["net_amount"] or 0):,.2f}</td>
            <td style="font-weight:700; color:#334155; font-size:9.5px; padding:4px 5px;">{float(inv["total_area"] or 0):,.3f}</td>
            <td style="font-weight:700; color:#334155; font-size:9.5px; padding:4px 5px;">{pcs_s}</td>
            <td style="font-weight:800; color:#0f2942; direction:rtl; font-size:10px; padding:4px 5px;">{_esc(inv["invoice_no"] or "-")}</td>
            <td style="color:#475569; direction:ltr; font-size:9.5px; padding:4px 5px;">{_esc(_fmt_date(inv["invoice_date"] or "-"))}</td>
            <td style="color:#64748b; font-weight:700; font-size:9.5px; padding:4px 5px;">{idx}</td>
        </tr>
        """)
    if not inv_tr:
        inv_tr.append('<tr><td colspan="7" style="padding:10px; color:#64748b; direction:rtl;">لا توجد فواتير خارج الحساب</td></tr>')

    pay_tr = []
    for idx, p in enumerate(out_pays, 1):
        bg = "#ffffff" if idx % 2 == 1 else "#f0fdf4"
        pay_tr.append(f"""
        <tr style="background-color:{bg};">
            <td style="text-align:left; direction:rtl; color:#475569; font-size:9px; padding:4px 6px;">{_esc(p["notes"] or "واصل فولاكوس")}</td>
            <td style="color:#334155; direction:rtl; font-size:9.5px; padding:4px 5px;">{_esc(p["payment_method"] or "نقداً")}</td>
            <td style="font-weight:900; color:#047857; font-size:10.5px; padding:4px 5px;">{float(p["amount_egp"] or 0):,.2f} ج</td>
            <td style="color:#334155; direction:ltr; font-weight:700; font-size:9.5px; padding:4px 5px;">{_esc(_fmt_date(p["payment_date"] or "-"))}</td>
            <td style="color:#64748b; font-weight:700; font-size:9.5px; padding:4px 5px;">{idx}</td>
        </tr>
        """)
    if not pay_tr:
        pay_tr.append('<tr><td colspan="5" style="padding:10px; color:#64748b; direction:rtl;">لا توجد دفعات مسجلة خارج الحساب</td></tr>')

    tot_pcs_s = f"{tot_pcs:,.0f}" if float(tot_pcs).is_integer() else f"{tot_pcs:,.2f}"
    phone_part = f" &nbsp;|&nbsp; هاتف: {_esc(client_phone)}" if client_phone else ""

    html_content = f"""
    <!DOCTYPE html><html lang="ar"><head><meta charset="utf-8"><style>
        body {{ font-family: 'Segoe UI', Tahoma, Arial, sans-serif; margin: 0; padding: 0; color: #0f172a; line-height: 1.25; }}
        table {{ width: 100%; border-collapse: collapse; }}
        .brand-banner {{ background-color: #0f2942; color: #ffffff; border-bottom: 3px solid #c8943a; margin-bottom: 8px; }}
        .brand-banner td {{ padding: 8px 12px; vertical-align: middle; }}
        .brand-title {{ font-size: 16px; font-weight: 900; color: #ffffff; text-align: left; direction: rtl; }}
        .brand-sub {{ font-size: 9.5px; color: #e8c47a; font-weight: 700; margin-top: 2px; text-align: left; direction: rtl; }}
        .kpi-strip {{ margin-bottom: 9px; border: none; }}
        .kpi-strip td {{ padding: 0 4px; border: none; width: 33.33%; }}
        .kpi-box {{ border: 1px solid #cbd5e1; border-top: 3px solid #0f2942; background-color: #f8fafc; padding: 7px 10px; text-align: center; }}
        .kpi-box-green {{ border-top: 3px solid #047857; background-color: #ecfdf5; }}
        .kpi-box-red {{ border-top: 3px solid #b91c1c; background-color: #fef2f2; }}
        .kpi-title {{ font-size: 9.5px; font-weight: 800; color: #475569; direction: rtl; margin-bottom: 3px; }}
        .kpi-num {{ font-size: 15px; font-weight: 900; color: #0f2942; direction: ltr; }}
        .kpi-num-green {{ color: #047857; }}
        .kpi-num-red {{ color: #b91c1c; }}
        .sec-title {{ background-color: #0f2942; color: #ffffff; border-bottom: 2px solid #c8943a; font-size: 10.5px; font-weight: 900; padding: 5px 9px; text-align: left; direction: rtl; }}
        .sec-title-green {{ background-color: #065f46; border-bottom: 2px solid #10b981; }}
        .ledger-table {{ border: 1px solid #94a3b8; margin-bottom: 9px; }}
        .ledger-table th {{ background-color: #eef3f8; color: #1e293b; font-weight: 800; font-size: 9.5px; border: 1px solid #cbd5e1; padding: 4.5px 5px; text-align: center; direction: rtl; }}
        .ledger-table td {{ border: 1px solid #cbd5e1; text-align: center; direction: rtl; }}
        .tot-row-blue td {{ background-color: #e6eff8; border-top: 1.5px solid #0f2942; color: #0f2942; font-weight: 900; font-size: 10.5px; padding: 5px; }}
        .tot-row-green td {{ background-color: #d1fae5; border-top: 1.5px solid #047857; color: #065f46; font-weight: 900; font-size: 10.5px; padding: 5px; }}
        .bottom-split {{ width: 100%; border: none; }}
        .bottom-split > tbody > tr > td {{ border: none; vertical-align: top; }}
        .summary-card {{ border: 1.5px solid #0f2942; width: 100%; }}
        .sum-hdr {{ background-color: #0f2942; color: #ffffff; border-bottom: 2px solid #c8943a; font-weight: 900; font-size: 10.5px; padding: 5px 8px; text-align: center; direction: rtl; }}
        .sum-lbl {{ background-color: #f8fafc; color: #334155; font-weight: 800; border-bottom: 1px solid #cbd5e1; padding: 5.5px 8px; text-align: left; direction: rtl; font-size: 10px; width: 58%; }}
        .sum-val {{ background-color: #ffffff; color: #0f2942; font-weight: 900; border-bottom: 1px solid #cbd5e1; padding: 5.5px 8px; text-align: center; direction: ltr; font-size: 11.5px; width: 42%; }}
        .sum-rem-lbl {{ background-color: #fbf3df; color: #0f2942; font-weight: 900; border-top: 1.5px solid #c8943a; padding: 7px 8px; text-align: left; direction: rtl; font-size: 11px; }}
        .sum-rem-val {{ background-color: #fbf3df; color: #b91c1c; font-weight: 900; border-top: 1.5px solid #c8943a; padding: 7px 8px; text-align: center; direction: ltr; font-size: 14px; }}
        .note-box {{ margin-top: 8px; padding: 5px 10px; background-color: #fffbeb; border: 1px solid #f59e0b; border-right: 3px solid #d97706; color: #92400e; font-size: 9px; font-weight: 800; text-align: left; direction: rtl; }}
    </style></head><body>
        <table class="brand-banner"><tr>
            <td style="width:42%; text-align:left; direction:rtl; font-size:9.5px; color:#e2e8f0; font-weight:700;">
                {today_str} &nbsp;|&nbsp; المسؤول: أحمد جلال{phone_part} &nbsp;|&nbsp; <span style="color:#fcd34d; font-weight:900;">حساب منفصل ‏(خارج الحساب)‏</span>
            </td>
            <td style="width:58%; text-align:left; direction:rtl;">
                <div class="brand-title">كشف حساب الفولاكوس (منفصل): {_esc(client_name)}</div>
                <div class="brand-sub">القرش للرخام والجرانيت • حساب الفولاكوس المستقل خارج الحساب الرئيسي</div>
            </td>
        </tr></table>

        <table class="kpi-strip"><tr>
            <td><div class="kpi-box kpi-box-red"><div class="kpi-title">صافي المتبقي في حساب الفولاكوس</div><div class="kpi-num kpi-num-red">{rem:,.2f} ج</div></div></td>
            <td><div class="kpi-box kpi-box-green"><div class="kpi-title">إجمالي الواصل في الفولاكوس ({len(out_pays)} دفعة)</div><div class="kpi-num kpi-num-green">{tot_paid:,.2f} ج</div></div></td>
            <td><div class="kpi-box"><div class="kpi-title">إجمالي فواتير الفولاكوس ({len(out_invs)} فاتورة)</div><div class="kpi-num">{tot_inv:,.2f} ج</div></div></td>
        </tr></table>

        <table class="ledger-table">
            <thead>
                <tr><th colspan="7" class="sec-title">سجل فواتير الفولاكوس (خارج الحساب) — {len(out_invs)} فواتير</th></tr>
                <tr>
                    <th style="width:27%;">ملاحظات وبيان الصنف</th>
                    <th style="width:15%;">المبلغ المستحق ‏(ج)‏</th>
                    <th style="width:12%;">المسطح ‏(م²)‏</th>
                    <th style="width:9%;">الطاولات</th>
                    <th style="width:18%;">رقم وبيان الفاتورة</th>
                    <th style="width:13%;">التاريخ</th>
                    <th style="width:6%;">م</th>
                </tr>
            </thead>
            <tbody>
                {"".join(inv_tr)}
                <tr class="tot-row-blue">
                    <td style="text-align:left; direction:rtl; font-size:9px; padding-right:6px;">إجمالي المسطح {tot_area:,.3f} م² ({tot_pcs_s} طاولة)</td>
                    <td>{tot_inv:,.2f}</td>
                    <td>{tot_area:,.3f}</td>
                    <td>{tot_pcs_s}</td>
                    <td colspan="3" style="text-align:left; direction:rtl; padding-right:8px;">إجمالي فواتير الفولاكوس</td>
                </tr>
            </tbody>
        </table>

        <table class="bottom-split"><tr>
            <td style="width:44%; padding-right:10px;">
                <table class="summary-card">
                    <tr><th colspan="2" class="sum-hdr">خلاصة حساب الفولاكوس المنفصل</th></tr>
                    <tr><td class="sum-val">{tot_inv:,.2f} ج</td><td class="sum-lbl">إجمالي فواتير الفولاكوس ({len(out_invs)}):</td></tr>
                    <tr><td class="sum-val" style="color:#047857;">{tot_paid:,.2f} ج</td><td class="sum-lbl">إجمالي الواصل في الفولاكوس ({len(out_pays)}):</td></tr>
                    <tr><td class="sum-rem-val">{rem:,.2f} ج</td><td class="sum-rem-lbl">صافي المتبقي في الفولاكوس:</td></tr>
                </table>
                <div class="note-box">هذا الكشف يخص حساب رخام الفولاكوس المنفصل فقط وغير مضاف على الرصيد الرئيسي للعميل.</div>
            </td>
            <td style="width:56%;">
                <table class="ledger-table" style="margin-bottom:0;">
                    <thead>
                        <tr><th colspan="5" class="sec-title sec-title-green">سجل الدفعات الواصلة في الفولاكوس — ({len(out_pays)} دفعات)</th></tr>
                        <tr>
                            <th style="width:36%;">بيان الدفعة</th>
                            <th style="width:14%;">الطريقة</th>
                            <th style="width:22%;">المبلغ ‏(ج)‏</th>
                            <th style="width:19%;">التاريخ</th>
                            <th style="width:9%;">م</th>
                        </tr>
                    </thead>
                    <tbody>
                        {"".join(pay_tr)}
                        <tr class="tot-row-green">
                            <td colspan="3" style="direction:rtl;">{tot_paid:,.2f} جنيه مصري</td>
                            <td colspan="2" style="text-align:left; direction:rtl; padding-right:6px;">إجمالي الواصل</td>
                        </tr>
                    </tbody>
                </table>
            </td>
        </tr></table>
    </body></html>
    """
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    page.insert_htmlbox(pymupdf.Rect(18, 16, 824, 579), html_content)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes
