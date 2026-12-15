import os
import sqlite3
import re
import urllib.parse
from typing import List, Optional
from datetime import datetime
from fastapi import FastAPI, HTTPException, Query, UploadFile, File, Form, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel
import openpyxl
import fitz

from database import get_connection, init_db
from excel_exporter import create_invoice_excel
from pdf_invoice_generator import generate_invoice_pdf
from statement_pdf_generator import generate_client_statement_pdf, generate_outside_account_statement_pdf
from auth import authenticate_user, authenticate_user_with_role, create_auth_token, verify_auth_token, extract_token_from_request
from erp_v3_router import router as v3_router, assert_period_open, log_audit, get_actor, require_role

app = FastAPI(title="نظام إدارة وفواتير ومستودع ملفات الرخام والجرانيت", version="6.0")
app.include_router(v3_router)

@app.middleware("http")
async def security_and_routing_middleware(request: Request, call_next):
    # 1. Restore subpath from Vercel rewrite parameter if present
    subpath = request.query_params.get("path")
    if subpath:
        request.scope["path"] = "/api/" + subpath.lstrip("/")

    p = request.scope.get("path", "")
    
    # 2. Normalize API prefix if needed
    if p != "/" and not p.startswith("/static") and not p.startswith("/uploads") and not p.startswith("/api/"):
        p = "/api" + p
        request.scope["path"] = p

    # 3. Public paths whitelist (Home, login, favicon, static files)
    is_public = (
        p in ("/", "/index.html", "/index", "/favicon.ico", "/manifest.json", "/sw.js") or
        "auth/login" in p or
        (subpath and "auth/login" in subpath) or
        request.url.path in ("/", "/index.html", "/index", "/favicon.ico") or
        p.startswith("/static/") or
        p.startswith("/uploads/")
    )
    if is_public:
        return await call_next(request)

    # 4. Strict security guard: check token for EVERY other endpoint
    token = extract_token_from_request(request)
    user_payload = verify_auth_token(token)
    if not user_payload:
        return JSONResponse(
            status_code=401,
            content={"detail": "غير مصرح - يرجى تسجيل الدخول أولاً", "auth_required": True}
        )

    request.state.user = user_payload
    return await call_next(request)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))

if IS_VERCEL:
    EXPORTS_DIR = "/tmp/exports"
    UPLOADS_DIR = "/tmp/uploads"
    WORK_DIR = "/tmp/work_dir"
else:
    EXPORTS_DIR = os.path.join(BASE_DIR, "exports")
    UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
    WORK_DIR = r"I:\خالي أحمد جلال"

os.makedirs(EXPORTS_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(UPLOADS_DIR, exist_ok=True)
if IS_VERCEL:
    os.makedirs(WORK_DIR, exist_ok=True)

# Pydantic models
class InvoiceItemModel(BaseModel):
    package_no: Optional[str] = ""
    block_no: Optional[str] = ""
    material_name: str
    qty: float
    length: float
    width: float
    area: Optional[float] = 0
    price: float
    total: Optional[float] = 0
    is_free: Optional[bool] = False
    notes: Optional[str] = ""

class InvoiceCreateModel(BaseModel):
    invoice_no: str
    invoice_date: str
    client_name: str
    driver_name: Optional[str] = ""
    car_no: Optional[str] = ""
    loading_place: Optional[str] = ""
    supervisor: Optional[str] = ""
    discount: Optional[float] = 0
    paid_amount: Optional[float] = 0
    currency: Optional[str] = "EGP"
    exchange_rate: Optional[float] = 1.0
    account_group: Optional[str] = "main"
    status: Optional[str] = "معتمدة"
    notes: Optional[str] = ""
    items: List[InvoiceItemModel]

class PaymentCreateModel(BaseModel):
    client_name: str
    invoice_id: Optional[int] = None
    payment_date: str
    amount: float
    currency: Optional[str] = "EGP"
    exchange_rate: Optional[float] = 1.0
    payment_method: Optional[str] = "نقداً"
    is_outside: Optional[bool] = False
    notes: Optional[str] = ""

class PartnerExpenseModel(BaseModel):
    partner_name: str
    expense_date: str
    category: str
    description: str
    amount: float
    recipient: Optional[str] = ""
    notes: Optional[str] = ""

class PartnerCollectionModel(BaseModel):
    partner_name: str
    collection_date: str
    source_description: str
    amount: float
    currency: Optional[str] = "EGP"
    exchange_rate: Optional[float] = 1.0
    notes: Optional[str] = ""

class FactoryOpModel(BaseModel):
    factory_name: str
    op_date: str
    operation_type: str
    material_name: Optional[str] = ""
    meters: float
    unit_price: float
    paid_amount: Optional[float] = 0
    notes: Optional[str] = ""

class ClientCreateModel(BaseModel):
    name: str
    phone: Optional[str] = ""
    address: Optional[str] = ""
    opening_balance: Optional[float] = 0
    account_type: Optional[str] = "client"
    notes: Optional[str] = ""

class AccountTypeUpdateModel(BaseModel):
    account_type: str

class MaterialUpdateModel(BaseModel):
    name: str
    default_thickness: Optional[str] = "2 سم"
    default_price: float
    unit: Optional[str] = "م٢"
    notes: Optional[str] = ""

class ParseOrderTextModel(BaseModel):
    text: str

class SawingPolishingLineModel(BaseModel):
    block_no: Optional[str] = ""
    material_name: str
    thickness: Optional[str] = ""
    qty: float
    length: float
    width: float
    polish_price: Optional[float] = None
    notes: Optional[str] = ""

class SawingPolishingCalcModel(BaseModel):
    supplier_name: Optional[str] = "شركة ألفا (علي السيوفي وأحمد رضا)"
    invoice_no: Optional[str] = ""
    invoice_date: Optional[str] = ""
    length_add_cm: float = 5.0
    width_add_cm: float = 5.0
    cubic_factor: float = 0.033
    sawing_price_m3: float = 1350.0
    polishing_price_m2: float = 20.0
    tip_amount: float = 0.0
    mode: str = "both"
    notes: Optional[str] = ""
    items: List[SawingPolishingLineModel]

def _normalize_dim_meters(val: float) -> float:
    """Normalize dimension to meters (values > 10 are treated as centimeters)."""
    v = float(val or 0)
    return round(v / 100.0, 4) if v > 10 else round(v, 4)

def calculate_sawing_polishing(data: SawingPolishingCalcModel) -> dict:
    """
    Calculate polishing (m² * polish_price + tip) and sawing:
    ((L + length_add_cm) * (W + width_add_cm) * qty * cubic_factor * sawing_price_m3).
    """
    add_l = float(data.length_add_cm or 0) / 100.0
    add_w = float(data.width_add_cm or 0) / 100.0
    factor = float(data.cubic_factor or 0.033)
    saw_rate = float(data.sawing_price_m3 or 1350.0)
    default_pol_rate = float(data.polishing_price_m2 if data.polishing_price_m2 is not None else 20.0)
    tip = 0.0

    rows = []
    tot_qty = 0.0
    tot_pol_area = 0.0
    tot_pol_amount = 0.0
    tot_saw_area = 0.0
    tot_saw_m3 = 0.0
    tot_saw_amount = 0.0

    for it in data.items:
        q = float(it.qty or 0)
        l_m = _normalize_dim_meters(it.length)
        w_m = _normalize_dim_meters(it.width)
        if q <= 0 or l_m <= 0 or w_m <= 0:
            continue

        pol_price = float(it.polish_price) if it.polish_price is not None else default_pol_rate
        pol_area = round(q * l_m * w_m, 4)
        pol_total = round(pol_area * pol_price, 2)

        l_saw = round(l_m + add_l, 4)
        w_saw = round(w_m + add_w, 4)
        saw_area = round(q * l_saw * w_saw, 4)
        saw_m3 = round(saw_area * factor, 4)
        saw_total = round(saw_m3 * saw_rate, 2)

        tot_qty += q
        tot_pol_area += pol_area
        tot_pol_amount += pol_total
        tot_saw_area += saw_area
        tot_saw_m3 += saw_m3
        tot_saw_amount += saw_total

        rows.append({
            "block_no": (it.block_no or "").strip(),
            "material_name": (it.material_name or "").strip(),
            "thickness": (it.thickness or "").strip(),
            "qty": q,
            "length": l_m,
            "width": w_m,
            "polish_area": pol_area,
            "polish_price": pol_price,
            "polish_total": pol_total,
            "saw_length": l_saw,
            "saw_width": w_saw,
            "saw_area": saw_area,
            "saw_m3": saw_m3,
            "saw_price_m3": saw_rate,
            "saw_total": saw_total,
            "notes": (it.notes or "").strip(),
        })

    tot_pol_with_tip = round(tot_pol_amount + tip, 2)
    grand_total = round(tot_pol_with_tip + tot_saw_amount, 2)

    return {
        "rows": rows,
        "params": {
            "length_add_cm": float(data.length_add_cm or 0),
            "width_add_cm": float(data.width_add_cm or 0),
            "cubic_factor": factor,
            "sawing_price_m3": saw_rate,
            "polishing_price_m2": default_pol_rate,
            "tip_amount": tip,
        },
        "totals": {
            "total_qty": round(tot_qty, 2),
            "polish_area_m2": round(tot_pol_area, 4),
            "polish_subtotal": round(tot_pol_amount, 2),
            "tip_amount": round(tip, 2),
            "polish_total": tot_pol_with_tip,
            "saw_area_m2": round(tot_saw_area, 4),
            "saw_cubic_m3": round(tot_saw_m3, 4),
            "saw_total": round(tot_saw_amount, 2),
            "grand_total": grand_total,
        },
    }

def calculate_truck_summary(items):
    """Group truck summary by material, thickness and free/paid status (not width)."""
    agg = {}
    for it in items:
        material = str(it.get("material_name") or "").strip()
        thickness = str(it.get("thickness") or "").strip()
        if not thickness:
            import re
            match = re.search(r"\d+(?:[.,]\d+)?\s*(?:\u0633\u0645|\u0645\u0645|cm|mm)", material, re.IGNORECASE)
            thickness = match.group(0) if match else ""
        is_free = bool(it.get("is_free", False))
        price = 0 if is_free else float(it.get("price", 0) or 0)
        key = (material, thickness, is_free)
        if key not in agg:
            agg[key] = {"material_label": " ".join(x for x in (material, "(free)" if is_free else "") if x), "total_qty": 0, "total_area": 0.0, "price": price, "is_free": is_free, "total_amount": 0.0}
        if not is_free:
            agg[key]["price"] = price
        agg[key]["total_qty"] += float(it.get("qty", 0) or 0)
        agg[key]["total_area"] += float(it.get("area", 0) or 0)
    result = []
    for item in agg.values():
        item["total_area"] = round(item["total_area"], 3)
        item["total_amount"] = 0 if item["is_free"] else round(item["total_area"] * item["price"], 2)
        result.append(item)
    return result

def save_invoice_to_client_folder(invoice_dict):
    r"""
    Saves an exact .xlsx file directly into the client's physical folder on disk at:
    I:\خالي أحمد جلال\<client_name>\<inv_date> - <inv_no>.xlsx
    """
    client_name = (invoice_dict.get("client_name") or "فواتير عامة").strip()
    safe_client = re.sub(r'[\\/*?:"<>|]', "", client_name)
    
    target_folder = os.path.join(WORK_DIR, safe_client)
    os.makedirs(target_folder, exist_ok=True)

    inv_date = str(invoice_dict.get("invoice_date", datetime.now().strftime("%Y-%m-%d")))
    inv_no = str(invoice_dict.get("invoice_no", "INV"))
    clean_no = re.sub(r'[\s/\\:*?"<>|]+', '-', inv_no).strip('-')
    safe_base = f"{inv_date} - {clean_no}"
    target_excel = os.path.join(target_folder, f"{safe_base}.xlsx")
    target_pdf = os.path.join(target_folder, f"{safe_base}.pdf")

    try:
        create_invoice_excel(invoice_dict, target_excel)
        generate_invoice_pdf(invoice_dict, target_pdf)
        return target_excel
    except Exception as e:
        print(f"Error auto-saving invoice to client folder: {e}")
        return None

# ----------------- AUTHENTICATION ENDPOINTS (نظام الدخول الآمن والحماية) -----------------

class LoginRequest(BaseModel):
    username: str
    password: str

@app.post("/api/auth/login")
@app.post("/auth/login")
def login_endpoint(data: LoginRequest):
    auth_res = authenticate_user_with_role(data.username, data.password)
    if not auth_res:
        raise HTTPException(status_code=401, detail="اسم المستخدم أو كلمة المرور غير صحيحة")
    user, user_role = auth_res
    token = create_auth_token(user, role=user_role)
    resp = JSONResponse(content={"status": "success", "token": token, "username": user, "role": user_role})
    resp.set_cookie(
        key="auth_token",
        value=token,
        max_age=2592000,
        httponly=False,
        samesite="lax",
        secure=IS_VERCEL
    )
    return resp

@app.get("/api/auth/me")
@app.get("/auth/me")
def check_auth(request: Request):
    token = extract_token_from_request(request)
    payload = verify_auth_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="غير مصرح")
    return {"status": "authenticated", "username": payload["sub"], "role": payload.get("role", "admin")}

@app.post("/api/auth/logout")
@app.post("/auth/logout")
def logout_endpoint():
    resp = JSONResponse(content={"status": "logged_out"})
    resp.delete_cookie(key="auth_token", path="/")
    return resp

# ----------------- REPOSITORY ENDPOINTS (مستودع الملفات والشغل) -----------------

@app.get("/api/repository/tree")
def get_repository_tree():
    if not os.path.exists(WORK_DIR):
        return {"error": "المستودع غير متاح على القرص", "tree": []}
    
    tree = []
    # Root files
    root_files = []
    for it in os.listdir(WORK_DIR):
        p = os.path.join(WORK_DIR, it)
        if os.path.isfile(p) and not it.startswith("~$"):
            root_files.append({
                "name": it,
                "rel_path": it.replace("\\", "/"),
                "size_kb": round(os.path.getsize(p) / 1024, 1),
                "ext": os.path.splitext(it)[1].lower(),
                "mtime": datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")
            })
    if root_files:
        tree.append({
            "folder_name": "الملفات والفواتير العامة",
            "rel_dir": "",
            "count": len(root_files),
            "files": root_files
        })
    
    # Subdirectories (skip archived client folders)
    try:
        conn_arch = get_connection()
        archived_dirs = {r[0] for r in conn_arch.execute("SELECT name FROM clients WHERE account_type = 'archived'").fetchall()}
        conn_arch.close()
    except Exception:
        archived_dirs = set()

    for d in sorted(os.listdir(WORK_DIR)):
        if d in archived_dirs:
            continue
        p = os.path.join(WORK_DIR, d)
        if os.path.isdir(p):
            sub_files = []
            for root, dirs, files in os.walk(p):
                for f in files:
                    if f.startswith("~$"):
                        continue
                    fp = os.path.join(root, f)
                    rel = os.path.relpath(fp, WORK_DIR).replace("\\", "/")
                    sub_files.append({
                        "name": f,
                        "rel_path": rel,
                        "size_kb": round(os.path.getsize(fp) / 1024, 1),
                        "ext": os.path.splitext(f)[1].lower(),
                        "mtime": datetime.fromtimestamp(os.path.getmtime(fp)).strftime("%Y-%m-%d %H:%M")
                    })
            tree.append({
                "folder_name": d,
                "rel_dir": d,
                "count": len(sub_files),
                "files": sub_files
            })
    
    total_files = sum(f["count"] for f in tree)
    return {"total_files": total_files, "folders_count": len(tree), "tree": tree}

@app.get("/api/repository/download")
def download_repository_file(path: str, download: bool = False):
    clean_path = path.replace("/", os.sep).replace("\\", os.sep).lstrip(os.sep)
    full_path = os.path.abspath(os.path.join(WORK_DIR, clean_path))
    if not full_path.startswith(os.path.abspath(WORK_DIR)) or not os.path.exists(full_path):
        raise HTTPException(status_code=404, detail="الملف غير موجود في المستودع")

    filename = os.path.basename(full_path)
    ext = os.path.splitext(filename)[1].lower()
    encoded = urllib.parse.quote(filename)
    inline_types = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".jfif": "image/jpeg",
    }
    if not download and ext in inline_types:
        return FileResponse(
            full_path,
            media_type=inline_types[ext],
            headers={
                "Content-Disposition": f"inline; filename*=UTF-8''{encoded}",
                "Cache-Control": "no-cache, no-store, must-revalidate"
            }
        )
    return FileResponse(
        full_path,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "Cache-Control": "no-cache, no-store, must-revalidate"
        }
    )

@app.get("/api/repository/preview")
def preview_repository_file(path: str):
    clean_path = path.replace("/", os.sep).replace("\\", os.sep).lstrip(os.sep)
    full_path = os.path.abspath(os.path.join(WORK_DIR, clean_path))
    filename = os.path.basename(full_path) or os.path.basename(path)

    if not os.path.exists(full_path):
        return {
            "type": "error",
            "filename": filename,
            "error": "الملف غير موجود على هذا المسار في القرص الصلب أو تعذر الوصول إليه"
        }
    
    ext = os.path.splitext(full_path)[1].lower()

    if ext == ".xlsx":
        try:
            wb = openpyxl.load_workbook(full_path, data_only=True)
            sheets_data = {}
            for s in wb.sheetnames[:6]:
                ws = wb[s]
                rows = []
                for r in range(1, min(ws.max_row + 1, 60)):
                    row_vals = [str(ws.cell(row=r, column=c).value or "") for c in range(1, min(ws.max_column + 1, 16))]
                    if any(v.strip() for v in row_vals):
                        rows.append(row_vals)
                sheets_data[s] = rows
            return {
                "type": "excel",
                "filename": filename,
                "sheets": wb.sheetnames,
                "sheets_data": sheets_data
            }
        except Exception as e:
            return {"type": "error", "filename": filename, "error": f"تعذر قراءة ملف الإكسيل: {str(e)}"}

    elif ext == ".pdf":
        try:
            doc = fitz.open(full_path)
            pages_text = [page.get_text() for page in doc]
            return {
                "type": "pdf",
                "filename": filename,
                "pages_count": len(doc),
                "text": "\n--- فاصل صفحات ---\n".join(pages_text[:5])
            }
        except Exception as e:
            return {"type": "error", "filename": filename, "error": f"تعذر قراءة ملف الـ PDF: {str(e)}"}

    elif ext in [".jpg", ".jpeg", ".png", ".jfif"]:
        return {
            "type": "image",
            "filename": filename,
            "download_url": f"/api/repository/download?path={urllib.parse.quote(path)}"
        }

    return {"type": "unsupported", "filename": filename, "download_url": f"/api/repository/download?path={urllib.parse.quote(path)}"}

@app.post("/api/repository/upload")
async def upload_file_to_repository(folder: str = Form(""), file: UploadFile = File(...)):
    dest_folder = os.path.join(WORK_DIR, folder) if folder else WORK_DIR
    os.makedirs(dest_folder, exist_ok=True)
    
    save_path = os.path.join(dest_folder, file.filename)
    content = await file.read()
    with open(save_path, "wb") as f:
        f.write(content)

    return {"status": "success", "message": f"تم حفظ الملف بنجاح داخل مجلد {folder or 'الرئيسي'}"}

# ----------------- INVOICES API (CRUD + DISK AUTO-SAVE) -----------------

@app.get("/api/dashboard/stats")
def get_dashboard_stats():
    conn = get_connection()
    c = conn.cursor()

    active_filter = "(status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))"
    c.execute(f"SELECT COUNT(*), COALESCE(SUM(net_amount), 0), COALESCE(SUM(total_pieces), 0), COALESCE(SUM(total_area), 0) FROM invoices WHERE {active_filter}")
    inv_count, total_sales, total_pieces, total_area = c.fetchone()

    c.execute("SELECT COUNT(*), COALESCE(SUM(net_amount), 0) FROM invoices WHERE status = 'خارج الحساب'")
    outside_count, outside_total = c.fetchone()

    # Total paid and receivables (overall + separated Clients vs Suppliers, excluding archived accounts)
    c.execute("""
        SELECT COALESCE(SUM(p.amount_egp), 0)
        FROM client_payments p
        LEFT JOIN clients c ON c.name = p.client_name
        WHERE COALESCE(c.account_type, 'client') != 'archived'
          AND COALESCE(p.is_outside, 0) = 0
    """)
    total_paid = c.fetchone()[0]
    total_receivables = round(total_sales - total_paid, 2)

    # Separated Clients (sales/receivables) vs Suppliers (purchases/payables)
    c.execute(f"""
        SELECT
            COALESCE(c.account_type, CASE WHEN i.client_name = 'عيسى' THEN 'supplier' ELSE 'client' END) AS atype,
            COUNT(i.id) AS cnt,
            COALESCE(SUM(i.net_amount), 0) AS amt
        FROM invoices i
        LEFT JOIN clients c ON c.name = i.client_name
        WHERE (i.status IS NULL OR i.status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))
          AND COALESCE(c.account_type, 'client') != 'archived'
        GROUP BY atype
    """)
    inv_by_type = {r["atype"]: (int(r["cnt"] or 0), float(r["amt"] or 0)) for r in c.fetchall()}

    c.execute("""
        SELECT
            COALESCE(c.account_type, CASE WHEN p.client_name = 'عيسى' THEN 'supplier' ELSE 'client' END) AS atype,
            COALESCE(SUM(p.amount_egp), 0) AS paid
        FROM client_payments p
        LEFT JOIN clients c ON c.name = p.client_name
        WHERE COALESCE(c.account_type, 'client') != 'archived'
          AND COALESCE(p.is_outside, 0) = 0
        GROUP BY atype
    """)
    pay_by_type = {r["atype"]: float(r["paid"] or 0) for r in c.fetchall()}

    c.execute("SELECT COALESCE(account_type, 'client') AS atype, COUNT(*) AS cnt FROM clients WHERE COALESCE(account_type, 'client') != 'archived' GROUP BY atype")
    cnt_by_type = {r["atype"]: int(r["cnt"] or 0) for r in c.fetchall()}

    clients_inv_count, clients_sales = inv_by_type.get("client", (0, 0.0))
    suppliers_inv_count, suppliers_purchases = inv_by_type.get("supplier", (0, 0.0))
    clients_paid = round(pay_by_type.get("client", 0.0), 2)
    suppliers_paid = round(pay_by_type.get("supplier", 0.0), 2)
    clients_receivables = round(clients_sales - clients_paid, 2)
    suppliers_payable = round(suppliers_purchases - suppliers_paid, 2)
    net_position = round(clients_receivables - suppliers_payable, 2)

    try:
        c.execute("SELECT COALESCE(SUM(amount), 0) FROM partner_expenses")
        total_expenses = c.fetchone()[0]
    except Exception:
        total_expenses = 0.0

    # Count active (non-archived) clients
    c.execute("SELECT COUNT(*) FROM clients WHERE COALESCE(account_type, 'client') != 'archived'")
    clients_count = c.fetchone()[0]

    archived_names = {r[0] for r in c.execute("SELECT name FROM clients WHERE account_type = 'archived'").fetchall()}

    # Count actual files on disk (excluding archived client folders)
    disk_files_count = 0
    if os.path.exists(WORK_DIR):
        for root, dirs, files in os.walk(WORK_DIR):
            dirs[:] = [d for d in dirs if d not in archived_names]
            disk_files_count += sum(1 for f in files if not f.startswith("~$"))

    c.execute("""
    SELECT ii.material_name, SUM(ii.qty) as total_qty, ROUND(SUM(ii.area), 2) as total_m2, ROUND(SUM(ii.total), 2) as total_revenue
    FROM invoice_items ii
    JOIN invoices inv ON ii.invoice_id = inv.id
    WHERE (inv.status IS NULL OR inv.status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب'))
    GROUP BY ii.material_name
    ORDER BY total_revenue DESC
    LIMIT 6
    """)
    top_materials = [dict(row) for row in c.fetchall()]

    c.execute("""
        SELECT i.*, COALESCE(c.account_type, CASE WHEN i.client_name = 'عيسى' THEN 'supplier' ELSE 'client' END) AS account_type
        FROM invoices i
        LEFT JOIN clients c ON c.name = i.client_name
        WHERE (i.status IS NULL OR i.status != 'متقفلة (أرشيف قديم)')
          AND COALESCE(c.account_type, 'client') != 'archived'
        ORDER BY i.id DESC LIMIT 8
    """)
    recent_invoices = [dict(row) for row in c.fetchall()]

    conn.close()
    return {
        "inv_count": inv_count,
        "total_sales": round(total_sales, 2),
        "total_paid": round(total_paid, 2),
        "total_receivables": total_receivables,
        "clients_inv_count": clients_inv_count,
        "clients_sales": round(clients_sales, 2),
        "clients_paid": clients_paid,
        "clients_receivables": clients_receivables,
        "clients_count_only": cnt_by_type.get("client", 0),
        "suppliers_inv_count": suppliers_inv_count,
        "suppliers_purchases": round(suppliers_purchases, 2),
        "suppliers_paid": suppliers_paid,
        "suppliers_payable": suppliers_payable,
        "suppliers_count_only": cnt_by_type.get("supplier", 0),
        "net_position": net_position,
        "total_expenses": round(total_expenses, 2),
        "outside_count": outside_count,
        "outside_total": round(outside_total, 2),
        "total_pieces": int(total_pieces),
        "total_area": round(total_area, 2),
        "clients_count": clients_count,
        "disk_files_count": disk_files_count,
        "top_materials": top_materials,
        "recent_invoices": recent_invoices
    }

@app.get("/api/invoices")
def get_invoices(client: Optional[str] = None, search: Optional[str] = None, account_type: Optional[str] = None):
    conn = get_connection()
    c = conn.cursor()
    query = """
        SELECT i.*, COALESCE(c.account_type, CASE WHEN i.client_name = 'عيسى' THEN 'supplier' ELSE 'client' END) AS account_type
        FROM invoices i
        LEFT JOIN clients c ON c.name = i.client_name
        WHERE (i.status IS NULL OR i.status != 'متقفلة (أرشيف قديم)')
          AND COALESCE(c.account_type, 'client') != 'archived'
    """
    params = []
    if client:
        query += " AND i.client_name = ?"
        params.append(client)
    if account_type in ("client", "supplier"):
        query += " AND COALESCE(c.account_type, CASE WHEN i.client_name = 'عيسى' THEN 'supplier' ELSE 'client' END) = ?"
        params.append(account_type)
    if search:
        query += " AND (i.invoice_no LIKE ? OR i.client_name LIKE ? OR i.driver_name LIKE ?)"
        wild = f"%{search}%"
        params.extend([wild, wild, wild])
    query += " ORDER BY i.id DESC"
    c.execute(query, params)
    invoices = [dict(row) for row in c.fetchall()]
    conn.close()
    return invoices

@app.get("/api/invoices/{invoice_id}")
def get_invoice_detail(invoice_id: int):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    inv = c.fetchone()
    if not inv:
        conn.close()
        raise HTTPException(status_code=404, detail="Invoice not found")
    
    invoice = dict(inv)
    c.execute("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY row_index ASC, id ASC", (invoice_id,))
    items = [dict(row) for row in c.fetchall()]
    
    c.execute("SELECT * FROM invoice_attachments WHERE invoice_id = ?", (invoice_id,))
    attachments = [dict(row) for row in c.fetchall()]

    c.execute("SELECT phone FROM clients WHERE name = ?", (invoice["client_name"],))
    cl = c.fetchone()
    client_phone = cl["phone"] if cl and cl["phone"] else ""

    conn.close()

    invoice["items"] = items
    invoice["attachments"] = attachments
    invoice["client_phone"] = client_phone
    invoice["truck_summary"] = calculate_truck_summary(items)
    return invoice

@app.post("/api/invoices")
def create_invoice(data: InvoiceCreateModel):
    conn = get_connection()
    c = conn.cursor()

    computed_items = []
    tot_qty = 0
    tot_area = 0
    tot_amount = 0

    for idx, it in enumerate(data.items, start=1):
        q = float(it.qty or 0)
        l = float(it.length or 0)
        w = float(it.width or 0)
        is_free = bool(it.is_free)
        p = 0.0 if is_free else float(it.price or 0)
        ar = round(q * l * w, 4) if (q > 0 and l > 0 and w > 0) else float(it.area or 0)
        line_tot = 0.0 if is_free else round(ar * p, 2)

        tot_qty += q
        tot_area += ar
        tot_amount += line_tot

        note = it.notes or ""
        if is_free and "فري" not in note:
            note = ("فري (مجاني) " + note).strip()

        computed_items.append({
            "package_no": it.package_no or "",
            "block_no": it.block_no or "",
            "material_name": it.material_name,
            "qty": q,
            "length": l,
            "width": w,
            "area": ar,
            "price": p,
            "total": line_tot,
            "is_free": 1 if is_free else 0,
            "notes": note,
            "row_index": idx
        })

    net_amt = round(tot_amount - (data.discount or 0), 2)
    rem_amt = round(net_amt - (data.paid_amount or 0), 2)

    assert_period_open(data.invoice_date, conn=conn)
    inv_currency = (data.currency or "EGP").strip() or "EGP"
    inv_rate = float(data.exchange_rate or 1.0)
    inv_group = (data.account_group or "main").strip() or "main"
    inv_status = "خارج الحساب" if (inv_group == "outside" or (data.status or "").strip() == "خارج الحساب") else (data.status or "معتمدة")
    try:
        c.execute("""
        INSERT INTO invoices (
            invoice_no, invoice_date, client_name, driver_name, car_no,
            loading_place, supervisor, total_pieces, total_area, total_amount,
            discount, net_amount, paid_amount, remaining_amount, currency, exchange_rate, account_group, status, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data.invoice_no, data.invoice_date, data.client_name, data.driver_name, data.car_no,
            data.loading_place, data.supervisor, tot_qty, round(tot_area, 3), tot_amount,
            data.discount, net_amt, data.paid_amount, rem_amt, inv_currency, inv_rate, inv_group, inv_status, data.notes
        ))
        inv_id = c.lastrowid

        for it in computed_items:
            c.execute("""
            INSERT INTO invoice_items (
                invoice_id, row_index, package_no, block_no, material_name,
                qty, length, width, area, price, total, is_free, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                inv_id, it["row_index"], it["package_no"], it["block_no"], it["material_name"],
                it["qty"], it["length"], it["width"], it["area"], it["price"], it["total"], it["is_free"], it["notes"]
            ))

        c.execute("INSERT OR IGNORE INTO clients (name) VALUES (?)", (data.client_name,))

        if data.paid_amount and data.paid_amount > 0:
            c.execute("""
            INSERT INTO client_payments (client_name, invoice_id, payment_date, amount, amount_egp, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """, (data.client_name, inv_id, data.invoice_date, data.paid_amount, data.paid_amount, f"دفعة نقدية مع الفاتورة رقم {data.invoice_no}"))

        log_audit("create", "invoice", inv_id, f"إنشاء فاتورة {data.invoice_no} للعميل {data.client_name} ({net_amt:,.2f} {inv_currency})", conn=conn)
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.close()
        raise HTTPException(status_code=400, detail=f"رقم الفاتورة موجود مسبقاً أو هناك خطأ في البيانات: {str(e)}")
    finally:
        conn.close()

    # AUTO-SAVE DIRECTLY INTO CLIENT FOLDER ON HARD DISK (I:\خالي أحمد جلال\<client_name>)
    full_inv_dict = {
        "invoice_no": data.invoice_no,
        "invoice_date": data.invoice_date,
        "client_name": data.client_name,
        "driver_name": data.driver_name,
        "car_no": data.car_no,
        "loading_place": data.loading_place,
        "supervisor": data.supervisor,
        "discount": data.discount or 0,
        "net_amount": net_amt,
        "notes": data.notes or "",
        "status": "نشطة",
        "items": computed_items
    }
    saved_path = save_invoice_to_client_folder(full_inv_dict)

    # AUTO-SYNC CLIENT MASTER STATEMENT EXCEL + PDF ON DISK AND BUNDLED FILES
    _sync_client_files_after_payment(data.client_name)

    return {
        "status": "success", 
        "invoice_id": inv_id, 
        "invoice_no": data.invoice_no,
        "saved_to_disk": saved_path
    }

# EDIT INVOICE AT ANY TIME (AND AUTO-UPDATE DISK FILE)
@app.put("/api/invoices/{invoice_id}")
def update_invoice(invoice_id: int, data: InvoiceCreateModel):
    conn = get_connection()
    c = conn.cursor()

    c.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    existing = c.fetchone()
    if not existing:
        conn.close()
        raise HTTPException(status_code=404, detail="الفاتورة غير موجودة")

    computed_items = []
    tot_qty = 0
    tot_area = 0
    tot_amount = 0

    for idx, it in enumerate(data.items, start=1):
        q = float(it.qty or 0)
        l = float(it.length or 0)
        w = float(it.width or 0)
        is_free = bool(it.is_free)
        p = 0.0 if is_free else float(it.price or 0)
        ar = round(q * l * w, 4) if (q > 0 and l > 0 and w > 0) else float(it.area or 0)
        line_tot = 0.0 if is_free else round(ar * p, 2)

        tot_qty += q
        tot_area += ar
        tot_amount += line_tot

        note = it.notes or ""
        if is_free and "فري" not in note:
            note = ("فري (مجاني) " + note).strip()

        computed_items.append({
            "package_no": it.package_no or "",
            "block_no": it.block_no or "",
            "material_name": it.material_name,
            "qty": q,
            "length": l,
            "width": w,
            "area": ar,
            "price": p,
            "total": line_tot,
            "is_free": 1 if is_free else 0,
            "notes": note,
            "row_index": idx
        })

    net_amt = round(tot_amount - (data.discount or 0), 2)
    rem_amt = round(net_amt - (data.paid_amount or 0), 2)

    try:
        c.execute("""
        UPDATE invoices SET
            invoice_no = ?, invoice_date = ?, client_name = ?, driver_name = ?, car_no = ?,
            loading_place = ?, supervisor = ?, total_pieces = ?, total_area = ?, total_amount = ?,
            discount = ?, net_amount = ?, paid_amount = ?, remaining_amount = ?, notes = ?
        WHERE id = ?
        """, (
            data.invoice_no, data.invoice_date, data.client_name, data.driver_name, data.car_no,
            data.loading_place, data.supervisor, tot_qty, round(tot_area, 3), tot_amount,
            data.discount, net_amt, data.paid_amount, rem_amt, data.notes, invoice_id
        ))

        c.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
        for it in computed_items:
            c.execute("""
            INSERT INTO invoice_items (
                invoice_id, row_index, package_no, block_no, material_name,
                qty, length, width, area, price, total, is_free, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                invoice_id, it["row_index"], it["package_no"], it["block_no"], it["material_name"],
                it["qty"], it["length"], it["width"], it["area"], it["price"], it["total"], it["is_free"], it["notes"]
            ))

        c.execute("INSERT OR IGNORE INTO clients (name) VALUES (?)", (data.client_name,))

        # Payments are ledger events, not invoice fields. Preserve the payment
        # history when invoice details or the displayed paid amount are edited.

        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.close()
        raise HTTPException(status_code=400, detail=f"خطأ أثناء تعديل الفاتورة: {str(e)}")
    finally:
        conn.close()

    # AUTO-UPDATE DIRECTLY IN CLIENT FOLDER ON HARD DISK
    full_inv_dict = {
        "invoice_no": data.invoice_no,
        "invoice_date": data.invoice_date,
        "client_name": data.client_name,
        "driver_name": data.driver_name,
        "car_no": data.car_no,
        "loading_place": data.loading_place,
        "supervisor": data.supervisor,
        "discount": data.discount or 0,
        "net_amount": net_amt,
        "notes": data.notes or "",
        "status": existing["status"] if "status" in existing.keys() else "نشطة",
        "items": computed_items
    }
    saved_path = save_invoice_to_client_folder(full_inv_dict)

    # AUTO-SYNC CLIENT MASTER STATEMENT EXCEL + PDF ON DISK AND BUNDLED FILES
    _sync_client_files_after_payment(data.client_name)

    return {
        "status": "success", 
        "invoice_id": invoice_id, 
        "invoice_no": data.invoice_no, 
        "saved_to_disk": saved_path,
        "message": "تم تعديل الفاتورة وتحديث ملف الإكسيل في مجلد العميل بنجاح"
    }

@app.delete("/api/invoices/{invoice_id}")
def delete_invoice(invoice_id: int):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT client_name FROM invoices WHERE id = ?", (invoice_id,))
    inv = c.fetchone()
    client_name = inv["client_name"] if inv else None

    c.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
    c.execute("DELETE FROM client_payments WHERE invoice_id = ?", (invoice_id,))
    c.execute("DELETE FROM invoice_attachments WHERE invoice_id = ?", (invoice_id,))
    c.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
    conn.commit()
    conn.close()

    if client_name:
        _sync_client_files_after_payment(client_name)

    return {"status": "success", "message": "تم حذف الفاتورة بنجاح"}

@app.get("/api/invoices/{invoice_id}/export-excel")
def export_invoice_excel(invoice_id: int):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    inv = c.fetchone()
    if not inv:
        conn.close()
        raise HTTPException(status_code=404, detail="Invoice not found")
    invoice_dict = dict(inv)

    c.execute("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY row_index ASC", (invoice_id,))
    invoice_dict["items"] = [dict(row) for row in c.fetchall()]
    conn.close()

    clean_no = re.sub(r'[\s/\\:*?"<>|]+', '_', invoice_dict['invoice_no']).strip('_')
    filename = f"Invoice_{clean_no}_{invoice_dict['invoice_date']}.xlsx"
    out_file = os.path.join(EXPORTS_DIR, filename)
    os.makedirs(EXPORTS_DIR, exist_ok=True)
    create_invoice_excel(invoice_dict, out_file)

    encoded_filename = urllib.parse.quote(f"فاتورة_{clean_no}.xlsx")
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    return FileResponse(out_file, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers=headers)

@app.get("/api/invoices/{invoice_id}/export-pdf")
@app.get("/invoices/{invoice_id}/export-pdf")
@app.get("/api/invoices/{invoice_id}/pdf")
@app.get("/invoices/{invoice_id}/pdf")
def export_invoice_pdf_endpoint(invoice_id: int, download: bool = False):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    inv = c.fetchone()
    if not inv:
        conn.close()
        raise HTTPException(status_code=404, detail="Invoice not found")
    invoice_dict = dict(inv)

    c.execute("SELECT account_type FROM clients WHERE name = ?", (invoice_dict.get("client_name"),))
    cl_row = c.fetchone()
    invoice_dict["account_type"] = (cl_row["account_type"] if cl_row and cl_row["account_type"] else ("supplier" if invoice_dict.get("client_name") == "عيسى" else "client"))

    c.execute("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY row_index ASC", (invoice_id,))
    invoice_dict["items"] = [dict(row) for row in c.fetchall()]
    conn.close()

    clean_no = re.sub(r'[\s/\\:*?"<>|]+', '_', invoice_dict['invoice_no']).strip('_')
    filename = f"Invoice_{clean_no}_{invoice_dict['invoice_date']}.pdf"
    out_file = os.path.join(EXPORTS_DIR, filename)
    os.makedirs(EXPORTS_DIR, exist_ok=True)
    generate_invoice_pdf(invoice_dict, out_file)

    disposition = "attachment" if download else "inline"
    encoded_filename = urllib.parse.quote(f"فاتورة_{clean_no}.pdf")
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{encoded_filename}",
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    return FileResponse(out_file, media_type="application/pdf", headers=headers)


@app.post("/api/invoices/export-pdf-direct")
@app.post("/invoices/export-pdf-direct")
def export_invoice_pdf_direct(data: InvoiceCreateModel):
    invoice_dict = data.dict()
    items = []
    tot_qty = 0
    tot_area = 0
    tot_amount = 0
    for idx, it in enumerate(data.items, start=1):
        d = it.dict() if hasattr(it, 'dict') else dict(it)
        q = float(d.get('qty') or 0)
        l = float(d.get('length') or 0)
        w = float(d.get('width') or 0)
        is_free = bool(d.get('is_free'))
        p = 0.0 if is_free else float(d.get('price') or 0)
        ar = round(q * l * w, 4) if (q > 0 and l > 0 and w > 0) else float(d.get('area') or 0)
        line_tot = 0.0 if is_free else round(ar * p, 2)
        d['qty'] = q
        d['length'] = l
        d['width'] = w
        d['area'] = ar
        d['price'] = p
        d['total'] = line_tot
        d['row_index'] = idx
        tot_qty += q
        tot_area += ar
        tot_amount += line_tot
        items.append(d)
    
    invoice_dict['items'] = items
    invoice_dict['total_pieces'] = tot_qty
    invoice_dict['total_area'] = round(tot_area, 3)
    invoice_dict['total_amount'] = tot_amount
    net_amount = round(tot_amount - (data.discount or 0), 2)
    invoice_dict['net_amount'] = net_amount
    invoice_dict['remaining_amount'] = round(net_amount - (data.paid_amount or 0), 2)

    clean_no = re.sub(r'[\s/\\:*?"<>|]+', '_', invoice_dict['invoice_no']).strip('_')
    filename = f"Invoice_{clean_no}_{invoice_dict['invoice_date']}.pdf"
    out_file = os.path.join(EXPORTS_DIR, filename)
    os.makedirs(EXPORTS_DIR, exist_ok=True)
    generate_invoice_pdf(invoice_dict, out_file)

    encoded_filename = urllib.parse.quote(f"فاتورة_{clean_no}.pdf")
    headers = {
        "Content-Disposition": f"inline; filename*=UTF-8''{encoded_filename}",
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    return FileResponse(out_file, media_type="application/pdf", headers=headers)

@app.post("/api/invoices/export-excel-direct")
@app.post("/invoices/export-excel-direct")
def export_invoice_excel_direct(data: InvoiceCreateModel):
    invoice_dict = data.dict()
    items = []
    tot_qty = 0
    tot_area = 0
    tot_amount = 0
    for idx, it in enumerate(data.items, start=1):
        d = it.dict() if hasattr(it, 'dict') else dict(it)
        q = float(d.get('qty') or 0)
        l = float(d.get('length') or 0)
        w = float(d.get('width') or 0)
        is_free = bool(d.get('is_free'))
        p = 0.0 if is_free else float(d.get('price') or 0)
        ar = round(q * l * w, 4) if (q > 0 and l > 0 and w > 0) else float(d.get('area') or 0)
        line_tot = 0.0 if is_free else round(ar * p, 2)
        d['qty'] = q
        d['length'] = l
        d['width'] = w
        d['area'] = ar
        d['price'] = p
        d['total'] = line_tot
        d['row_index'] = idx
        tot_qty += q
        tot_area += ar
        tot_amount += line_tot
        items.append(d)
    
    invoice_dict['items'] = items
    invoice_dict['total_pieces'] = tot_qty
    invoice_dict['total_area'] = round(tot_area, 3)
    invoice_dict['total_amount'] = tot_amount
    net_amount = round(tot_amount - (data.discount or 0), 2)
    invoice_dict['net_amount'] = net_amount
    invoice_dict['remaining_amount'] = round(net_amount - (data.paid_amount or 0), 2)

    clean_no = re.sub(r'[\s/\\:*?"<>|]+', '_', invoice_dict['invoice_no']).strip('_')
    filename = f"Invoice_{clean_no}_{invoice_dict['invoice_date']}.xlsx"
    out_file = os.path.join(EXPORTS_DIR, filename)
    os.makedirs(EXPORTS_DIR, exist_ok=True)
    create_invoice_excel(invoice_dict, out_file)

    encoded_filename = urllib.parse.quote(f"فاتورة_{clean_no}.xlsx")
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    return FileResponse(out_file, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers=headers)

@app.get("/api/invoices/{invoice_id}/whatsapp-link")
def get_whatsapp_link(invoice_id: int, phone: Optional[str] = None):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    inv = c.fetchone()
    if not inv:
        conn.close()
        raise HTTPException(status_code=404, detail="Invoice not found")
    
    if not phone:
        c.execute("SELECT phone FROM clients WHERE name = ?", (inv["client_name"],))
        cl = c.fetchone()
        phone = cl["phone"] if cl and cl["phone"] else ""
    conn.close()

    clean_phone = re.sub(r"[^\d]", "", phone or "")
    if clean_phone.startswith("0"):
        clean_phone = "20" + clean_phone[1:]

    msg = (
        f"📄 *فاتورة توريد رخام وجرانيت*\n"
        f"السلام عليكم يا حاج {inv['client_name']}\n"
        f"مرفق تفاصيل الفاتورة رقم: *{inv['invoice_no']}*\n"
        f"📅 *التاريخ:* {inv['invoice_date']}\n"
        f"🚛 *السيارة:* {inv['car_no'] or '-'} | *السائق:* {inv['driver_name'] or '-'}\n"
        f"📦 *إجمالي عدد الطاولات:* {inv['total_pieces']} قطعة\n"
        f"📐 *إجمالي المسطح:* {inv['total_area']} م٢\n"
        f"💰 *إجمالي الفاتورة:* {inv['net_amount']:,.2f} ج.م\n"
        f"💵 *المسدد:* {inv['paid_amount']:,.2f} ج.م\n"
        f"⚖️ *المتبقي المستحق:* {inv['remaining_amount']:,.2f} ج.م\n"
        f"-------------------------------\n"
        f"تحياتنا لكم ونتشرف دائماً بالتعامل معكم."
    )

    encoded = urllib.parse.quote(msg)
    wa_url = f"https://api.whatsapp.com/send?phone={clean_phone}&text={encoded}"
    return {"url": wa_url, "message": msg, "phone": clean_phone}

# ----------------- ATTACHMENTS (PHOTOS / RECEIPTS) -----------------

@app.post("/api/invoices/{invoice_id}/attachments")
async def upload_attachment(invoice_id: int, file: UploadFile = File(...), caption: Optional[str] = Form("")):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT client_name FROM invoices WHERE id = ?", (invoice_id,))
    inv = c.fetchone()
    client_name = inv["client_name"] if inv else ""

    ext = os.path.splitext(file.filename)[1].lower()
    save_name = f"inv_{invoice_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"
    save_path = os.path.join(UPLOADS_DIR, save_name)

    content = await file.read()
    with open(save_path, "wb") as f:
        f.write(content)

    c.execute("""
    INSERT INTO invoice_attachments (invoice_id, client_name, file_path, file_name, file_type, caption)
    VALUES (?, ?, ?, ?, ?, ?)
    """, (invoice_id, client_name, save_name, file.filename, file.content_type, caption))
    att_id = c.lastrowid
    conn.commit()
    conn.close()

    return {"status": "success", "attachment_id": att_id, "file_name": file.filename, "url": f"/uploads/{save_name}"}

@app.get("/uploads/{filename}")
def serve_upload(filename: str):
    fpath = os.path.join(UPLOADS_DIR, filename)
    if not os.path.exists(fpath):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(fpath)

# ----------------- SMART ORDER / AI VISION + TEXT PARSER -----------------

class AiSettingsModel(BaseModel):
    api_key: Optional[str] = ""
    provider: Optional[str] = "auto"

@app.get("/api/ai/settings")
def get_ai_settings_endpoint():
    from ai_order_parser import get_ai_status_summary
    return get_ai_status_summary()

@app.post("/api/ai/settings")
def save_ai_settings_endpoint(data: AiSettingsModel):
    from ai_order_parser import save_ai_settings, get_ai_status_summary
    if not IS_VERCEL:
        save_ai_settings(api_key=data.api_key or "", provider=data.provider or "auto")
    status = get_ai_status_summary()
    if data.api_key and not status["configured"]:
        k = data.api_key.strip()
        status = {
            "configured": True,
            "provider": "gemini" if (k.startswith("AIza") or k.startswith("AQ.")) else (data.provider or "openai"),
            "masked_key": k[:4] + "••••" + k[-4:] if len(k) >= 10 else "••••••"
        }
    return {"status": "success", **status}

@app.post("/api/orders/parse-smart")
async def parse_smart_order_endpoint(
    instructions: str = Form(""),
    ai_api_key: str = Form(""),
    ai_provider: str = Form("auto"),
    image: Optional[UploadFile] = File(None),
):
    from ai_order_parser import parse_smart_order

    conn = get_connection()
    c = conn.cursor()
    known_clients = [r["name"] for r in c.execute("SELECT name FROM clients ORDER BY name ASC").fetchall()]
    known_materials = {r["name"]: r["default_price"] for r in c.execute("SELECT name, default_price FROM materials").fetchall()}
    conn.close()

    image_bytes = None
    if image is not None and image.filename:
        image_bytes = await image.read()
        if not image_bytes:
            image_bytes = None

    if not image_bytes and not (instructions or "").strip():
        raise HTTPException(status_code=400, detail="يرجى رفع صورة أو كتابة تعليمات ومقاسات أولاً")

    return parse_smart_order(
        instructions=instructions or "",
        image_bytes=image_bytes,
        known_clients=known_clients,
        known_materials=known_materials,
        override_api_key=ai_api_key or "",
        override_provider=ai_provider or "auto",
    )

@app.post("/api/orders/parse-text")
def parse_order_text(order: ParseOrderTextModel):
    lines = order.text.strip().split("\n")
    items = []
    
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT name, default_price FROM materials")
    known_materials = {r["name"]: r["default_price"] for r in c.fetchall()}
    conn.close()

    for line in lines:
        line = line.strip()
        if not line or len(line) < 3:
            continue
        
        is_free = bool(re.search(r"(فري|هدية|مجاني|عينات|بلاش)", line))
        nums = [float(n) for n in re.findall(r"\b\d+(?:\.\d+)?\b", line)]
        
        qty = 0
        length = 0
        width = 0
        price = 0

        if len(nums) >= 3:
            qty = nums[0]
            length = nums[1]
            width = nums[2]
            if len(nums) >= 4 and not is_free:
                price = nums[3]

        mat_name = "رخام / جرانيت"
        for km, default_p in known_materials.items():
            first_word = km.split()[0]
            if first_word in line or km in line:
                mat_name = km
                if price == 0 and not is_free:
                    price = default_p
                break

        if qty > 0:
            area = round(qty * length * width, 4) if (length > 0 and width > 0) else 0
            total = 0.0 if is_free else round(area * price, 2)
            items.append({
                "package_no": "",
                "block_no": "",
                "material_name": mat_name,
                "qty": qty,
                "length": length,
                "width": width,
                "area": area,
                "price": price,
                "total": total,
                "is_free": is_free,
                "notes": "تم التفكيك آلياً" + (" (فري)" if is_free else "")
            })

    return {"status": "success", "parsed_items": items}

# ----------------- CLIENTS (STANDALONE PROFILES) -----------------

@app.get("/api/clients")
def get_clients():
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
    SELECT
        c.*,
        COALESCE(inv.invoices_count, 0) AS invoices_count,
        ROUND(COALESCE(inv.total_invoiced, 0), 2) AS total_invoiced,
        COALESCE(inv.total_pieces_count, 0) AS total_pieces_count,
        ROUND(COALESCE(inv.total_area_sum, 0), 2) AS total_area_sum,
        COALESCE(inv.outside_count, 0) AS outside_count,
        ROUND(COALESCE(inv.outside_invoiced, 0), 2) AS outside_total_invoiced,
        ROUND(COALESCE(pay_out.outside_paid, 0), 2) AS outside_total_paid,
        ROUND(COALESCE(inv.outside_invoiced, 0) - COALESCE(pay_out.outside_paid, 0), 2) AS outside_net_remaining,
        COALESCE(pay.payments_count, 0) AS payments_count,
        ROUND(COALESCE(pay.total_paid, 0), 2) AS total_paid,
        ROUND(COALESCE(inv.total_invoiced, 0) - COALESCE(pay.total_paid, 0), 2) AS net_remaining,
        ROUND(COALESCE(inv.total_invoiced, 0) + COALESCE(inv.outside_invoiced, 0), 2) AS combined_total_invoiced,
        ROUND(COALESCE(pay.total_paid, 0) + COALESCE(pay_out.outside_paid, 0), 2) AS combined_total_paid,
        ROUND((COALESCE(inv.total_invoiced, 0) + COALESCE(inv.outside_invoiced, 0)) - (COALESCE(pay.total_paid, 0) + COALESCE(pay_out.outside_paid, 0)), 2) AS combined_net_remaining
    FROM clients c
    LEFT JOIN (
        SELECT
            client_name,
            SUM(CASE WHEN status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب') THEN 1 ELSE 0 END) AS invoices_count,
            SUM(CASE WHEN status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب') THEN net_amount ELSE 0 END) AS total_invoiced,
            SUM(CASE WHEN status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب') THEN total_pieces ELSE 0 END) AS total_pieces_count,
            SUM(CASE WHEN status IS NULL OR status NOT IN ('متقفلة (أرشيف قديم)', 'خارج الحساب') THEN total_area ELSE 0 END) AS total_area_sum,
            SUM(CASE WHEN status = 'خارج الحساب' THEN 1 ELSE 0 END) AS outside_count,
            SUM(CASE WHEN status = 'خارج الحساب' THEN net_amount ELSE 0 END) AS outside_invoiced
        FROM invoices
        GROUP BY client_name
    ) inv ON c.name = inv.client_name
    LEFT JOIN (
        SELECT
            client_name,
            COUNT(*) AS payments_count,
            COALESCE(SUM(amount_egp), 0) AS total_paid
        FROM client_payments
        WHERE COALESCE(is_outside, 0) = 0
        GROUP BY client_name
    ) pay ON c.name = pay.client_name
    LEFT JOIN (
        SELECT
            client_name,
            COALESCE(SUM(amount_egp), 0) AS outside_paid
        FROM client_payments
        WHERE COALESCE(is_outside, 0) = 1
        GROUP BY client_name
    ) pay_out ON c.name = pay_out.client_name
    WHERE COALESCE(c.account_type, 'client') != 'archived'
    ORDER BY net_remaining DESC, total_invoiced DESC, c.name ASC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

@app.post("/api/clients")
def create_client(client: ClientCreateModel):
    acct_type = "supplier" if (client.account_type or "").strip().lower() == "supplier" else "client"
    clean_name = (client.name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="يرجى إدخال اسم الحساب")

    conn = get_connection()
    c = conn.cursor()
    try:
        c.execute("""
        INSERT INTO clients (name, phone, address, opening_balance, account_type, notes)
        VALUES (?, ?, ?, ?, ?, ?)
        """, (clean_name, client.phone, client.address, client.opening_balance, acct_type, client.notes))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="هذا الاسم مسجل بالفعل")
    conn.close()

    # Auto-create physical folder on local disk
    if not IS_VERCEL and os.path.exists(WORK_DIR):
        try:
            safe_name = re.sub(r'[\\/*?:"<>|]', "", clean_name)
            os.makedirs(os.path.join(WORK_DIR, safe_name), exist_ok=True)
        except Exception:
            pass

    role_ar = "المورد" if acct_type == "supplier" else "العميل"
    return {"status": "success", "account_type": acct_type, "message": f"تمت إضافة {role_ar} بنجاح"}

@app.put("/api/clients/{client_name}/type")
def update_client_account_type(client_name: str, data: AccountTypeUpdateModel):
    acct_type = "supplier" if (data.account_type or "").strip().lower() == "supplier" else "client"
    conn = get_connection()
    c = conn.cursor()
    c.execute("UPDATE clients SET account_type = ? WHERE name = ?", (acct_type, client_name))
    if c.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="الحساب غير موجود")
    conn.commit()
    conn.close()
    _sync_client_files_after_payment(client_name)
    role_ar = "مورد" if acct_type == "supplier" else "عميل"
    return {"status": "success", "account_type": acct_type, "message": f"تم تحديث تصنيف {client_name} إلى ({role_ar}) بنجاح"}

@app.get("/api/clients/{client_name}/whatsapp-statement")
def get_client_whatsapp_statement(client_name: str):
    stmt = get_client_statement(client_name)
    is_sup = stmt.get("account_type") == "supplier"
    role_title = "كشف حساب المورد" if is_sup else "كشف حساب العميل"
    inv_lbl = "إجمالي التوريدات" if is_sup else "إجمالي الفواتير المعتمدة"
    rem_lbl = f"صافي المتبقي لـ {client_name}" if is_sup else "صافي المتبقي المستحق"
    today_str = datetime.now().strftime("%Y/%m/%d")

    lines = [
        f"*القرش للرخام والجرانيت*",
        f"*{role_title}: {client_name}*",
        f"التاريخ: {today_str}",
        "————————————",
        f"• عدد الفواتير المعتمدة: {len(stmt['active_invoices'])}",
        f"• {inv_lbl}: {stmt['total_active_invoices']:,.2f} ج.م",
        f"• إجمالي المسدد (الواصل): {stmt['total_payments']:,.2f} ج.م",
        f"• *{rem_lbl}: {stmt['net_remaining']:,.2f} ج.م*",
    ]
    if stmt.get("outside_account_invoices"):
        out_inv_tot = stmt.get("outside_total_invoices", 0)
        out_pay_tot = stmt.get("outside_total_payments", 0)
        out_rem = stmt.get("outside_net_remaining", 0)
        if out_pay_tot > 0:
            lines.append(f"*(حساب منفصل خارج الحساب — {len(stmt['outside_account_invoices'])} فاتورة: إجمالي {out_inv_tot:,.2f} ج | واصل {out_pay_tot:,.2f} ج | متبقي {out_rem:,.2f} ج)*")
        else:
            lines.append(f"*(ملاحظة: توجد {len(stmt['outside_account_invoices'])} فاتورة منفصلة خارج الحساب غير مضافة على الرصيد)*")
    lines.append("————————————")
    lines.append("مع تحيات إدارة القرش للرخام والجرانيت")

    msg = "\n".join(lines)
    raw_phone = re.sub(r"\D", "", stmt.get("phone") or "")
    if raw_phone in ("01000000001", "01000000000"):
        raw_phone = ""
    if raw_phone.startswith("0") and len(raw_phone) == 11:
        raw_phone = "2" + raw_phone
    wa_url = f"https://wa.me/{raw_phone}?text={urllib.parse.quote(msg)}" if raw_phone else f"https://wa.me/?text={urllib.parse.quote(msg)}"
    return {"url": wa_url, "message": msg, "phone": raw_phone}

@app.get("/api/clients/{client_name}/statement")
@app.get("/clients/{client_name}/statement")
def get_client_statement(client_name: str):
    conn = get_connection()
    c = conn.cursor()

    c.execute("SELECT * FROM clients WHERE name = ?", (client_name,))
    cl = c.fetchone()

    # Get invoices for this client independently
    c.execute("SELECT id, invoice_no, invoice_date, total_pieces, total_area, net_amount, paid_amount, remaining_amount, notes, status FROM invoices WHERE client_name = ? AND status != 'متقفلة (أرشيف قديم)' ORDER BY id ASC", (client_name,))
    invoices = [dict(r) for r in c.fetchall()]

    # Separate active invoices from closed/archived invoices and outside account invoices
    active_invoices = [inv for inv in invoices if "متقفلة" not in (inv.get("status") or "") and "خارج الحساب" not in (inv.get("status") or "")]
    archived_invoices = [inv for inv in invoices if "متقفلة" in (inv.get("status") or "")]
    outside_account_invoices = [inv for inv in invoices if "خارج الحساب" in (inv.get("status") or "")]

    # Get main-account and outside-account payments separately
    c.execute("SELECT id, invoice_id, payment_date, amount, currency, exchange_rate, amount_egp, payment_method, COALESCE(is_outside, 0) AS is_outside, notes FROM client_payments WHERE client_name = ? ORDER BY payment_date ASC, id ASC", (client_name,))
    all_payments = [dict(r) for r in c.fetchall()]
    payments = [p for p in all_payments if not p.get("is_outside")]
    outside_account_payments = [p for p in all_payments if p.get("is_outside")]

    conn.close()

    total_active_invoices = round(sum(inv["net_amount"] for inv in active_invoices), 2)
    total_payments = round(sum(p["amount_egp"] for p in payments), 2)
    net_remaining = round(total_active_invoices - total_payments, 2)

    outside_total_invoices = round(sum(inv["net_amount"] for inv in outside_account_invoices), 2)
    outside_total_payments = round(sum(p["amount_egp"] for p in outside_account_payments), 2)
    outside_net_remaining = round(outside_total_invoices - outside_total_payments, 2)

    acct_type = (cl["account_type"] if cl and "account_type" in cl.keys() and cl["account_type"] else ("supplier" if client_name == "عيسى" else "client"))
    return {
        "client_name": client_name,
        "account_type": acct_type,
        "phone": cl["phone"] if cl else "",
        "notes": cl["notes"] if cl else "",
        "total_active_invoices": total_active_invoices,
        "total_payments": total_payments,
        "net_remaining": net_remaining,
        "invoices": invoices,
        "active_invoices": active_invoices,
        "archived_invoices": archived_invoices,
        "outside_account_invoices": outside_account_invoices,
        "outside_account_payments": outside_account_payments,
        "outside_total_invoices": outside_total_invoices,
        "outside_total_payments": outside_total_payments,
        "outside_net_remaining": outside_net_remaining,
        "combined_total_invoices": round(total_active_invoices + outside_total_invoices, 2),
        "combined_total_payments": round(total_payments + outside_total_payments, 2),
        "combined_net_remaining": round(net_remaining + outside_net_remaining, 2),
        "payments": payments
    }

@app.get("/api/special-files/{client_name}/download")
@app.get("/special-files/{client_name}/download")
def download_special_file(client_name: str):
    mapping = {
        "الحاج صلاح": ("الحاج صلاح", "حساب الحاج صلاح - النسخة المطورة 2026.xlsx"),
        "أحمد رضا": ("أحمد رضا", "حساب احمد رضا - النسخة المطورة 2026.xlsx"),
        "أدهم": ("أدهم", "ملف أدهم الشامل - النسخة المطورة 2026.xlsx"),
        "صديق جعفر": ("صديق جعفر", "حساب صديق جعفر - النسخة المطورة 2026.xlsx"),
        "عيسى": ("عيسى", "حساب عيسى.xlsx")
    }
    if client_name in mapping:
        folder, filename = mapping[client_name]
    else:
        folder = client_name
        filename = f"حساب {client_name} - النسخة المطورة 2026.xlsx"
    filepath = os.path.join(WORK_DIR, folder, filename)
    if not os.path.exists(filepath):
        bundled = os.path.join(BASE_DIR, "bundled_files", folder, filename)
        if os.path.exists(bundled):
            filepath = bundled
    if not os.path.exists(filepath):
        try:
            from client_statement_sync import sync_client_statement_excel
            sync_client_statement_excel(client_name)
        except Exception:
            pass
    if os.path.exists(filepath):
        return FileResponse(filepath, filename=filename, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    raise HTTPException(status_code=404, detail="الملف غير موجود")

@app.get("/api/clients/{client_name}/statement/pdf")
@app.get("/clients/{client_name}/statement/pdf")
@app.get("/api/special-files/{client_name}/download-pdf")
def download_client_statement_pdf(client_name: str, download: bool = False):
    conn = get_connection()
    try:
        pdf_bytes = generate_client_statement_pdf(client_name, conn=conn)
    finally:
        conn.close()

    pdf_name = "حساب عيسى.pdf" if client_name == "عيسى" else f"كشف حساب {client_name}.pdf"

    # In local environment, also persist directly to client's folder and bundled_files
    if not IS_VERCEL:
        try:
            local_dir = os.path.join(WORK_DIR, client_name)
            if os.path.exists(local_dir):
                with open(os.path.join(local_dir, pdf_name), "wb") as f:
                    f.write(pdf_bytes)
            bundled_c_dir = os.path.join(BASE_DIR, "bundled_files", client_name)
            if os.path.exists(bundled_c_dir):
                with open(os.path.join(bundled_c_dir, pdf_name), "wb") as f:
                    f.write(pdf_bytes)
        except Exception:
            pass

    disposition = "attachment" if download else "inline"
    quoted_filename = urllib.parse.quote(pdf_name)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quoted_filename}",
            "Cache-Control": "no-cache, no-store, must-revalidate"
        }
    )


@app.get("/api/clients/{client_name}/outside-statement/pdf")
@app.get("/clients/{client_name}/outside-statement/pdf")
def export_client_outside_statement_pdf(client_name: str, download: bool = False):
    """Generates a standalone executive PDF for a client's separate outside-account ledger (e.g. Volakas)."""
    conn = get_connection()
    try:
        pdf_bytes = generate_outside_account_statement_pdf(client_name, conn=conn)
    finally:
        conn.close()

    filename = f"كشف حساب الفولاكوس (خارج الحساب) - {client_name}.pdf"
    encoded_filename = urllib.parse.quote(filename)
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{encoded_filename}",
            "Cache-Control": "no-cache, no-store, must-revalidate"
        }
    )

@app.post("/api/sync-disk")
def sync_all_disk_files():
    if IS_VERCEL:
        return {"status": "skipped", "message": "المزامنة مع القرص الصلب تعمل على النسخة المحلية فقط"}

    conn = get_connection()
    c = conn.cursor()
    client_rows = c.execute("SELECT name FROM clients ORDER BY name ASC").fetchall()
    client_names = [r["name"] for r in client_rows]

    clients_synced = 0
    for cname in client_names:
        _sync_client_files_after_payment(cname)
        clients_synced += 1

    # Also regenerate existing disk PDFs for active & outside-account invoices in Haj Salah & Eissa folders
    invoices_synced = 0
    inv_rows = c.execute("""
        SELECT * FROM invoices
        WHERE (status IS NULL OR status != 'متقفلة (أرشيف قديم)')
        ORDER BY id ASC
    """).fetchall()
    for inv in inv_rows:
        inv_dict = dict(inv)
        cname = (inv_dict.get("client_name") or "").strip()
        if not cname:
            continue
        safe_client = re.sub(r'[\\/*?:"<>|]', "", cname)
        target_folder = os.path.join(WORK_DIR, safe_client)
        if not os.path.exists(target_folder):
            continue
        inv_date = str(inv_dict.get("invoice_date") or "")
        inv_no = str(inv_dict.get("invoice_no") or "")
        clean_no = re.sub(r'[\s/\\:*?"<>|]+', '-', inv_no).strip('-')
        target_pdf = os.path.join(target_folder, f"{inv_date} - {clean_no}.pdf")
        if os.path.exists(target_pdf) or cname in ("الحاج صلاح", "عيسى"):
            items = [dict(r) for r in c.execute("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY row_index ASC", (inv_dict["id"],)).fetchall()]
            if items:
                inv_dict["items"] = items
                generate_invoice_pdf(inv_dict, target_pdf)
                invoices_synced += 1

    conn.close()
    return {
        "status": "success",
        "clients_synced": clients_synced,
        "invoices_synced": invoices_synced,
        "message": f"تمت مزامنة {clients_synced} كشف حساب و {invoices_synced} فاتورة PDF على الجهاز بنجاح"
    }

def _sync_client_files_after_payment(client_name: str):
    if not client_name:
        return
    try:
        from client_statement_sync import sync_client_statement_excel
        sync_client_statement_excel(client_name)
    except Exception as e:
        print(f"Error syncing client excel statement on payment: {e}")

    if not IS_VERCEL:
        try:
            pdf_bytes = generate_client_statement_pdf(client_name)
            pdf_name = "حساب عيسى.pdf" if client_name == "عيسى" else f"كشف حساب {client_name}.pdf"
            for out_dir in [os.path.join(WORK_DIR, client_name), os.path.join(BASE_DIR, "bundled_files", client_name)]:
                os.makedirs(out_dir, exist_ok=True)
                with open(os.path.join(out_dir, pdf_name), "wb") as f:
                    f.write(pdf_bytes)
        except Exception as e:
            print(f"Error syncing client PDF statement on payment: {e}")

@app.post("/api/payments")
@app.post("/payments")
def add_payment(p: PaymentCreateModel):
    conn = get_connection()
    c = conn.cursor()
    assert_period_open(p.payment_date, conn=conn)
    amount_egp = round(p.amount * (p.exchange_rate or 1.0), 2)
    is_out_int = 1 if p.is_outside else 0
    acc_grp = "outside" if is_out_int else "main"
    c.execute("""
    INSERT INTO client_payments (client_name, invoice_id, payment_date, amount, currency, exchange_rate, amount_egp, payment_method, is_outside, account_group, notes)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (p.client_name, p.invoice_id, p.payment_date, p.amount, p.currency, p.exchange_rate, amount_egp, p.payment_method, is_out_int, acc_grp, p.notes))
    payment_id = c.lastrowid
    log_audit("create", "payment", payment_id, f"تسجيل دفعة {amount_egp:,.2f} ج.م لـ {p.client_name} ({'خارج الحساب' if is_out_int else 'رئيسي'})", conn=conn)
    conn.commit()
    conn.close()

    # AUTO-SYNC CLIENT MASTER STATEMENT EXCEL & PDF ON DISK AND BUNDLED FILES
    _sync_client_files_after_payment(p.client_name)

    return {"status": "success", "id": payment_id, "amount_egp": amount_egp}

@app.delete("/api/payments/{payment_id}")
@app.delete("/payments/{payment_id}")
def delete_payment(payment_id: int):
    conn = get_connection()
    c = conn.cursor()
    row = c.execute("SELECT client_name, payment_date, amount_egp FROM client_payments WHERE id = ?", (payment_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="الدفعة غير موجودة")
    assert_period_open(row["payment_date"], conn=conn)
    client_name = row["client_name"]
    c.execute("DELETE FROM client_payments WHERE id = ?", (payment_id,))
    log_audit("delete", "payment", payment_id, f"حذف دفعة #{payment_id} ({row['amount_egp']:,.2f} ج.م - {client_name})", conn=conn)
    conn.commit()
    conn.close()

    _sync_client_files_after_payment(client_name)
    return {"status": "success", "message": "تم حذف الدفعة بنجاح"}

# ----------------- MATERIALS & PRICE MANAGEMENT -----------------

@app.get("/api/materials")
def get_materials():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM materials ORDER BY name ASC")
    mats = [dict(r) for r in c.fetchall()]
    conn.close()
    return mats

@app.post("/api/materials")
def update_or_create_material(m: MaterialUpdateModel):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM materials WHERE name = ?", (m.name,))
    existing = c.fetchone()
    if existing:
        c.execute("""
        UPDATE materials 
        SET default_price = ?, default_thickness = ?, unit = ?, notes = ?
        WHERE id = ?
        """, (m.default_price, m.default_thickness, m.unit, m.notes, existing["id"]))
    else:
        c.execute("""
        INSERT INTO materials (name, default_thickness, default_price, unit, notes)
        VALUES (?, ?, ?, ?, ?)
        """, (m.name, m.default_thickness, m.default_price, m.unit, m.notes))
    conn.commit()
    conn.close()
    return {"status": "success", "message": f"تم تحديث سعر {m.name} إلى {m.default_price} ج.م"}

# ----------------- PARTNERS (أحمد وحسين) -----------------

@app.get("/api/partners/summary")
def get_partners_summary():
    conn = get_connection()
    c = conn.cursor()

    c.execute("SELECT * FROM partner_expenses ORDER BY expense_date DESC, id DESC")
    expenses = [dict(r) for r in c.fetchall()]

    c.execute("SELECT * FROM partner_collections ORDER BY collection_date DESC, id DESC")
    collections = [dict(r) for r in c.fetchall()]

    total_expenses = sum(e["amount"] for e in expenses)
    total_collections_egp = sum(col["amount_egp"] for col in collections)

    c.execute("SELECT category, SUM(amount) as cat_total FROM partner_expenses GROUP BY category")
    cat_breakdown = [dict(r) for r in c.fetchall()]

    conn.close()
    return {
        "total_expenses": round(total_expenses, 2),
        "total_collections_egp": round(total_collections_egp, 2),
        "expenses": expenses,
        "collections": collections,
        "categories_breakdown": cat_breakdown
    }

@app.post("/api/partners/expenses")
def add_partner_expense(e: PartnerExpenseModel):
    conn = get_connection()
    c = conn.cursor()
    c.execute("""
    INSERT INTO partner_expenses (partner_name, expense_date, category, description, amount, recipient, notes)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (e.partner_name, e.expense_date, e.category, e.description, e.amount, e.recipient, e.notes))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.post("/api/partners/collections")
def add_partner_collection(col: PartnerCollectionModel):
    conn = get_connection()
    c = conn.cursor()
    amount_egp = round(col.amount * (col.exchange_rate or 1.0), 2)
    c.execute("""
    INSERT INTO partner_collections (partner_name, collection_date, source_description, amount, currency, exchange_rate, amount_egp, notes)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (col.partner_name, col.collection_date, col.source_description, col.amount, col.currency, col.exchange_rate, amount_egp, col.notes))
    conn.commit()
    conn.close()
    return {"status": "success"}

# ----------------- FACTORIES & PROCESSING -----------------

@app.get("/api/factories")
def get_factories():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM factory_accounts ORDER BY op_date DESC, id DESC")
    ops = [dict(r) for r in c.fetchall()]

    c.execute("""
    SELECT 
        factory_name, 
        COUNT(*) as ops_count,
        SUM(meters) as total_meters,
        SUM(total_amount) as total_cost,
        SUM(paid_amount) as total_paid,
        SUM(remaining_amount) as total_due
    FROM factory_accounts
    GROUP BY factory_name
    """)
    summary = [dict(r) for r in c.fetchall()]
    conn.close()
    return {"operations": ops, "summary": summary}

@app.post("/api/factories")
def add_factory_op(op: FactoryOpModel):
    conn = get_connection()
    c = conn.cursor()
    tot = round(op.meters * op.unit_price, 2)
    rem = round(tot - (op.paid_amount or 0), 2)
    c.execute("""
    INSERT INTO factory_accounts (factory_name, op_date, operation_type, material_name, meters, unit_price, total_amount, paid_amount, remaining_amount, notes)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (op.factory_name, op.op_date, op.operation_type, op.material_name, op.meters, op.unit_price, tot, op.paid_amount, rem, op.notes))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.post("/api/tools/sawing-polishing-calc")
def preview_sawing_polishing(data: SawingPolishingCalcModel):
    if not data.items:
        raise HTTPException(status_code=400, detail="يرجى إدخال سطر واحد على الأقل للحساب")
    return calculate_sawing_polishing(data)

@app.post("/api/invoices/sawing-polishing")
def create_sawing_polishing_invoices(data: SawingPolishingCalcModel):
    supplier = (data.supplier_name or "").strip()
    if not supplier:
        raise HTTPException(status_code=400, detail="يرجى تحديد اسم المورد / المصنع")
    if not data.items:
        raise HTTPException(status_code=400, detail="يرجى إدخال بنود المقاسات أولاً")

    calc = calculate_sawing_polishing(data)
    if not calc["rows"]:
        raise HTTPException(status_code=400, detail="لا توجد بنود صالحة بمقاسات موجبة")

    base_no = (data.invoice_no or "").strip() or f"بيان {datetime.now().strftime('%Y%m%d-%H%M')}"
    inv_date = (data.invoice_date or "").strip() or datetime.now().strftime("%Y-%m-%d")
    mode = (data.mode or "both").strip().lower()
    if mode not in ("both", "polishing", "sawing"):
        raise HTTPException(status_code=400, detail="نوع العملية غير صالح (both / polishing / sawing)")

    # Ensure supplier account exists with account_type='supplier'
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM clients WHERE name = ?", (supplier,))
    if not c.fetchone():
        c.execute(
            "INSERT INTO clients (name, account_type, notes) VALUES (?, 'supplier', ?)",
            (supplier, "مورد رخام (بضاعة + نشر ولمعة)"),
        )
        conn.commit()
    conn.close()

    created = []
    extra_note = (data.notes or "").strip()
    p = calc["params"]
    t = calc["totals"]

    if mode in ("both", "polishing"):
        pol_items = []
        for r in calc["rows"]:
            mat_lbl = r["material_name"]
            if not mat_lbl.startswith("لمعة"):
                mat_lbl = f"لمعة - {mat_lbl}"
            pol_items.append(InvoiceItemModel(
                package_no="",
                block_no=r["block_no"],
                material_name=mat_lbl,
                qty=r["qty"],
                length=r["length"],
                width=r["width"],
                area=r["polish_area"],
                price=r["polish_price"],
                is_free=False,
                notes=r["notes"] or f"لمعة فقط ({r['polish_area']:.2f} م²)",
            ))

        pol_no = base_no if ("لمع" in base_no or mode == "polishing") else f"{base_no} - لمعة"
        pol_note_parts = [
            f"فاتورة لمعة ({t['polish_area_m2']:.3f} م² @ {p['polishing_price_m2']:g} ج"
            + (f" + إكرامية {p['tip_amount']:g} ج)" if p["tip_amount"] > 0 else ")")
        ]
        if extra_note:
            pol_note_parts.append(extra_note)

        pol_res = create_invoice(InvoiceCreateModel(
            invoice_no=pol_no,
            invoice_date=inv_date,
            client_name=supplier,
            loading_place="المنطقة الصناعية - عرب أبو ساعد",
            supervisor="أحمد جلال",
            discount=0,
            paid_amount=0,
            notes=" | ".join(pol_note_parts),
            items=pol_items,
        ))
        created.append({"kind": "polishing", "invoice_id": pol_res["invoice_id"], "invoice_no": pol_res["invoice_no"], "total": t["polish_total"]})

    if mode in ("both", "sawing"):
        saw_items = []
        for r in calc["rows"]:
            mat_lbl = r["material_name"]
            if not mat_lbl.startswith("نشر"):
                mat_lbl = f"نشر بالتكعيب (م³) - {mat_lbl}"
            saw_note = (
                f"{int(r['qty']) if r['qty'].is_integer() else r['qty']} طاولة × "
                f"{r['saw_length']:.2f}×{r['saw_width']:.2f} = {r['saw_area']:.3f} م² × {p['cubic_factor']:g}"
            )
            saw_items.append(InvoiceItemModel(
                package_no="",
                block_no=r["block_no"],
                material_name=mat_lbl,
                qty=0,
                length=0,
                width=0,
                area=r["saw_m3"],
                price=p["sawing_price_m3"],
                is_free=False,
                notes=saw_note,
            ))

        saw_no = base_no if ("نشر" in base_no or mode == "sawing") else f"{base_no} - نشر"
        saw_note_parts = [
            f"حساب النشر (+{p['length_add_cm']:g}سم طول، +{p['width_add_cm']:g}سم عرض | مسطح نشر {t['saw_area_m2']:.3f} م² × {p['cubic_factor']:g} = {t['saw_cubic_m3']:.4f} م³ @ {p['sawing_price_m3']:,.0f} ج/م³)"
        ]
        if extra_note:
            saw_note_parts.append(extra_note)

        saw_res = create_invoice(InvoiceCreateModel(
            invoice_no=saw_no,
            invoice_date=inv_date,
            client_name=supplier,
            loading_place="المنطقة الصناعية - عرب أبو ساعد",
            supervisor="أحمد جلال",
            discount=0,
            paid_amount=0,
            notes=" | ".join(saw_note_parts),
            items=saw_items,
        ))
        created.append({"kind": "sawing", "invoice_id": saw_res["invoice_id"], "invoice_no": saw_res["invoice_no"], "total": t["saw_total"]})

    return {
        "status": "success",
        "supplier_name": supplier,
        "created": created,
        "calculation": calc,
    }

# Serve Frontend static assets
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/")
def serve_index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

# Mirror all /api/... routes without /api prefix for Vercel Serverless compatibility
for route in list(app.routes):
    if hasattr(route, "path") and route.path.startswith("/api/"):
        non_api_path = route.path[4:]
        if hasattr(route, "endpoint") and hasattr(route, "methods"):
            app.add_api_route(
                non_api_path,
                route.endpoint,
                methods=route.methods,
                include_in_schema=False
            )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=True)
