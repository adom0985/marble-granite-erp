# -*- coding: utf-8 -*-
"""
Al-Qersh Marble & Granite ERP v3.0 — Modular Enterprise Capabilities
Covers (without tax/e-invoicing):
  1. Audit Trail, RBAC Users Management & Backup/Restore (JSON + SQLite download)
  2. Block-to-Client Inventory, Yield Analytics & Broken/Excluded Slab Wastage Tracking
  3. Per-Client Custom Price Lists (auto-applied on new invoices)
  4. Accounting Hub: AR Aging, Double-Entry Trial Balance & P&L, Supplier Reconciliation,
     Multi-Currency Summary, Monthly Period Closing & Owner Daily Digest
  5. Arabic AI Financial Assistant (live DB query engine), Smart Anomaly Detector,
     and Computer-vs-Handwritten Measurement Comparator with Natural Rate Suggestion
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import urllib.parse
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from auth import extract_token_from_request, verify_auth_token
from database import DB_PATH, DB_VERSION, get_connection

router = APIRouter(tags=["ERP v3"])

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫،", "01234567890123456789.,")


def _norm_ar(text: str) -> str:
    if not text:
        return ""
    t = str(text).translate(ARABIC_DIGITS).strip().lower()
    t = re.sub(r"[أإآ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", t)


def hash_password(password: str, salt: Optional[str] = None) -> str:
    s = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s.encode("utf-8"), 120_000).hex()
    return f"pbkdf2_sha256${s}${dk}"


def verify_password(password: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return hmac.compare_digest(password or "", stored or "")
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    expected = hash_password(password, salt=parts[1])
    return hmac.compare_digest(expected, stored)


def get_actor(request: Optional[Request] = None) -> Dict[str, str]:
    if request is None:
        return {"username": "system", "role": "admin"}
    tok = extract_token_from_request(request)
    payload = verify_auth_token(tok) if tok else None
    if not payload:
        return {"username": "admin", "role": "admin"}
    return {
        "username": str(payload.get("sub") or "admin"),
        "role": str(payload.get("role") or "admin"),
    }


def require_role(request: Request, allowed: tuple = ("admin", "accountant")) -> Dict[str, str]:
    actor = get_actor(request)
    if actor["role"] not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"صلاحية غير كافية ({actor['role']}) — هذه العملية تتطلب صلاحية: {', '.join(allowed)}",
        )
    return actor


def log_audit(
    action: str,
    entity_type: str,
    entity_id: Any = "",
    summary: str = "",
    details: Optional[Dict[str, Any]] = None,
    username: str = "admin",
    role: str = "admin",
    conn: Optional[sqlite3.Connection] = None,
) -> None:
    close_after = False
    if conn is None:
        conn = get_connection()
        close_after = True
    try:
        conn.execute(
            """
            INSERT INTO audit_logs (username, role, action, entity_type, entity_id, summary, details_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                username,
                role,
                action,
                entity_type,
                str(entity_id or ""),
                summary,
                json.dumps(details or {}, ensure_ascii=False),
            ),
        )
        if close_after:
            conn.commit()
    finally:
        if close_after:
            conn.close()


def is_date_locked(date_str: str, conn: Optional[sqlite3.Connection] = None) -> bool:
    if not date_str or len(str(date_str)) < 7:
        return False
    ym = str(date_str).replace("/", "-")[:7]
    close_after = False
    if conn is None:
        conn = get_connection()
        close_after = True
    try:
        row = conn.execute(
            "SELECT is_locked FROM accounting_periods WHERE period_ym = ?",
            (ym,),
        ).fetchone()
        return bool(row and row["is_locked"])
    finally:
        if close_after:
            conn.close()


def assert_period_open(date_str: str, conn: Optional[sqlite3.Connection] = None) -> None:
    if is_date_locked(date_str, conn=conn):
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        ym = str(date_str).replace("/", "-")[:7]
        raise HTTPException(
            status_code=423,
            detail=f"الفترة المحاسبية ({ym}) مقفولة — افتح الفترة أولاً من تبويب المحاسبة لإجراء التعديل.",
        )


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------
class UserCreateModel(BaseModel):
    username: str
    password: str
    full_name: Optional[str] = ""
    role: str = "accountant"  # admin | accountant | viewer


class BlockUpsertModel(BaseModel):
    block_code: str
    material_name: str
    thickness_cm: Optional[float] = 1.8
    supplier_name: Optional[str] = ""
    purchase_date: Optional[str] = ""
    cost_egp: Optional[float] = 0.0
    gross_area_m2: Optional[float] = 0.0
    status: Optional[str] = "نشط"
    notes: Optional[str] = ""


class WastageCreateModel(BaseModel):
    block_code: Optional[str] = "-"
    material_name: str
    length: float
    width: float
    qty: float = 1.0
    reason: Optional[str] = "كسر / مستبعد"
    record_date: Optional[str] = ""
    notes: Optional[str] = ""


class PriceListUpsertModel(BaseModel):
    client_name: str
    material_name: str
    custom_price: float
    currency: Optional[str] = "EGP"


class PeriodToggleModel(BaseModel):
    period_ym: str
    lock: bool = True
    notes: Optional[str] = ""


class AssistantQueryModel(BaseModel):
    question: str


class MeasurementCompareModel(BaseModel):
    computer_text: str
    handwritten_text: str
    width_m: float = 0.80
    price_per_m2: float = 360.0
    material_name: Optional[str] = "رويال 1.8سم"


class BackupRestoreModel(BaseModel):
    snapshot: Dict[str, Any]
    confirm: bool = False


# ===========================================================================
# 1. AUDIT TRAIL, RBAC USERS & BACKUP / RESTORE
# ===========================================================================
@router.get("/api/audit-logs")
def get_audit_logs(limit: int = 80):
    limit = max(1, min(limit, 500))
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@router.get("/api/users")
def list_users():
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, username, full_name, role, is_active, created_at FROM erp_users ORDER BY id ASC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@router.post("/api/users")
def create_user(data: UserCreateModel, request: Request):
    actor = require_role(request, ("admin",))
    uname = (data.username or "").strip().lower()
    if len(uname) < 3 or len(data.password or "") < 4:
        raise HTTPException(status_code=400, detail="اسم المستخدم لا يقل عن 3 أحرف وكلمة المرور عن 4 أحرف")
    if data.role not in ("admin", "accountant", "viewer"):
        raise HTTPException(status_code=400, detail="الدور غير صالح (admin / accountant / viewer)")

    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO erp_users (username, password_hash, full_name, role, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (uname, hash_password(data.password), (data.full_name or uname).strip(), data.role),
        )
        log_audit("create", "user", uname, f"إنشاء مستخدم جديد ({uname} - {data.role})", username=actor["username"], role=actor["role"], conn=conn)
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="اسم المستخدم مسجّل بالفعل")
    conn.close()
    return {"status": "success", "username": uname, "role": data.role}


@router.delete("/api/users/{user_id}")
def delete_user(user_id: int, request: Request):
    actor = require_role(request, ("admin",))
    conn = get_connection()
    row = conn.execute("SELECT username FROM erp_users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")
    if row["username"] in ("admin", "adom0985"):
        conn.close()
        raise HTTPException(status_code=400, detail="لا يمكن حذف حساب المدير الرئيسي")
    conn.execute("DELETE FROM erp_users WHERE id = ?", (user_id,))
    log_audit("delete", "user", user_id, f"حذف المستخدم {row['username']}", username=actor["username"], role=actor["role"], conn=conn)
    conn.commit()
    conn.close()
    return {"status": "success"}


@router.get("/api/system/persistence-status")
def get_persistence_status():
    has_pg_url = bool((os.environ.get("DATABASE_URL") or "").strip())
    is_vercel = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    db_size = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
    return {
        "db_engine": "postgres_ready" if has_pg_url else "sqlite",
        "db_version": DB_VERSION,
        "db_size_kb": round(db_size / 1024, 1),
        "is_vercel": is_vercel,
        "ephemeral_warning": is_vercel and not has_pg_url,
        "postgres_configured": has_pg_url,
        "backup_hint": "يمكنك تحميل نسخة احتياطية كاملة (JSON أو SQLite) بضغطة واحدة في أي وقت، أو ربط DATABASE_URL (Neon/Supabase) للتخزين السحابي الدائم.",
    }


@router.get("/api/backup/export-json")
def export_backup_json(request: Request):
    actor = get_actor(request)
    conn = get_connection()
    tables = [
        "clients", "invoices", "invoice_items", "client_payments",
        "materials", "factory_accounts", "partner_expenses", "partner_collections",
        "blocks_inventory", "slab_wastage", "client_price_lists", "accounting_periods",
    ]
    payload: Dict[str, Any] = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "db_version": DB_VERSION,
        "tables": {},
    }
    for tbl in tables:
        try:
            payload["tables"][tbl] = [dict(r) for r in conn.execute(f'SELECT * FROM "{tbl}"').fetchall()]
        except sqlite3.OperationalError:
            payload["tables"][tbl] = []
    log_audit("export", "backup", "json", "تصدير نسخة احتياطية JSON كاملة", username=actor["username"], role=actor["role"], conn=conn)
    conn.commit()
    conn.close()

    content = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fname = f"AlQersh_ERP_Backup_{datetime.now().strftime('%Y-%m-%d')}.json"
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=\"{fname}\""},
    )


@router.get("/api/backup/export-db")
def export_backup_db(request: Request):
    actor = get_actor(request)
    if not os.path.exists(DB_PATH):
        raise HTTPException(status_code=404, detail="ملف قاعدة البيانات غير موجود")
    log_audit("export", "backup", "sqlite", "تحميل نسخة احتياطية SQLite (.db)", username=actor["username"], role=actor["role"])
    with open(DB_PATH, "rb") as f:
        data = f.read()
    fname = f"marble_erp_backup_{datetime.now().strftime('%Y-%m-%d')}.db"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename=\"{fname}\""},
    )


@router.post("/api/backup/restore-json")
def restore_backup_json(body: BackupRestoreModel, request: Request):
    actor = require_role(request, ("admin",))
    if not body.confirm:
        raise HTTPException(status_code=400, detail="يجب تأكيد الاستعادة (confirm=true)")
    snap_tables = body.snapshot.get("tables") if isinstance(body.snapshot, dict) else None
    if not isinstance(snap_tables, dict) or "invoices" not in snap_tables:
        raise HTTPException(status_code=400, detail="ملف النسخة الاحتياطية غير صالح")

    allowed = [
        "clients", "invoices", "invoice_items", "client_payments",
        "materials", "factory_accounts", "partner_expenses", "partner_collections",
        "blocks_inventory", "slab_wastage", "client_price_lists", "accounting_periods",
    ]
    conn = get_connection()
    restored_counts = {}
    try:
        for tbl in allowed:
            rows = snap_tables.get(tbl)
            if not isinstance(rows, list):
                continue
            valid_cols = {r["name"] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
            conn.execute(f'DELETE FROM "{tbl}"')
            inserted = 0
            for row in rows:
                if not isinstance(row, dict):
                    continue
                cols = [k for k in row.keys() if k in valid_cols]
                if not cols:
                    continue
                q_cols = ", ".join(f'"{c}"' for c in cols)
                q_marks = ", ".join("?" for _ in cols)
                conn.execute(
                    f'INSERT INTO "{tbl}" ({q_cols}) VALUES ({q_marks})',
                    [row[c] for c in cols],
                )
                inserted += 1
            restored_counts[tbl] = inserted
        log_audit("restore", "backup", "json", "استعادة نسخة احتياطية JSON", restored_counts, username=actor["username"], role=actor["role"], conn=conn)
        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.close()
        raise HTTPException(status_code=500, detail=f"فشل استعادة النسخة: {e}")
    conn.close()
    return {"status": "success", "restored": restored_counts}


# ===========================================================================
# 2. BLOCK-TO-CLIENT INVENTORY, YIELD ANALYTICS & WASTAGE
# ===========================================================================
def _seed_blocks_from_invoice_items(conn: sqlite3.Connection) -> None:
    """Auto-populates blocks_inventory from real block_no entries in invoice_items (idempotent)."""
    rows = conn.execute(
        """
        SELECT DISTINCT TRIM(block_no) AS blk, material_name
        FROM invoice_items
        WHERE block_no IS NOT NULL AND TRIM(block_no) NOT IN ('', '-')
        """
    ).fetchall()
    for r in rows:
        blk = r["blk"]
        mat = r["material_name"] or "خامة"
        m_th = re.search(r"(\d+(?:\.\d+)?)\s*(?:سم|cm)", mat)
        th = float(m_th.group(1)) if m_th else 1.8
        conn.execute(
            """
            INSERT OR IGNORE INTO blocks_inventory
            (block_code, material_name, thickness_cm, supplier_name, status, notes)
            VALUES (?, ?, ?, '', 'نشط', 'مستورد تلقائياً من الفواتير')
            """,
            (blk, mat, th),
        )


@router.get("/api/inventory/blocks")
def get_blocks_inventory():
    conn = get_connection()
    _seed_blocks_from_invoice_items(conn)
    conn.commit()

    blocks = [dict(r) for r in conn.execute("SELECT * FROM blocks_inventory ORDER BY id DESC").fetchall()]

    # Aggregate sold slabs, area, revenue & clients per block_code
    sold_rows = conn.execute(
        """
        SELECT
            TRIM(ii.block_no) AS block_code,
            SUM(ii.qty) AS sold_slabs,
            ROUND(SUM(ii.area), 3) AS sold_area,
            ROUND(SUM(ii.total), 2) AS sold_revenue,
            GROUP_CONCAT(DISTINCT i.client_name) AS clients
        FROM invoice_items ii
        JOIN invoices i ON i.id = ii.invoice_id
        WHERE ii.block_no IS NOT NULL AND TRIM(ii.block_no) NOT IN ('', '-')
          AND COALESCE(i.status, '') != 'متقفلة (أرشيف قديم)'
        GROUP BY TRIM(ii.block_no)
        """
    ).fetchall()
    sold_map = {r["block_code"]: dict(r) for r in sold_rows}

    waste_rows = conn.execute(
        """
        SELECT
            TRIM(block_code) AS block_code,
            SUM(qty) AS waste_slabs,
            ROUND(SUM(area), 3) AS waste_area
        FROM slab_wastage
        WHERE block_code IS NOT NULL AND TRIM(block_code) NOT IN ('', '-')
        GROUP BY TRIM(block_code)
        """
    ).fetchall()
    waste_map = {r["block_code"]: dict(r) for r in waste_rows}

    # Material-level summary across ALL invoices for stock & sales overview
    mat_rows = conn.execute(
        """
        SELECT
            ii.material_name,
            COUNT(DISTINCT ii.invoice_id) AS invoices_cnt,
            SUM(ii.qty) AS total_slabs,
            ROUND(SUM(ii.area), 3) AS total_area,
            ROUND(SUM(ii.total), 2) AS total_revenue,
            ROUND(AVG(NULLIF(ii.price, 0)), 2) AS avg_price
        FROM invoice_items ii
        JOIN invoices i ON i.id = ii.invoice_id
        WHERE COALESCE(i.status, '') != 'متقفلة (أرشيف قديم)'
        GROUP BY ii.material_name
        ORDER BY total_revenue DESC
        """
    ).fetchall()

    conn.close()

    enriched = []
    for b in blocks:
        s = sold_map.get(b["block_code"], {})
        w = waste_map.get(b["block_code"], {})
        sold_area = float(s.get("sold_area") or 0)
        waste_area = float(w.get("waste_area") or 0)
        gross = float(b.get("gross_area_m2") or 0)
        cost = float(b.get("cost_egp") or 0)
        revenue = float(s.get("sold_revenue") or 0)
        remaining_area = round(max(0.0, gross - sold_area - waste_area), 3) if gross > 0 else 0.0
        yield_pct = round((sold_area / (sold_area + waste_area)) * 100, 1) if (sold_area + waste_area) > 0 else (100.0 if sold_area > 0 else 0.0)
        cost_per_m2 = round(cost / sold_area, 2) if (cost > 0 and sold_area > 0) else 0.0
        profit = round(revenue - cost, 2) if cost > 0 else 0.0

        b.update({
            "sold_slabs": float(s.get("sold_slabs") or 0),
            "sold_area": sold_area,
            "sold_revenue": revenue,
            "clients": s.get("clients") or "-",
            "waste_slabs": float(w.get("waste_slabs") or 0),
            "waste_area": waste_area,
            "remaining_area": remaining_area,
            "yield_pct": yield_pct,
            "cost_per_m2": cost_per_m2,
            "est_profit": profit,
            "low_stock": bool(gross > 0 and remaining_area < (gross * 0.15)),
        })
        enriched.append(b)

    return {
        "blocks": enriched,
        "materials_summary": [dict(r) for r in mat_rows],
        "totals": {
            "blocks_count": len(enriched),
            "sold_area": round(sum(b["sold_area"] for b in enriched), 3),
            "waste_area": round(sum(b["waste_area"] for b in enriched), 3),
            "low_stock_count": sum(1 for b in enriched if b["low_stock"]),
        },
    }


@router.post("/api/inventory/blocks")
def upsert_block(data: BlockUpsertModel, request: Request):
    actor = require_role(request, ("admin", "accountant"))
    code = (data.block_code or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="كود البلوك مطلوب")
    conn = get_connection()
    existing = conn.execute("SELECT id FROM blocks_inventory WHERE block_code = ?", (code,)).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE blocks_inventory
            SET material_name=?, thickness_cm=?, supplier_name=?, purchase_date=?,
                cost_egp=?, gross_area_m2=?, status=?, notes=?
            WHERE block_code=?
            """,
            (
                data.material_name.strip(), data.thickness_cm or 1.8, (data.supplier_name or "").strip(),
                (data.purchase_date or "").strip(), float(data.cost_egp or 0), float(data.gross_area_m2 or 0),
                (data.status or "نشط").strip(), (data.notes or "").strip(), code,
            ),
        )
        action = "update"
    else:
        conn.execute(
            """
            INSERT INTO blocks_inventory
            (block_code, material_name, thickness_cm, supplier_name, purchase_date, cost_egp, gross_area_m2, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code, data.material_name.strip(), data.thickness_cm or 1.8, (data.supplier_name or "").strip(),
                (data.purchase_date or datetime.now().strftime("%Y-%m-%d")).strip(),
                float(data.cost_egp or 0), float(data.gross_area_m2 or 0),
                (data.status or "نشط").strip(), (data.notes or "").strip(),
            ),
        )
        action = "create"
    log_audit(action, "block", code, f"{'تحديث' if action == 'update' else 'إضافة'} بلوك {code} ({data.material_name})", username=actor["username"], role=actor["role"], conn=conn)
    conn.commit()
    conn.close()
    return {"status": "success", "block_code": code}


@router.get("/api/inventory/wastage")
def list_wastage():
    conn = get_connection()
    rows = conn.execute("SELECT * FROM slab_wastage ORDER BY id DESC").fetchall()
    conn.close()
    items = [dict(r) for r in rows]
    return {
        "items": items,
        "total_slabs": round(sum(float(i["qty"] or 0) for i in items), 2),
        "total_area": round(sum(float(i["area"] or 0) for i in items), 3),
    }


@router.post("/api/inventory/wastage")
def add_wastage(data: WastageCreateModel, request: Request):
    actor = require_role(request, ("admin", "accountant"))
    area = round(float(data.qty) * float(data.length) * float(data.width), 3)
    rec_date = (data.record_date or datetime.now().strftime("%Y-%m-%d")).strip()
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO slab_wastage (block_code, material_name, length, width, qty, area, reason, record_date, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (data.block_code or "-").strip(), data.material_name.strip(),
            float(data.length), float(data.width), float(data.qty), area,
            (data.reason or "كسر / مستبعد").strip(), rec_date, (data.notes or "").strip(),
        ),
    )
    wid = c.lastrowid
    log_audit("create", "wastage", wid, f"تسجيل شريحة مستبعدة/مكسورة ({data.material_name} {data.length}×{data.width} = {area} م²)", username=actor["username"], role=actor["role"], conn=conn)
    conn.commit()
    conn.close()
    return {"status": "success", "id": wid, "area": area}


@router.delete("/api/inventory/wastage/{waste_id}")
def delete_wastage(waste_id: int, request: Request):
    actor = require_role(request, ("admin", "accountant"))
    conn = get_connection()
    conn.execute("DELETE FROM slab_wastage WHERE id = ?", (waste_id,))
    log_audit("delete", "wastage", waste_id, f"حذف سجل كسر/استبعاد #{waste_id}", username=actor["username"], role=actor["role"], conn=conn)
    conn.commit()
    conn.close()
    return {"status": "success"}


# ===========================================================================
# 3. PER-CLIENT CUSTOM PRICE LISTS
# ===========================================================================
@router.get("/api/price-lists")
def list_price_lists(client_name: Optional[str] = None):
    conn = get_connection()
    if client_name:
        rows = conn.execute(
            "SELECT * FROM client_price_lists WHERE client_name = ? ORDER BY material_name ASC",
            (client_name.strip(),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM client_price_lists ORDER BY client_name ASC, material_name ASC"
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@router.post("/api/price-lists")
def upsert_price_list(data: PriceListUpsertModel, request: Request):
    actor = require_role(request, ("admin", "accountant"))
    cl = (data.client_name or "").strip()
    mat = (data.material_name or "").strip()
    if not cl or not mat or data.custom_price <= 0:
        raise HTTPException(status_code=400, detail="أدخل اسم العميل والخامة والسعر بشكل صحيح")
    conn = get_connection()
    conn.execute(
        """
        INSERT INTO client_price_lists (client_name, material_name, custom_price, currency, updated_at)
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(client_name, material_name) DO UPDATE SET
            custom_price = excluded.custom_price,
            currency = excluded.currency,
            updated_at = CURRENT_TIMESTAMP
        """,
        (cl, mat, float(data.custom_price), (data.currency or "EGP").strip()),
    )
    log_audit("upsert", "price_list", f"{cl}:{mat}", f"تعيين سعر خاص لـ {cl} — {mat}: {data.custom_price} {data.currency}", username=actor["username"], role=actor["role"], conn=conn)
    conn.commit()
    conn.close()
    return {"status": "success"}


@router.delete("/api/price-lists/{item_id}")
def delete_price_list(item_id: int, request: Request):
    actor = require_role(request, ("admin", "accountant"))
    conn = get_connection()
    conn.execute("DELETE FROM client_price_lists WHERE id = ?", (item_id,))
    log_audit("delete", "price_list", item_id, f"حذف سعر خاص #{item_id}", username=actor["username"], role=actor["role"], conn=conn)
    conn.commit()
    conn.close()
    return {"status": "success"}


# ===========================================================================
# 4. ACCOUNTING HUB: AGING, P&L, TRIAL BALANCE, PERIOD LOCKS & OWNER DIGEST
# ===========================================================================
@router.get("/api/accounting/aging")
def get_aging_receivables():
    conn = get_connection()
    today = datetime.now().date()

    clients = conn.execute(
        "SELECT name, phone, COALESCE(account_type, 'client') AS account_type FROM clients WHERE COALESCE(account_type, 'client') = 'client'"
    ).fetchall()

    results = []
    buckets_tot = {"0_15": 0.0, "16_30": 0.0, "31_60": 0.0, "over_60": 0.0}

    for cl in clients:
        name = cl["name"]
        invs = conn.execute(
            """
            SELECT invoice_no, invoice_date, net_amount, COALESCE(currency, 'EGP') AS currency
            FROM invoices
            WHERE client_name = ?
              AND (status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))
            ORDER BY invoice_date ASC, id ASC
            """,
            (name,),
        ).fetchall()
        paid_row = conn.execute(
            """
            SELECT COALESCE(SUM(amount_egp), 0) AS paid, MAX(payment_date) AS last_pay
            FROM client_payments
            WHERE client_name = ? AND COALESCE(is_outside, 0) = 0
            """,
            (name,),
        ).fetchone()

        total_inv = round(sum(float(i["net_amount"] or 0) for i in invs), 2)
        total_paid = round(float(paid_row["paid"] or 0), 2)
        rem = round(total_inv - total_paid, 2)
        if rem <= 0.01:
            continue

        # FIFO allocation of payments against oldest invoices to compute exact overdue days
        pay_left = total_paid
        c_buckets = {"0_15": 0.0, "16_30": 0.0, "31_60": 0.0, "over_60": 0.0}
        oldest_unpaid_days = 0

        for inv in invs:
            amt = float(inv["net_amount"] or 0)
            if pay_left >= amt:
                pay_left -= amt
                continue
            unpaid = amt - pay_left
            pay_left = 0.0
            try:
                dt = datetime.strptime(str(inv["invoice_date"])[:10], "%Y-%m-%d").date()
                age = max(0, (today - dt).days)
            except Exception:
                age = 0
            oldest_unpaid_days = max(oldest_unpaid_days, age)
            if age <= 15:
                c_buckets["0_15"] += unpaid
            elif age <= 30:
                c_buckets["16_30"] += unpaid
            elif age <= 60:
                c_buckets["31_60"] += unpaid
            else:
                c_buckets["over_60"] += unpaid

        for k in buckets_tot:
            c_buckets[k] = round(c_buckets[k], 2)
            buckets_tot[k] = round(buckets_tot[k] + c_buckets[k], 2)

        risk = "عالي" if oldest_unpaid_days > 45 else ("متوسط" if oldest_unpaid_days > 20 else "طبيعي")
        wa_msg = (
            f"السلام عليكم أستاذ {name}،\n"
            f"تذكير لطيف بمستحقات شركة القرش للرخام والجرانيت:\n"
            f"• إجمالي الفواتير: {total_inv:,.2f} ج.م\n"
            f"• إجمالي الواصل: {total_paid:,.2f} ج.م\n"
            f"• صافي المتبقي: {rem:,.2f} ج.م\n"
            f"شاكرين حسن تعاونكم."
        )
        raw_phone = re.sub(r"\D", "", cl["phone"] or "")
        if raw_phone in ("01000000001", "01000000000"):
            raw_phone = ""
        if raw_phone.startswith("0") and len(raw_phone) == 11:
            raw_phone = "2" + raw_phone
        wa_url = f"https://wa.me/{raw_phone}?text={urllib.parse.quote(wa_msg)}" if raw_phone else f"https://wa.me/?text={urllib.parse.quote(wa_msg)}"

        results.append({
            "client_name": name,
            "total_invoiced": total_inv,
            "total_paid": total_paid,
            "remaining": rem,
            "last_payment_date": paid_row["last_pay"] or "-",
            "oldest_unpaid_days": oldest_unpaid_days,
            "risk": risk,
            "buckets": c_buckets,
            "whatsapp_url": wa_url,
        })

    conn.close()
    results.sort(key=lambda x: (-x["oldest_unpaid_days"], -x["remaining"]))
    return {"clients": results, "summary_buckets": buckets_tot, "total_receivables": round(sum(r["remaining"] for r in results), 2)}


@router.get("/api/accounting/overview")
def get_accounting_overview():
    """Double-entry Trial Balance, P&L, Multi-Currency Summary & Supplier Reconciliation."""
    conn = get_connection()

    # 1. Sales (EGP clients main + outside)
    client_sales_main = float(conn.execute(
        """
        SELECT COALESCE(SUM(i.net_amount), 0)
        FROM invoices i
        LEFT JOIN clients c ON c.name = i.client_name
        WHERE COALESCE(c.account_type, 'client') = 'client'
          AND (i.status IS NULL OR i.status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))
          AND COALESCE(i.currency, 'EGP') = 'EGP'
        """
    ).fetchone()[0] or 0)

    outside_egp_sales = float(conn.execute(
        """
        SELECT COALESCE(SUM(i.net_amount), 0)
        FROM invoices i
        LEFT JOIN clients c ON c.name = i.client_name
        WHERE COALESCE(c.account_type, 'client') = 'client'
          AND i.status = 'خارج الحساب'
          AND COALESCE(i.currency, 'EGP') = 'EGP'
          AND i.client_name NOT LIKE 'مسودة%'
        """
    ).fetchone()[0] or 0)

    # Multi-currency invoices (e.g. Dinar)
    foreign_rows = conn.execute(
        """
        SELECT COALESCE(currency, 'EGP') AS currency, COUNT(*) AS cnt, ROUND(SUM(net_amount), 2) AS total
        FROM invoices
        WHERE COALESCE(status, '') != 'متقفلة (أرشيف قديم)'
          AND client_name NOT LIKE 'مسودة%'
        GROUP BY COALESCE(currency, 'EGP')
        """
    ).fetchall()

    # 2. Client collections (main + outside)
    client_paid_main = float(conn.execute(
        """
        SELECT COALESCE(SUM(p.amount_egp), 0)
        FROM client_payments p
        LEFT JOIN clients c ON c.name = p.client_name
        WHERE COALESCE(c.account_type, 'client') = 'client'
          AND COALESCE(p.is_outside, 0) = 0
        """
    ).fetchone()[0] or 0)

    client_paid_outside = float(conn.execute(
        """
        SELECT COALESCE(SUM(p.amount_egp), 0)
        FROM client_payments p
        LEFT JOIN clients c ON c.name = p.client_name
        WHERE COALESCE(c.account_type, 'client') = 'client'
          AND COALESCE(p.is_outside, 0) = 1
        """
    ).fetchone()[0] or 0)

    # 3. Supplier purchases & payments (e.g. عيسى)
    supplier_purchases = float(conn.execute(
        """
        SELECT COALESCE(SUM(i.net_amount), 0)
        FROM invoices i
        LEFT JOIN clients c ON c.name = i.client_name
        WHERE COALESCE(c.account_type, CASE WHEN i.client_name='عيسى' THEN 'supplier' ELSE 'client' END) = 'supplier'
          AND (i.status IS NULL OR i.status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))
        """
    ).fetchone()[0] or 0)

    supplier_paid = float(conn.execute(
        """
        SELECT COALESCE(SUM(p.amount_egp), 0)
        FROM client_payments p
        LEFT JOIN clients c ON c.name = p.client_name
        WHERE COALESCE(c.account_type, CASE WHEN p.client_name='عيسى' THEN 'supplier' ELSE 'client' END) = 'supplier'
          AND COALESCE(p.is_outside, 0) = 0
        """
    ).fetchone()[0] or 0)

    # 4. Factory sawing costs & partner expenses
    factory_total = float(conn.execute("SELECT COALESCE(SUM(total_amount), 0) FROM factory_accounts").fetchone()[0] or 0)
    factory_paid = float(conn.execute("SELECT COALESCE(SUM(paid_amount), 0) FROM factory_accounts").fetchone()[0] or 0)
    partner_expenses = float(conn.execute("SELECT COALESCE(SUM(amount), 0) FROM partner_expenses").fetchone()[0] or 0)
    partner_collections = float(conn.execute("SELECT COALESCE(SUM(amount_egp), 0) FROM partner_collections").fetchone()[0] or 0)

    # 5. Monthly P&L breakdown
    monthly_sales = conn.execute(
        """
        SELECT SUBSTR(invoice_date, 1, 7) AS ym, ROUND(SUM(net_amount), 2) AS sales
        FROM invoices i
        LEFT JOIN clients c ON c.name = i.client_name
        WHERE COALESCE(c.account_type, 'client') = 'client'
          AND COALESCE(i.status, '') != 'متقفلة (أرشيف قديم)'
          AND COALESCE(i.currency, 'EGP') = 'EGP'
          AND i.client_name NOT LIKE 'مسودة%'
        GROUP BY ym ORDER BY ym ASC
        """
    ).fetchall()
    monthly_pay = conn.execute(
        """
        SELECT SUBSTR(payment_date, 1, 7) AS ym, ROUND(SUM(amount_egp), 2) AS collected
        FROM client_payments p
        LEFT JOIN clients c ON c.name = p.client_name
        WHERE COALESCE(c.account_type, 'client') = 'client'
        GROUP BY ym ORDER BY ym ASC
        """
    ).fetchall()
    m_map = defaultdict(lambda: {"ym": "", "sales": 0.0, "collected": 0.0})
    for r in monthly_sales:
        if r["ym"]:
            m_map[r["ym"]]["ym"] = r["ym"]
            m_map[r["ym"]]["sales"] = float(r["sales"] or 0)
    for r in monthly_pay:
        if r["ym"]:
            m_map[r["ym"]]["ym"] = r["ym"]
            m_map[r["ym"]]["collected"] = float(r["collected"] or 0)

    # Supplier reconciliation list
    suppliers = conn.execute(
        """
        SELECT c.name,
            COALESCE((SELECT COUNT(*) FROM invoices i WHERE i.client_name=c.name AND COALESCE(i.status,'') NOT IN ('متقفلة (أرشيف قديم)','خارج الحساب')), 0) AS inv_cnt,
            COALESCE((SELECT ROUND(SUM(net_amount),2) FROM invoices i WHERE i.client_name=c.name AND COALESCE(i.status,'') NOT IN ('متقفلة (أرشيف قديم)','خارج الحساب')), 0) AS billed,
            COALESCE((SELECT ROUND(SUM(amount_egp),2) FROM client_payments p WHERE p.client_name=c.name AND COALESCE(p.is_outside,0)=0), 0) AS paid
        FROM clients c
        WHERE COALESCE(c.account_type, 'client') = 'supplier'
        """
    ).fetchall()
    conn.close()

    total_revenue = round(client_sales_main + outside_egp_sales, 2)
    total_collections = round(client_paid_main + client_paid_outside, 2)
    total_costs = round(supplier_purchases + factory_total + partner_expenses, 2)
    total_cash_out = round(supplier_paid + factory_paid + partner_expenses, 2)
    net_cashflow = round(total_collections - total_cash_out, 2)
    est_gross_profit = round(total_revenue - total_costs, 2)

    ar_main = round(client_sales_main - client_paid_main, 2)
    ar_outside = round(outside_egp_sales - client_paid_outside, 2)
    ap_suppliers = round(supplier_purchases - supplier_paid, 2)
    ap_factories = round(factory_total - factory_paid, 2)

    # Balanced Double-Entry Trial Balance
    trial_balance = [
        {"account": "حساب العملاء (مدينون — رئيسي)", "debit": ar_main, "credit": 0.0},
        {"account": "حساب الفولاكوس المنفصل (خارج الحساب)", "debit": ar_outside, "credit": 0.0},
        {"account": "صافي الخزينة والتدفقات النقدية", "debit": max(0.0, net_cashflow), "credit": abs(min(0.0, net_cashflow))},
        {"account": "مشتريات وتوريدات الموردين", "debit": supplier_purchases, "credit": 0.0},
        {"account": "مصروفات المصانع والنشر والشركاء", "debit": round(factory_total + partner_expenses, 2), "credit": 0.0},
        {"account": "إيرادات المبيعات (رئيسي + فولاكوس)", "debit": 0.0, "credit": total_revenue},
        {"account": "ذمم الموردين الدائنة (علينا)", "debit": 0.0, "credit": ap_suppliers},
        {"account": "ذمم المصانع الدائنة (علينا)", "debit": 0.0, "credit": ap_factories},
    ]
    tb_debit = round(sum(x["debit"] for x in trial_balance), 2)
    tb_credit = round(sum(x["credit"] for x in trial_balance), 2)

    return {
        "pnl": {
            "client_sales_main": round(client_sales_main, 2),
            "outside_egp_sales": round(outside_egp_sales, 2),
            "total_revenue": total_revenue,
            "supplier_purchases": round(supplier_purchases, 2),
            "factory_costs": round(factory_total, 2),
            "partner_expenses": round(partner_expenses, 2),
            "total_costs": total_costs,
            "est_gross_profit": est_gross_profit,
            "total_collections": total_collections,
            "total_cash_out": total_cash_out,
            "net_cashflow": net_cashflow,
            "partner_collections": round(partner_collections, 2),
        },
        "trial_balance": {
            "rows": trial_balance,
            "total_debit": tb_debit,
            "total_credit": tb_credit,
            "balanced": abs(tb_debit - tb_credit) < 0.05,
        },
        "currencies": [dict(r) for r in foreign_rows],
        "monthly": sorted(m_map.values(), key=lambda x: x["ym"]),
        "suppliers": [
            {
                "name": s["name"],
                "inv_cnt": s["inv_cnt"],
                "billed": float(s["billed"] or 0),
                "paid": float(s["paid"] or 0),
                "payable": round(float(s["billed"] or 0) - float(s["paid"] or 0), 2),
            }
            for s in suppliers
        ],
    }


@router.get("/api/accounting/periods")
def list_periods():
    conn = get_connection()
    # Discover all months present in invoices & payments
    yms = set()
    for (ym,) in conn.execute("SELECT DISTINCT SUBSTR(invoice_date, 1, 7) FROM invoices WHERE invoice_date IS NOT NULL").fetchall():
        if ym and len(ym) == 7:
            yms.add(ym)
    for (ym,) in conn.execute("SELECT DISTINCT SUBSTR(payment_date, 1, 7) FROM client_payments WHERE payment_date IS NOT NULL").fetchall():
        if ym and len(ym) == 7:
            yms.add(ym)
    yms.add(datetime.now().strftime("%Y-%m"))

    saved = {r["period_ym"]: dict(r) for r in conn.execute("SELECT * FROM accounting_periods").fetchall()}
    conn.close()

    out = []
    for ym in sorted(yms, reverse=True):
        info = saved.get(ym, {})
        out.append({
            "period_ym": ym,
            "is_locked": bool(info.get("is_locked", 0)),
            "locked_by": info.get("locked_by") or "",
            "locked_at": info.get("locked_at") or "",
            "notes": info.get("notes") or "",
        })
    return out


@router.post("/api/accounting/periods/toggle")
def toggle_period_lock(data: PeriodToggleModel, request: Request):
    actor = require_role(request, ("admin",))
    ym = (data.period_ym or "").strip()[:7]
    if not re.match(r"^\d{4}-\d{2}$", ym):
        raise HTTPException(status_code=400, detail="صيغة الشهر يجب أن تكون YYYY-MM")
    conn = get_connection()
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn.execute(
        """
        INSERT INTO accounting_periods (period_ym, is_locked, locked_by, locked_at, notes)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(period_ym) DO UPDATE SET
            is_locked = excluded.is_locked,
            locked_by = excluded.locked_by,
            locked_at = excluded.locked_at,
            notes = excluded.notes
        """,
        (ym, 1 if data.lock else 0, actor["username"], now_s, (data.notes or "").strip()),
    )
    log_audit(
        "lock" if data.lock else "unlock",
        "period",
        ym,
        f"{'إقفال' if data.lock else 'فتح'} الفترة المحاسبية {ym}",
        username=actor["username"],
        role=actor["role"],
        conn=conn,
    )
    conn.commit()
    conn.close()
    return {"status": "success", "period_ym": ym, "is_locked": data.lock}


@router.get("/api/accounting/owner-digest")
def get_owner_daily_digest():
    ov = get_accounting_overview()
    ag = get_aging_receivables()
    an = get_smart_anomalies()
    today_s = datetime.now().strftime("%Y/%m/%d")
    pnl = ov["pnl"]

    top_client = ag["clients"][0] if ag["clients"] else None
    lines = [
        f"*ملخص المالك اليومي — القرش للرخام والجرانيت ({today_s})*",
        "————————————",
        f"• إجمالي المبيعات (رئيسي + فولاكوس): {pnl['total_revenue']:,.2f} ج.م",
        f"• إجمالي التحصيل الواصل: {pnl['total_collections']:,.2f} ج.م",
        f"• مستحقات العملاء الرئيسية: {ag['total_receivables']:,.2f} ج.م",
        f"• صافي متبقي الفولاكوس (خارج الحساب): {round(pnl['outside_egp_sales'] - (pnl['total_collections'] - (pnl['client_sales_main'] - ag['total_receivables'])), 2):,.2f} ج.م",
        f"• صافي التدفق النقدي: {pnl['net_cashflow']:,.2f} ج.م",
    ]
    if top_client:
        lines.append(f"• أقدم/أكبر مستحق: {top_client['client_name']} ({top_client['remaining']:,.2f} ج.م — {top_client['oldest_unpaid_days']} يوم)")
    lines.append(f"• تنبيهات كاشف الشذوذ: {an['count']} تنبيه")
    lines.append("————————————")
    msg = "\n".join(lines)
    return {
        "date": today_s,
        "message": msg,
        "whatsapp_url": f"https://wa.me/?text={urllib.parse.quote(msg)}",
    }


# ===========================================================================
# 5. ARABIC AI ASSISTANT, ANOMALY DETECTOR & MEASUREMENT COMPARATOR
# ===========================================================================
@router.post("/api/ai/assistant")
def arabic_ai_assistant(body: AssistantQueryModel):
    q_raw = (body.question or "").strip()
    if not q_raw:
        raise HTTPException(status_code=400, detail="اكتب سؤالك أولاً")
    q = _norm_ar(q_raw)

    conn = get_connection()
    clients = [dict(r) for r in conn.execute("SELECT name, COALESCE(account_type,'client') AS account_type FROM clients WHERE COALESCE(account_type,'client') != 'archived'").fetchall()]

    # Match client name mentioned in question
    matched_client = None
    for cl in clients:
        cn = _norm_ar(cl["name"])
        tokens = [tok for tok in cn.split() if len(tok) >= 3 and tok not in ("الحاج", "الاستاذ")]
        if cn in q or (tokens and any(tok in q for tok in tokens)):
            matched_client = cl
            break

    # Intent 1: Volakas / outside account query
    if "فولاكوس" in q or "فولاكس" in q or "خارج الحساب" in q or "بره الحساب" in q:
        target = matched_client["name"] if matched_client else "الحاج صلاح"
        out_invs = conn.execute(
            "SELECT invoice_no, invoice_date, total_pieces, total_area, net_amount FROM invoices WHERE client_name=? AND status='خارج الحساب' ORDER BY invoice_date ASC",
            (target,),
        ).fetchall()
        out_pays = conn.execute(
            "SELECT payment_date, amount_egp, notes FROM client_payments WHERE client_name=? AND COALESCE(is_outside,0)=1 ORDER BY payment_date ASC",
            (target,),
        ).fetchall()
        if not out_invs and not out_pays:
            m_inv = float(conn.execute("SELECT COALESCE(SUM(net_amount),0) FROM invoices WHERE client_name=? AND (status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))", (target,)).fetchone()[0] or 0)
            m_pay = float(conn.execute("SELECT COALESCE(SUM(amount_egp),0) FROM client_payments WHERE client_name=? AND COALESCE(is_outside,0)=0", (target,)).fetchone()[0] or 0)
            m_rem = round(m_inv - m_pay, 2)
            conn.close()
            ans = (
                f"تم دمج فواتير الفولاكوس ضمن الحساب الموحد لـ **{target}**:\n"
                f"• إجمالي كل الفواتير: {m_inv:,.2f} ج.م\n"
                f"• إجمالي كل الواصل: {m_pay:,.2f} ج.م\n"
                f"• صافي المتبقي الإجمالي: **{m_rem:,.2f} ج.م**"
            )
            return {"intent": "volakas_unified", "answer": ans, "action_url": f"/api/clients/{urllib.parse.quote(target)}/statement/pdf", "data": {"client": target, "total_invoices": m_inv, "total_payments": m_pay, "remaining": m_rem}}
        conn.close()
        tot_i = round(sum(float(r["net_amount"] or 0) for r in out_invs), 2)
        tot_p = round(sum(float(r["amount_egp"] or 0) for r in out_pays), 2)
        rem = round(tot_i - tot_p, 2)
        ans = (
            f"حساب الفولاكوس المنفصل (خارج الحساب) لـ **{target}**:\n"
            f"• عدد الفواتير: {len(out_invs)} فاتورة بإجمالي {tot_i:,.2f} ج.م\n"
            f"• إجمالي الواصل في الفولاكوس ({len(out_pays)} دفعات): {tot_p:,.2f} ج.م\n"
            f"• صافي المتبقي في الفولاكوس: **{rem:,.2f} ج.م**"
        )
        return {
            "answer": ans,
            "action_label": f"فتح كشف فولاكوس {target} PDF",
            "action_url": f"/api/clients/{urllib.parse.quote(target)}/outside-statement/pdf",
            "client_name": target,
        }

    # Intent 2: Specific client / supplier balance
    if matched_client:
        name = matched_client["name"]
        is_sup = matched_client["account_type"] == "supplier"
        invs = conn.execute(
            "SELECT invoice_no, net_amount, COALESCE(currency,'EGP') AS currency, status FROM invoices WHERE client_name=? AND COALESCE(status,'') != 'متقفلة (أرشيف قديم)'",
            (name,),
        ).fetchall()
        active = [r for r in invs if r["status"] != "خارج الحساب"]
        outside = [r for r in invs if r["status"] == "خارج الحساب"]
        paid_main = float(conn.execute("SELECT COALESCE(SUM(amount_egp),0) FROM client_payments WHERE client_name=? AND COALESCE(is_outside,0)=0", (name,)).fetchone()[0] or 0)
        paid_out = float(conn.execute("SELECT COALESCE(SUM(amount_egp),0) FROM client_payments WHERE client_name=? AND COALESCE(is_outside,0)=1", (name,)).fetchone()[0] or 0)
        conn.close()

        tot_act = round(sum(float(r["net_amount"] or 0) for r in active), 2)
        rem_act = round(tot_act - paid_main, 2)
        tot_out = round(sum(float(r["net_amount"] or 0) for r in outside), 2)
        rem_out = round(tot_out - paid_out, 2)

        curr = active[0]["currency"] if active else (outside[0]["currency"] if outside else "EGP")
        unit = "دينار" if curr == "دينار" else "ج.م"
        role_txt = "مورد (علينا له)" if is_sup else "عميل (لنا عليه)"

        lines = [f"ملخص حساب **{name}** ({role_txt}):"]
        if active:
            lines.append(f"• الفواتير المعتمدة ({len(active)}): {tot_act:,.2f} {unit}")
            lines.append(f"• إجمالي الواصل: {paid_main:,.2f} {unit}")
            lines.append(f"• صافي المتبقي الرئيسي: **{rem_act:,.2f} {unit}**")
        if outside:
            lines.append(f"• فواتير خارج الحساب ({len(outside)}): {tot_out:,.2f} {unit} | واصل: {paid_out:,.2f} {unit} | متبقي: **{rem_out:,.2f} {unit}**")
        return {
            "answer": "\n".join(lines),
            "action_label": f"فتح كشف حساب {name}",
            "action_url": f"/api/clients/{urllib.parse.quote(name)}/statement/pdf",
            "client_name": name,
        }

    # Intent 3: Overdue / highest debtor
    if any(k in q for k in ("متاخر", "اكتر", "اعلي", "مديون", "ديون", "باقي علي مين", "فلوس بره")):
        conn.close()
        ag = get_aging_receivables()
        if not ag["clients"]:
            return {"answer": "لا توجد مديونيات متبقية حالياً على العملاء."}
        lines = [f"ترتيب العملاء حسب التأخر والمستحقات (إجمالي {ag['total_receivables']:,.2f} ج.م):"]
        for i, c_row in enumerate(ag["clients"][:5], 1):
            lines.append(f"{i}. **{c_row['client_name']}**: متبقي {c_row['remaining']:,.2f} ج.م (أقدم فاتورة منذ {c_row['oldest_unpaid_days']} يوم — خطورة: {c_row['risk']})")
        return {"answer": "\n".join(lines), "client_name": ag["clients"][0]["client_name"]}

    # Intent 4: Blocks / inventory / wastage
    if any(k in q for k in ("بلوك", "مخزون", "كسر", "هالك", "شرايح", "شرائح")):
        conn.close()
        inv = get_blocks_inventory()
        w = list_wastage()
        ans = (
            f"ملخص المخزون والبلوكات:\n"
            f"• عدد البلوكات المسجلة: {inv['totals']['blocks_count']} بلوك\n"
            f"• إجمالي الأمتار المباعة من البلوكات: {inv['totals']['sold_area']:,.3f} م²\n"
            f"• الشرائح المكسورة/المستبعدة: {w['total_slabs']:,.0f} شريحة ({w['total_area']:,.3f} م²)"
        )
        return {"answer": ans}

    # Intent 5: General P&L / summary / anomalies
    conn.close()
    if any(k in q for k in ("خطا", "اخطاء", "شذوذ", "مشكله", "مراجعه")):
        an = get_smart_anomalies()
        if not an["alerts"]:
            return {"answer": "ممتاز — لم يتم رصد أي أخطاء شاذة أو تكرارات في الفواتير والدفعات الحالية."}
        lines = [f"تم رصد {an['count']} تنبيه للمراجعة:"]
        for a in an["alerts"][:5]:
            lines.append(f"• [{a['severity']}] {a['title']}: {a['detail']}")
        return {"answer": "\n".join(lines)}

    ov = get_accounting_overview()
    pnl = ov["pnl"]
    ans = (
        f"الملخص المالي العام لمنظومة القرش:\n"
        f"• إجمالي المبيعات (رئيسي + فولاكوس): {pnl['total_revenue']:,.2f} ج.م\n"
        f"• إجمالي التحصيلات: {pnl['total_collections']:,.2f} ج.م\n"
        f"• مشتريات الموردين والمصانع والمصروفات: {pnl['total_costs']:,.2f} ج.م\n"
        f"• صافي التدفق النقدي: {pnl['net_cashflow']:,.2f} ج.م\n"
        f"جرب تسألني مثلاً: «كام باقي على الحاج صلاح في الفولاكوس؟» أو «أكتر عميل متأخر؟» أو «حساب مصطفى شيخون»."
    )
    return {"answer": ans}


@router.get("/api/ai/anomalies")
def get_smart_anomalies():
    """Scans live invoices & payments for unusual prices, lengths, duplicates, or strange dates."""
    conn = get_connection()
    alerts: List[Dict[str, Any]] = []

    # 1. Material average price benchmarks (EGP items only)
    avg_prices = {
        r["material_name"]: float(r["avg_p"])
        for r in conn.execute(
            """
            SELECT ii.material_name, AVG(ii.price) AS avg_p
            FROM invoice_items ii
            JOIN invoices i ON i.id = ii.invoice_id
            WHERE ii.price > 0 AND COALESCE(i.currency, 'EGP') = 'EGP'
            GROUP BY ii.material_name
            HAVING COUNT(*) >= 2
            """
        ).fetchall()
    }

    # Check unusual item lengths or prices
    items = conn.execute(
        """
        SELECT ii.invoice_id, i.invoice_no, i.client_name, COALESCE(i.currency, 'EGP') AS currency,
               ii.material_name, ii.length, ii.width, ii.price
        FROM invoice_items ii
        JOIN invoices i ON i.id = ii.invoice_id
        WHERE COALESCE(i.status, '') != 'متقفلة (أرشيف قديم)'
        """
    ).fetchall()

    seen_price_alerts = set()
    for it in items:
        l_val = float(it["length"] or 0)
        p_val = float(it["price"] or 0)
        if l_val > 0 and (l_val < 0.80 or l_val > 3.60):
            alerts.append({
                "severity": "تحذير",
                "category": "مقاس شاذ",
                "title": f"طول غير معتاد في {it['invoice_no']}",
                "detail": f"{it['client_name']} — {it['material_name']}: طول {l_val:.2f} م (خارج النطاق المعتاد 0.80–3.60 م)",
                "invoice_id": it["invoice_id"],
            })
        if it["currency"] == "EGP" and p_val > 0 and it["material_name"] in avg_prices:
            avg_p = avg_prices[it["material_name"]]
            if avg_p > 0 and abs(p_val - avg_p) / avg_p > 0.30:
                key = (it["invoice_id"], it["material_name"])
                if key not in seen_price_alerts:
                    seen_price_alerts.add(key)
                    alerts.append({
                        "severity": "تنبيه سعر",
                        "category": "تفاوت سعر",
                        "title": f"سعر مختلف عن المعتاد في {it['invoice_no']}",
                        "detail": f"{it['material_name']}: {p_val:,.2f} ج مقابل المتوسط {avg_p:,.2f} ج",
                        "invoice_id": it["invoice_id"],
                    })

    # 2. Possible duplicate invoices (same client, date, net_amount)
    dups = conn.execute(
        """
        SELECT client_name, invoice_date, ROUND(net_amount, 2) AS amt, COUNT(*) AS cnt, GROUP_CONCAT(invoice_no, '، ') AS nos
        FROM invoices
        WHERE COALESCE(status, '') != 'متقفلة (أرشيف قديم)' AND net_amount > 0
        GROUP BY client_name, invoice_date, ROUND(net_amount, 2)
        HAVING COUNT(*) > 1
        """
    ).fetchall()
    for d in dups:
        alerts.append({
            "severity": "مرتفع",
            "category": "تكرار محتمل",
            "title": f"فواتير متطابقة لـ {d['client_name']}",
            "detail": f"تاريخ {d['invoice_date']} بنفس القيمة {d['amt']:,.2f} ج ({d['nos']})",
        })

    # 3. Strange / future payment dates
    today_s = datetime.now().strftime("%Y-%m-%d")
    bad_pays = conn.execute(
        "SELECT id, client_name, payment_date, amount_egp FROM client_payments WHERE payment_date > ? OR payment_date < '2025-01-01'",
        (today_s,),
    ).fetchall()
    for bp in bad_pays:
        alerts.append({
            "severity": "تحذير",
            "category": "تاريخ دفعة",
            "title": f"تاريخ دفعة غير معتاد لـ {bp['client_name']}",
            "detail": f"دفعة #{bp['id']} بمبلغ {float(bp['amount_egp']):,.2f} ج بتاريخ {bp['payment_date']}",
        })

    conn.close()
    return {"count": len(alerts), "alerts": alerts[:40]}


@router.post("/api/tools/compare-measurements")
def compare_measurements(data: MeasurementCompareModel):
    """Compares computer invoice lengths vs handwritten sheet lengths & suggests natural increase rate."""
    def parse_lengths(txt: str) -> List[float]:
        out: List[float] = []
        norm = txt.translate(ARABIC_DIGITS)
        for line in norm.splitlines():
            line = line.strip()
            if not line:
                continue
            # Support "198+100" broken slab sums or "qty x length" like "19 * 2.75"
            m_mul = re.match(r"^(\d+)\s*[*xX×]\s*(\d+(?:\.\d+)?)$", line)
            if m_mul:
                q = int(m_mul.group(1))
                val = float(m_mul.group(2))
                if val > 20:
                    val = val / 100.0
                out.extend([round(val, 2)] * min(q, 500))
                continue
            if "+" in line:
                parts = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", line)]
                if parts:
                    s = sum(parts)
                    out.append(round(s / 100.0 if s > 20 else s, 2))
                continue
            for num_s in re.findall(r"\d+(?:\.\d+)?", line):
                v = float(num_s)
                if v > 20:
                    v = v / 100.0
                if 0.3 <= v <= 5.0:
                    out.append(round(v, 2))
        return out

    comp = parse_lengths(data.computer_text)
    hand = parse_lengths(data.handwritten_text)
    if not comp or not hand:
        raise HTTPException(status_code=400, detail="أدخل أطوال الكمبيوتر وأطوال القياس اليدوي للمقارنة (بالمتر أو السنتيمتر)")

    avg_comp = sum(comp) / len(comp)
    avg_hand = sum(hand) / len(hand)
    raw_diff_m = avg_hand - avg_comp
    # Suggest clean natural increase rounded to nearest 5 cm (0.05 m)
    suggested_step_m = round(round(raw_diff_m / 0.05) * 0.05, 2)

    w = float(data.width_m or 0.80)
    price = float(data.price_per_m2 or 360.0)
    comp_area = round(sum(comp) * w, 3)
    hand_area = round(sum(hand) * w, 3)
    projected_area = round(sum((l + max(0.0, suggested_step_m)) * w for l in comp), 3)
    diff_area = round(projected_area - comp_area, 3)
    diff_egp = round(diff_area * price, 2)

    return {
        "material_name": data.material_name,
        "computer_count": len(comp),
        "handwritten_count": len(hand),
        "avg_computer_m": round(avg_comp, 3),
        "avg_handwritten_m": round(avg_hand, 3),
        "raw_diff_cm": round(raw_diff_m * 100, 1),
        "suggested_natural_increase_cm": round(suggested_step_m * 100, 0),
        "computer_area_m2": comp_area,
        "handwritten_area_m2": hand_area,
        "projected_area_m2": projected_area,
        "area_increase_m2": diff_area,
        "value_increase_egp": diff_egp,
    }
