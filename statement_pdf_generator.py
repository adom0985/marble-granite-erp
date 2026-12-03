# -*- coding: utf-8 -*-
import html
import os
import sqlite3
from datetime import datetime
import pymupdf

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "marble_erp.db")


def _esc(val) -> str:
    if val is None:
        return ""
    return html.escape(str(val))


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
        SELECT invoice_no, invoice_date, net_amount
        FROM invoices
        WHERE client_name = ? AND status = 'خارج الحساب'
        ORDER BY invoice_date ASC, id ASC
    """, (client_name,)).fetchall()

    pay_rows = c.execute("""
        SELECT id, payment_date, amount_egp, payment_method, notes
        FROM client_payments
        WHERE client_name = ?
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
            <td style="width:24%; font-weight:900; color:#047857; direction:ltr;">{p_amt:,.2f} ج</td>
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
        outside_note_html = f"""
        <div class="outside-footnote">
            ملاحظة للتوضيح: توجد ({len(outside_rows)}) فاتورة منفصلة خارج الحساب ({_esc(out_names)}) مسجلة بشكل مستقل وغير مضافة على هذا الرصيد.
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
            direction: ltr;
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
                    <div class="kpi-box-val" style="color:#b91c1c;">{net_remaining:,.2f} ج</div>
                </td>
                <td class="kpi-box kpi-box-credit">
                    <div class="kpi-box-lbl">إجمالي المبالغ المسددة / الواصل ({len(pay_rows)} دفعات)</div>
                    <div class="kpi-box-val" style="color:#047857;">{total_paid_amt:,.2f} ج</div>
                </td>
                <td class="kpi-box kpi-box-debit">
                    <div class="kpi-box-lbl">{_esc(debit_label)} ({inv_count} فواتير)</div>
                    <div class="kpi-box-val" style="color:#0f2942;">{total_invoices_amt:,.2f} ج</div>
                </td>
            </tr>
        </table>

        <table class="data-table">
            <thead>
                <tr>
                    <th colspan="7" class="sec-hdr-navy">
                        سجل الفواتير المعتمدة الصادرة ({inv_count} فواتير)
                    </th>
                </tr>
                <tr>
                    <th class="col-th">ملاحظات وبيان الصنف</th>
                    <th class="col-th">المبلغ المستحق (ج)</th>
                    <th class="col-th">المسطح (م²)</th>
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
                            <td class="sum-val">{total_invoices_amt:,.2f} ج</td>
                            <td class="sum-lbl">{_esc(debit_label)} ({inv_count}):</td>
                        </tr>
                        <tr>
                            <td class="sum-val" style="color:#047857;">{total_paid_amt:,.2f} ج</td>
                            <td class="sum-lbl">إجمالي المبالغ المسددة (الواصل):</td>
                        </tr>
                        <tr>
                            <td class="sum-final-val">{net_remaining:,.2f} ج</td>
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
                                    سجل الدفعات النقدية المسددة (الواصل) — ({len(pay_rows)} دفعات)
                                </th>
                            </tr>
                            <tr>
                                <th class="col-th">ملاحظات الدفعة</th>
                                <th class="col-th">طريقة السداد</th>
                                <th class="col-th">المبلغ (ج)</th>
                                <th class="col-th">التاريخ</th>
                                <th class="col-th">م</th>
                            </tr>
                        </thead>
                        <tbody>
                            {pay_rows_html}
                            <tr class="tot-row-green">
                                <td colspan="3" style="text-align:left; direction:rtl; padding-right:10px; font-size:11px;">{total_paid_amt:,.2f} جنيه مصري</td>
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
