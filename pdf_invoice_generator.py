# -*- coding: utf-8 -*-
import hashlib
import html
import os
from collections import defaultdict
import pymupdf


import re as _re

def _esc(val) -> str:
    if val is None:
        return ""
    s = html.escape(str(val))
    s = _re.sub(r"(\d+\s*/\s*\d+(?:\s*/\s*\d+)?)", "\u200e\\1\u200e", s)
    s = s.replace("(", "\u200f(").replace(")", ")\u200f")
    return s


def _fmt_date(val) -> str:
    s = str(val or "-").strip()
    return s.replace("-", "/")


def generate_invoice_pdf(invoice_dict, output_path):
    """
    Generates an executive A4 Landscape PDF invoice for Al-Qersh Marble & Granite
    (القرش للرخام والجرانيت) with true Right-to-Left visual column order in PyMuPDF.
    - Midnight Slate Navy (#0f2942) + Burnished Marble Gold (#c8943a) palette.
    - Preserves 100% exact accounting numbers (qty, area 3 decimals, price & totals 2 decimals).
    - Omits driver/vehicle row automatically when not provided.
    - Truck Summary groups ONLY by material name / thickness (never split by dimensions).
    """
    inv_no = str(invoice_dict.get("invoice_no") or "INV-2026")
    inv_date = _fmt_date(invoice_dict.get("invoice_date") or "-")
    client_name = str(invoice_dict.get("client_name") or "-")
    driver_name = str(invoice_dict.get("driver_name") or "").strip()
    car_no = str(invoice_dict.get("car_no") or "").strip()
    loading_place = str(invoice_dict.get("loading_place") or "").strip()
    supervisor = str(invoice_dict.get("supervisor") or "أحمد جلال").strip() or "أحمد جلال"
    general_notes = str(invoice_dict.get("notes") or "").strip()
    status = str(invoice_dict.get("status") or "").strip()
    items = invoice_dict.get("items", []) or []

    tot_qty = sum(float(it.get("qty") or 0) for it in items)
    tot_area = sum(float(it.get("area") or 0) for it in items)
    tot_amount = sum(float(it.get("total") or 0) for it in items)
    discount = float(invoice_dict.get("discount") or 0)
    net_amount = float(
        invoice_dict.get("net_amount")
        if invoice_dict.get("net_amount") is not None
        else (tot_amount - discount)
    )

    acct_type = str(invoice_dict.get("account_type") or "").strip().lower()
    is_supplier = (acct_type == "supplier") or (not acct_type and client_name.strip() == "عيسى")
    is_outside = "خارج الحساب" in status
    doc_title = "بيان توريد رخام وجرانيت" if is_supplier else "فاتورة مبيعات رخام وجرانيت"
    party_label = "المورد" if is_supplier else "العميل"
    raw_curr = str(invoice_dict.get("currency") or "").strip()
    if not raw_curr and "دينار" in general_notes:
        raw_curr = "دينار"
    if raw_curr == "دينار":
        cur_short = "دينار"
        cur_unit = "دينار"
    else:
        cur_short = "ج"
        cur_unit = "ج.م"

    # Truck summary: group ONLY by material name / thickness & free flag
    summary_groups = defaultdict(lambda: {"qty": 0.0, "area": 0.0, "price": 0.0, "total": 0.0, "is_free": False})
    for it in items:
        mat = (it.get("material_name") or "خامة").strip()
        is_free = bool(it.get("is_free", False)) or (float(it.get("price") or 0) == 0 and "فري" in (it.get("notes") or ""))
        mat_key = f"{mat} (فري)" if (is_free and "فري" not in mat) else mat
        summary_groups[mat_key]["qty"] += float(it.get("qty") or 0)
        summary_groups[mat_key]["area"] += float(it.get("area") or 0)
        summary_groups[mat_key]["is_free"] = is_free
        p = float(it.get("price") or 0)
        if p > 0:
            summary_groups[mat_key]["price"] = p
        summary_groups[mat_key]["total"] += float(it.get("total") or 0)

    # Visual L -> R columns so Arabic reader reads R -> L: الخامة | الطاولات | الأمتار | السعر | الإجمالي
    summary_rows_html = ""
    for idx_g, (mat_name, g) in enumerate(summary_groups.items()):
        g_q_str = f"{g['qty']:,.0f}" if float(g["qty"]).is_integer() else f"{g['qty']:,.2f}"
        p_str = f"{g['price']:,.2f}" if g["price"] > 0 else "0.00"
        row_bg = "#fffbeb" if g["is_free"] else ("#ffffff" if idx_g % 2 == 0 else "#f8fafc")
        summary_rows_html += f"""
        <tr style="background:{row_bg};">
            <td style="font-weight:900; color:#0f2942;">{g['total']:,.2f}</td>
            <td style="color:#475569;">{p_str}</td>
            <td style="font-weight:700;">{g['area']:,.3f}</td>
            <td style="font-weight:700;">{g_q_str}</td>
            <td style="font-weight:800; color:#0f2942; text-align:left; direction:rtl; padding-right:8px;">{_esc(mat_name)}</td>
        </tr>
        """

    tot_q_str = f"{tot_qty:,.0f}" if float(tot_qty).is_integer() else f"{tot_qty:,.2f}"
    has_driver = (
        (driver_name not in ("", "-"))
        or (car_no not in ("", "-"))
        or (loading_place not in ("", "-"))
    )

    compact_pad = "2.2px 4px" if len(items) > 12 else "3.6px 5px"
    row_font = "9px" if len(items) > 12 else "9.6px"

    css_head = f"""
    <style>
        body {{
            font-family: 'Segoe UI', Tahoma, Arial, sans-serif;
            margin: 0;
            padding: 0;
            color: #0f172a;
            line-height: 1.25;
        }}
        table {{
            border-collapse: collapse;
            width: 100%;
        }}
        .brand-banner {{
            background-color: #0f2942;
            color: #ffffff;
            border-bottom: 3px solid #c8943a;
            margin-bottom: 7px;
        }}
        .brand-banner td {{
            padding: 8px 12px;
            vertical-align: middle;
        }}
        .brand-title {{
            font-size: 15.5px;
            font-weight: 900;
            color: #ffffff;
            text-align: left;
            direction: rtl;
        }}
        .brand-sub {{
            font-size: 9.5px;
            color: #e8c47a;
            font-weight: 700;
            margin-top: 2px;
            text-align: left;
            direction: rtl;
        }}
        .inv-pill-box {{
            background-color: #193e60;
            border: 1px solid #c8943a;
            color: #ffffff;
            padding: 4px 10px;
            font-size: 10.5px;
            font-weight: 900;
            text-align: center;
            direction: rtl;
        }}
        .outside-badge-box {{
            background-color: #fef3c7;
            color: #92400e;
            border: 1px solid #d97706;
            padding: 2px 8px;
            font-size: 9px;
            font-weight: 900;
            text-align: center;
            direction: rtl;
            margin-top: 4px;
        }}
        .meta-table {{
            margin-bottom: 7px;
            border: 1px solid #cbd5e1;
            table-layout: fixed;
        }}
        .meta-table td {{
            border: 1px solid #cbd5e1;
            padding: 4px 6px;
            font-size: 9.8px;
            text-align: center;
            direction: rtl;
        }}
        .meta-lbl {{
            background-color: #f1f5f9;
            color: #334155;
            font-weight: 800;
        }}
        .meta-val {{
            background-color: #ffffff;
            color: #0f172a;
            font-weight: 800;
        }}
        .meta-client {{
            color: #0f2942;
            font-size: 12px;
            font-weight: 900;
            background-color: #fbf7ee;
        }}
        .items-table {{
            border: 1px solid #94a3b8;
            margin-bottom: 7px;
        }}
        .items-table th {{
            background-color: #163a5c;
            color: #ffffff;
            font-weight: 800;
            border: 1px solid #0f2942;
            padding: 4.5px 3px;
            text-align: center;
            font-size: 9.5px;
            direction: rtl;
        }}
        .items-table td {{
            border: 1px solid #cbd5e1;
            padding: {compact_pad};
            text-align: center;
            font-size: {row_font};
            color: #0f172a;
        }}
        .items-total-row td {{
            background-color: #e6eff8;
            border-top: 2px solid #0f2942;
            border-bottom: 2px solid #0f2942;
            border-left: 1px solid #94a3b8;
            border-right: 1px solid #94a3b8;
            padding: 5px 4px;
            font-weight: 900;
            font-size: 10.5px;
            color: #0f2942;
        }}
        .bottom-split {{
            width: 100%;
            border: none;
            margin-top: 6px;
        }}
        .bottom-split > tbody > tr > td {{
            border: none;
            vertical-align: top;
        }}
        .summary-table {{
            border: 1px solid #94a3b8;
        }}
        .sum-title {{
            background-color: #0f2942;
            color: #ffffff;
            border-bottom: 2px solid #c8943a;
            font-weight: 900;
            font-size: 10px;
            padding: 4.5px 8px;
            text-align: left;
            direction: rtl;
        }}
        .sum-sub th {{
            background-color: #eef3f8;
            color: #1e293b;
            font-weight: 800;
            border: 1px solid #cbd5e1;
            padding: 3.5px 4px;
            font-size: 9px;
            text-align: center;
            direction: rtl;
        }}
        .summary-table td {{
            border: 1px solid #cbd5e1;
            padding: 3.2px 4px;
            font-size: 9.5px;
            text-align: center;
        }}
        .sum-tot td {{
            background-color: #ecfdf5;
            border-top: 1.5px solid #047857;
            color: #065f46;
            font-weight: 900;
            font-size: 10px;
            padding: 4px 4px;
        }}
        .kpi-card {{
            border: 1.5px solid #0f2942;
        }}
        .kpi-hdr {{
            background-color: #0f2942;
            color: #ffffff;
            border-bottom: 2px solid #c8943a;
            font-weight: 900;
            font-size: 10px;
            padding: 4.5px 8px;
            text-align: center;
            direction: rtl;
        }}
        .kpi-lbl {{
            background-color: #f8fafc;
            color: #334155;
            font-weight: 800;
            font-size: 9.5px;
            padding: 4.5px 8px;
            text-align: left;
            direction: rtl;
            border-bottom: 1px solid #cbd5e1;
            width: 55%;
        }}
        .kpi-val {{
            background-color: #ffffff;
            color: #0f172a;
            font-weight: 900;
            font-size: 10.5px;
            padding: 4.5px 8px;
            text-align: center;
            direction: ltr;
            border-bottom: 1px solid #cbd5e1;
            width: 45%;
        }}
        .kpi-grand-lbl {{
            background-color: #fbf3df;
            color: #0f2942;
            font-weight: 900;
            font-size: 10.5px;
            padding: 6px 8px;
            text-align: left;
            direction: rtl;
            border-top: 1.5px solid #c8943a;
        }}
        .kpi-grand-val {{
            background-color: #fbf3df;
            color: #0f2942;
            font-weight: 900;
            font-size: 13px;
            padding: 6px 8px;
            text-align: center;
            direction: ltr;
            border-top: 1.5px solid #c8943a;
        }}
        .notes-footer {{
            margin-top: 6px;
            padding: 4.5px 10px;
            background-color: #f8fafc;
            border-right: 3px solid #c8943a;
            border-top: 1px solid #e2e8f0;
            border-bottom: 1px solid #e2e8f0;
            border-left: 1px solid #e2e8f0;
            font-size: 9.2px;
            color: #334155;
            font-weight: 700;
            text-align: left;
            direction: rtl;
        }}
    </style>
    """

    show_outside_badge = is_outside and (cur_unit != "دينار") and not bool(invoice_dict.get("hide_outside_badge"))
    outside_html = '<div class="outside-badge-box">فاتورة منفصلة • خارج الحساب</div>' if show_outside_badge else ""

    # Visual L -> R: Left cell = Invoice Pill/Date, Right cell = Brand Title (RTL)
    header_banner = f"""
    <table class="brand-banner">
        <tr>
            <td style="text-align:left; width:35%;">
                <div class="inv-pill-box">{_esc(inv_no)} &nbsp;|&nbsp; {_esc(inv_date)}</div>
                {outside_html}
            </td>
            <td style="text-align:left; direction:rtl; width:65%;">
                <div class="brand-title">القرش للرخام والجرانيت — {_esc(doc_title)}</div>
                <div class="brand-sub">بيان مقاسات وكميات معتمد • منظومة الإدارة والمحاسبة الشاملة</div>
            </td>
        </tr>
    </table>
    """

    # Visual L -> R so Arabic reads R -> L: العميل -> رقم الفاتورة -> التاريخ -> المسؤول
    if has_driver:
        meta_html = f"""
        <table class="meta-table">
            <tr>
                <td class="meta-val" style="width:13%; direction:ltr;">{_esc(inv_date)}</td>
                <td class="meta-lbl" style="width:8%;">التاريخ</td>
                <td class="meta-val" style="width:18%; color:#b91c1c;">{_esc(inv_no)}</td>
                <td class="meta-lbl" style="width:9%;">رقم الفاتورة</td>
                <td class="meta-val meta-client" colspan="3" style="width:44%;">{_esc(client_name)}</td>
                <td class="meta-lbl" style="width:8%;">{_esc(party_label)}</td>
            </tr>
            <tr>
                <td class="meta-val" style="width:13%;">{_esc(supervisor)}</td>
                <td class="meta-lbl" style="width:8%;">المسؤول</td>
                <td class="meta-val" style="width:18%;">{_esc(loading_place or "-")}</td>
                <td class="meta-lbl" style="width:9%;">التحميل</td>
                <td class="meta-val" style="width:17%;">{_esc(car_no or "-")}</td>
                <td class="meta-lbl" style="width:7%;">السيارة</td>
                <td class="meta-val" style="width:20%;">{_esc(driver_name or "-")}</td>
                <td class="meta-lbl" style="width:8%;">السائق</td>
            </tr>
        </table>
        """
    else:
        meta_html = f"""
        <table class="meta-table">
            <tr>
                <td class="meta-val" style="width:14%;">{_esc(supervisor)}</td>
                <td class="meta-lbl" style="width:8%;">المسؤول</td>
                <td class="meta-val" style="width:13%; direction:ltr;">{_esc(inv_date)}</td>
                <td class="meta-lbl" style="width:7%;">التاريخ</td>
                <td class="meta-val" style="width:18%; color:#b91c1c;">{_esc(inv_no)}</td>
                <td class="meta-lbl" style="width:9%;">رقم الفاتورة</td>
                <td class="meta-val meta-client" style="width:23%;">{_esc(client_name)}</td>
                <td class="meta-lbl" style="width:8%;">{_esc(party_label)}</td>
            </tr>
        </table>
        """

    is_sawing_m3 = bool(
        items
        and (
            ("نشر" in inv_no and "لمع" not in inv_no)
            or all(("م³" in str(it.get("material_name") or "") or "تكعيب" in str(it.get("material_name") or "")) for it in items)
        )
    )
    area_col_header = "التكعيب ‏(م³)‏" if is_sawing_m3 else "المسطح ‏(م²)‏"
    area_sum_header = "التكعيب ‏(م³)‏" if is_sawing_m3 else "الأمتار ‏(م²)‏"
    area_kpi_label = "إجمالي التكعيب ‏(نشر)‏:" if is_sawing_m3 else "إجمالي المسطح:"
    area_unit_str = "m³" if is_sawing_m3 else "m²"

    # Visual L -> R columns so Arabic reads R -> L:
    # رقم الطرد (R) -> كود/بلوك -> نوع الخامة -> العدد -> الطول -> العرض -> المسطح -> السعر -> الإجمالي -> ملاحظات (L)
    table_header = f"""
    <thead>
        <tr>
            <th style="width:9%;">ملاحظات</th>
            <th style="width:12%;">الإجمالي ‏({cur_short})‏</th>
            <th style="width:9%;">السعر ‏({cur_short})‏</th>
            <th style="width:11%;">{area_col_header}</th>
            <th style="width:7%;">العرض</th>
            <th style="width:7%;">الطول</th>
            <th style="width:7%;">العدد</th>
            <th style="width:23%;">نوع الخامة والصنف</th>
            <th style="width:8%;">كود / بلوك</th>
            <th style="width:7%;">رقم الطرد</th>
        </tr>
    </thead>
    """

    def render_row(it, idx_r):
        pkg = it.get("package_no") or "-"
        blk = it.get("block_no") or "-"
        mat = it.get("material_name") or ""
        q = float(it.get("qty") or 0)
        l = float(it.get("length") or 0)
        w = float(it.get("width") or 0)
        ar = float(it.get("area") or 0)
        p = float(it.get("price") or 0)
        tot = float(it.get("total") or 0)
        is_free = bool(it.get("is_free", False))
        note_str = it.get("notes") or ("فري" if is_free else "-")
        q_str = "—" if q <= 0 else (f"{q:,.0f}" if q.is_integer() else f"{q:,.2f}")
        l_str = "—" if l <= 0 else f"{l:.2f}"
        w_str = "—" if w <= 0 else f"{w:.2f}"
        ar_str = f"{ar:,.4f}" if is_sawing_m3 else f"{ar:,.3f}"
        bg = "#fffbeb" if is_free else ("#ffffff" if idx_r % 2 == 0 else "#f8fafc")

        return f"""
        <tr style="background-color:{bg};">
            <td style="font-size:8.5px; color:#64748b; direction:rtl;">{_esc(note_str)}</td>
            <td style="font-weight:900; color:#0f2942;">{tot:,.2f}</td>
            <td>{p:,.2f}</td>
            <td style="font-weight:800; color:#1e3a5f;">{ar_str}</td>
            <td>{w_str}</td>
            <td>{l_str}</td>
            <td style="font-weight:800;">{q_str}</td>
            <td style="font-weight:800; color:#0f2942; text-align:left; direction:rtl; padding-right:7px;">{_esc(mat)}</td>
            <td style="color:#475569;">{_esc(blk)}</td>
            <td style="color:#475569;">{_esc(pkg)}</td>
        </tr>
        """

    discount_row = ""
    if discount > 0:
        discount_row = f"""
        <tr>
            <td class="kpi-val" style="color:#047857;">- {discount:,.2f} {cur_unit}</td>
            <td class="kpi-lbl">الخصم الممنوح:</td>
        </tr>
        """

    # Visual L -> R: Left = خلاصة الفاتورة, Right = ملخص الجرار والأصناف
    bottom_summary_html = f"""
    <table class="bottom-split">
        <tr>
            <td style="width:37%; padding-right:10px;">
                <table class="kpi-card">
                    <tr><th colspan="2" class="kpi-hdr">خلاصة الفاتورة المعتمدة</th></tr>
                    <tr>
                        <td class="kpi-val">{tot_q_str}</td>
                        <td class="kpi-lbl">إجمالي العدد ‏(طاولة / قطعة)‏:</td>
                    </tr>
                    <tr>
                        <td class="kpi-val">{tot_area:,.3f} {area_unit_str}</td>
                        <td class="kpi-lbl">{area_kpi_label}</td>
                    </tr>
                    {discount_row}
                    <tr>
                        <td class="kpi-grand-val">{net_amount:,.2f} {cur_unit}</td>
                        <td class="kpi-grand-lbl">صافي الإجمالي المستحق:</td>
                    </tr>
                </table>
            </td>
            <td style="width:63%;">
                <table class="summary-table">
                    <thead>
                        <tr><th colspan="5" class="sum-title">ملخص الجرار والأصناف ‏(مجمع حسب الخامة)‏</th></tr>
                        <tr class="sum-sub">
                            <th style="width:21%;">الإجمالي ‏({cur_short})‏</th>
                            <th style="width:15%;">السعر</th>
                            <th style="width:18%;">{area_sum_header}</th>
                            <th style="width:14%;">الطاولات</th>
                            <th style="width:32%;">الخامة والبيان</th>
                        </tr>
                    </thead>
                    <tbody>
                        {summary_rows_html}
                        <tr class="sum-tot">
                            <td>{net_amount:,.2f}</td>
                            <td>—</td>
                            <td>{tot_area:,.3f}</td>
                            <td>{tot_q_str}</td>
                            <td style="text-align:left; direction:rtl; padding-right:8px;">الإجمالي الكلي</td>
                        </tr>
                    </tbody>
                </table>
            </td>
        </tr>
    </table>
    """

    ver_raw = f"{inv_no}|{inv_date}|{client_name}|{net_amount:.2f}|{tot_area:.3f}"
    ver_hash = hashlib.sha256(ver_raw.encode("utf-8")).hexdigest()[:10].upper()
    ver_bars = "".join(
        f'<span style="display:inline-block; width:{"2px" if int(ch, 16) % 2 else "1px"}; height:11px; background:#0f2942; margin-right:1px;"></span>'
        for ch in ver_hash * 2
    )
    verify_code_html = f'''
    <div style="margin-top:5px; padding:3px 8px; border-top:1px dashed #cbd5e1; font-size:8px; color:#64748b; text-align:left; direction:rtl;">
        كود التحقق الرقمي للفاتورة: <strong style="color:#0f2942; direction:ltr;">ALQ-{ver_hash}</strong> &nbsp;|&nbsp; القرش للرخام والجرانيت ‏(بيان معتمد إلكترونياً)‏
    </div>
    '''
    notes_html = ""
    if general_notes and general_notes not in ("-", "حساب الحاج صلاح جديد"):
        notes_html = f'<div class="notes-footer">ملاحظات: {_esc(general_notes)}</div>'
    notes_html = notes_html + verify_code_html

    total_row_html = f"""
    <tr class="items-total-row">
        <td>{cur_unit}</td>
        <td style="font-size:11.5px;">{net_amount:,.2f}</td>
        <td>—</td>
        <td>{tot_area:,.3f}</td>
        <td colspan="2">—</td>
        <td>{tot_q_str}</td>
        <td colspan="3" style="text-align:left; direction:rtl; padding-right:8px;">إجمالي الفاتورة ({len(items)} بنود)</td>
    </tr>
    """

    doc = pymupdf.open()
    rect = pymupdf.Rect(18, 16, 824, 579)

    if len(items) <= 16:
        rows_str = "".join(render_row(it, i) for i, it in enumerate(items))
        page_html = f"""
        <!DOCTYPE html><html lang="ar"><head><meta charset="utf-8">{css_head}</head><body>
        {header_banner}
        {meta_html}
        <table class="items-table">
            {table_header}
            <tbody>
                {rows_str}
                {total_row_html}
            </tbody>
        </table>
        {bottom_summary_html}
        {notes_html}
        </body></html>
        """
        page = doc.new_page(width=842, height=595)
        page.insert_htmlbox(rect, page_html)
    else:
        chunks = [items[:18]]
        rem = items[18:]
        while rem:
            chunks.append(rem[:21])
            rem = rem[21:]

        total_pages = len(chunks)
        for p_idx, chunk in enumerate(chunks, 1):
            is_first = p_idx == 1
            is_last = p_idx == total_pages
            rows_str = "".join(render_row(it, i) for i, it in enumerate(chunk))

            if is_first:
                header_part = header_banner + meta_html
            else:
                header_part = f"""
                <table class="brand-banner">
                    <tr>
                        <td style="text-align:left; font-size:10px; color:#e8c47a; font-weight:800;">
                            صفحة {p_idx} من {total_pages}
                        </td>
                        <td style="text-align:left; direction:rtl; font-weight:900; font-size:12px;">
                            القرش للرخام والجرانيت — {_esc(inv_no)} ({_esc(client_name)}) • استكمال البنود
                        </td>
                    </tr>
                </table>
                """

            if is_last:
                bottom_part = f"""
                {total_row_html}
                </tbody></table>
                {bottom_summary_html}
                {notes_html}
                """
            else:
                bottom_part = f"""
                </tbody></table>
                <div style="text-align:center; direction:rtl; font-size:9.5px; font-weight:800; color:#475569; margin-top:6px;">
                    يتبع باقي البنود في الصفحة التالية ({p_idx + 1} من {total_pages})
                </div>
                """

            page_html = f"""
            <!DOCTYPE html><html lang="ar"><head><meta charset="utf-8">{css_head}</head><body>
            {header_part}
            <table class="items-table">
                {table_header}
                <tbody>
                    {rows_str}
                    {bottom_part}
            </body></html>
            """
            page = doc.new_page(width=842, height=595)
            page.insert_htmlbox(rect, page_html)

    if output_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path)
    doc.close()
    return output_path
