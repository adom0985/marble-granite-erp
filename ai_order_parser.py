# -*- coding: utf-8 -*-
import base64
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AI_SETTINGS_PATH = os.path.join(BASE_DIR, "data", "ai_settings.json")

ARABIC_DIGITS_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫،", "01234567890123456789.,")


def normalize_arabic(text: str) -> str:
    if not text:
        return ""
    t = str(text).translate(ARABIC_DIGITS_MAP)
    t = re.sub(r"[أإآ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه")
    return t


def load_ai_settings() -> Dict[str, Any]:
    if os.path.exists(AI_SETTINGS_PATH):
        try:
            with open(AI_SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def save_ai_settings(api_key: str = "", provider: str = "auto", model: str = "") -> Dict[str, Any]:
    os.makedirs(os.path.dirname(AI_SETTINGS_PATH), exist_ok=True)
    data = {
        "api_key": (api_key or "").strip(),
        "provider": (provider or "auto").strip(),
        "model": (model or "").strip(),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    with open(AI_SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def detect_provider_and_key(override_key: str = "", override_provider: str = "") -> Tuple[str, str]:
    saved = load_ai_settings()
    key = (override_key or "").strip() or (saved.get("api_key") or "").strip()
    provider = (override_provider or "").strip() or (saved.get("provider") or "auto").strip()

    if not key:
        for env_name, prov in [
            ("GEMINI_API_KEY", "gemini"),
            ("GOOGLE_API_KEY", "gemini"),
            ("OPENAI_API_KEY", "openai"),
            ("OPENROUTER_API_KEY", "openrouter"),
            ("GROQ_API_KEY", "groq"),
        ]:
            val = (os.environ.get(env_name) or "").strip()
            if val:
                key = val
                if provider == "auto":
                    provider = prov
                break

    if key and provider == "auto":
        if key.startswith("AIza") or key.startswith("AQ."):
            provider = "gemini"
        elif key.startswith("sk-or-"):
            provider = "openrouter"
        elif key.startswith("gsk_"):
            provider = "groq"
        else:
            provider = "openai"

    return provider, key


def get_ai_status_summary() -> Dict[str, Any]:
    provider, key = detect_provider_and_key()
    masked = ""
    if key:
        masked = key[:4] + "••••" + key[-4:] if len(key) >= 10 else "••••••"
    return {
        "configured": bool(key),
        "provider": provider if key else "none",
        "masked_key": masked,
    }


def _compress_image_to_jpeg(image_bytes: bytes, max_dim: int = 1280) -> Tuple[bytes, str]:
    try:
        from PIL import Image

        im = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        im.thumbnail((max_dim, max_dim))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=84)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return image_bytes, "image/jpeg"


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    # Strip markdown code fences if present
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _build_vision_prompt(instructions: str, known_clients: List[str], known_materials: Dict[str, float]) -> str:
    clients_str = "، ".join(known_clients[:25]) or "الحاج صلاح، عيسى، صديق جعفر، أحمد رضا، أدهم"
    mats_str = "، ".join(f"{k} ({v})" for k, v in list(known_materials.items())[:25])
    return f"""أنت محاسب محترف متخصص في فواتير الرخام والجرانيت في مصر (منظومة القرش للرخام والجرانيت).
المطلوب: اقرأ الصورة المرفقة (قد تكون ورقة مقاسات بخط اليد بأرقام عربية أو شاشة إكسيل أو بيان توريد) ونفّذ تعليمات المستخدم بدقة محاسبية 100%.

تعليمات المستخدم:
\"\"\"{instructions or "استخرج جميع البنود والمقاسات والأسعار بدقة من الصورة."}\"\"\"

العملاء/الموردون المسجلون بالنظام (اختر الاسم المطابق إن ذُكر):
{clients_str}

الخامات المسجلة وأسعارها الافتراضية:
{mats_str}

قواعد صارمة لقراءة أوراق وفواتير الرخام المصرية بدقة 100%:
1. الأرقام العربية الشرقية: ٠=0، ١=1، ٢=2، ٣=3، ٤=4، ٥=5، ٦=6، ٧=7، ٨=8، ٩=9. انتبه جداً لعدم الخلط بين ٢ و ٤ أو بين ٢ و ٥ أو بين ٧ و ٨ في خط اليد.
2. مقاسات طاولات الرخام القياسية: الطول غالباً بين 2.40 و 3.30 متر (240–330 سم)، والعرض غالباً بين 1.50 و 2.15 متر (150–215 سم). حوّل دائماً الطول والعرض للمتر (مثال: ٢٨٥ = 2.85، ٢٠٠ = 2.00، ١٨٥ = 1.85).
3. قاعدة التحقق الحسابي الإلزامية: في أوراق خط اليد يكتب العميل غالباً (العدد على اليمين | الطول × العرض في الوسط | الناتج/المسطح التقريبي على اليسار بعد علامة =)، مثال: 52 | 285 × 200 = 296. يجب أن تتحقق رياضياً قبل كتابة الـ JSON أن (qty × length × width) يساوي تقريباً الرقم المكتوب بعد علامة = (وأن مجموع المسطحات يطابق الإجمالي المكتوب أسفل الورقة إن وجد). إن لم يطابق، أعد قراءة الأرقام المكتوبة بخط اليد حتى تتطابق المعادلة تماماً!
4. نفّذ أي قاعدة تعديل في تعليمات المستخدم حرفياً (مثل: "اعمل الريشة سيلفيا" أو "السيلفيا 190 والصني 165" أو "السعر 165" أو "للحاج صلاح").
5. احسب المسطح لكل سطر: area = qty * length * width (مقرب لـ 3 أرقام عشرية)، والإجمالي: total = area * price (مقرب لرقمين، أو 0 إذا كان مجاني/فري).
6. أعد النتيجة كـ JSON صالح فقط بدون أي شرح خارج الـ JSON بهذا الهيكل بالضبط:
{{
  "meta": {{
    "client_name": "",
    "invoice_no": "",
    "invoice_date": "",
    "driver_name": "",
    "car_no": "",
    "loading_place": "",
    "notes": ""
  }},
  "items": [
    {{
      "package_no": "",
      "block_no": "",
      "material_name": "صني 3 سم",
      "qty": 0,
      "length": 0.0,
      "width": 0.0,
      "price": 0.0,
      "is_free": false,
      "notes": ""
    }}
  ]
}}"""


def _call_gemini_vision(api_key: str, prompt: str, image_bytes: Optional[bytes], mime_type: str) -> Dict[str, Any]:
    parts: List[Dict[str, Any]] = [{"text": prompt}]
    if image_bytes:
        parts.append({
            "inline_data": {
                "mime_type": mime_type,
                "data": base64.b64encode(image_bytes).decode("ascii"),
            }
        })

    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }

    last_err = None
    endpoints = []
    for model_name in ["gemini-2.5-flash", "gemini-2.0-flash"]:
        endpoints.append((
            f"gemini:{model_name}",
            f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
            {"Content-Type": "application/json", "x-goog-api-key": api_key},
        ))
    if api_key.startswith("AQ."):
        for model_name in ["gemini-2.5-flash", "gemini-2.0-flash"]:
            endpoints.append((
                f"vertex:{model_name}",
                f"https://aiplatform.googleapis.com/v1/publishers/google/models/{model_name}:generateContent?key={urllib.parse.quote(api_key)}",
                {"Content-Type": "application/json"},
            ))

    for engine_label, url, hdrs in endpoints:
        req_payload = dict(payload)
        gen_cfg = dict(payload["generationConfig"])
        if "2.5" in engine_label:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 2048}
        req_payload["generationConfig"] = gen_cfg
        req = urllib.request.Request(
            url,
            data=json.dumps(req_payload).encode("utf-8"),
            headers=hdrs,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates") or []
                if candidates:
                    text_out = candidates[0]["content"]["parts"][0].get("text", "")
                    parsed = _extract_json_block(text_out)
                    if parsed is not None:
                        return {"data": parsed, "engine": engine_label}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", "ignore")[:300]
            last_err = f"{engine_label} HTTP {e.code}: {err_body}"
        except Exception as e:
            last_err = str(e)

    raise RuntimeError(last_err or "فشل الاتصال بـ Gemini Vision")


def _call_openai_compat_vision(provider: str, api_key: str, prompt: str, image_bytes: Optional[bytes], mime_type: str) -> Dict[str, Any]:
    endpoints = {
        "openai": ("https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
        "openrouter": ("https://openrouter.ai/api/v1/chat/completions", "google/gemini-2.0-flash-001"),
        "groq": ("https://api.groq.com/openai/v1/chat/completions", "meta-llama/llama-4-scout-17b-16e-instruct"),
    }
    url, model = endpoints.get(provider, endpoints["openai"])
    content: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
    if image_bytes:
        b64 = base64.b64encode(image_bytes).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}})

    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [{"role": "user", "content": content}],
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "AlQersh-Marble-ERP/1.0",
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        text = data["choices"][0]["message"]["content"]
        parsed = _extract_json_block(text)
        if parsed is None:
            raise RuntimeError("تعذر قراءة صيغة JSON من استجابة الذكاء الاصطناعي")
        return {"data": parsed, "engine": f"{provider}:{model}"}


def _call_ocr_space_fallback(image_bytes: bytes) -> str:
    """Free OCR fallback for printed/Excel screenshots when no Vision API key is set."""
    api_key = os.environ.get("OCR_SPACE_API_KEY", "helloworld")
    b64 = base64.b64encode(image_bytes).decode("ascii")
    form = urllib.parse.urlencode({
        "apikey": api_key,
        "base64Image": f"data:image/jpeg;base64,{b64}",
        "language": "ara",
        "isTable": "true",
        "OCREngine": "1",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.ocr.space/parse/image",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "AlQersh-Marble-ERP/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        results = data.get("ParsedResults") or []
        if results:
            return results[0].get("ParsedText") or ""
    return ""


def extract_instruction_rules(instructions: str, known_clients: List[str]) -> Dict[str, Any]:
    """
    Extracts structured client, metadata, material remaps, and price rules directly
    from natural Arabic instructions.
    """
    raw = (instructions or "").translate(ARABIC_DIGITS_MAP)
    norm = normalize_arabic(raw)

    rules: Dict[str, Any] = {
        "client_name": "",
        "invoice_no": "",
        "invoice_date": "",
        "loading_place": "",
        "global_price": 0.0,
        "material_prices": {},
        "material_remaps": {},
        "default_material": "",
    }

    # 1. Detect Client Name (supports للحاج صلاح / للحج صلاح / لعيسي / الخ)
    client_aliases = {
        "الحاج صلاح": ["الحاج صلاح", "الحج صلاح", "للحاج صلاح", "للحج صلاح", "صلاح"],
        "عيسى": ["عيسي", "لعيسي"],
        "صديق جعفر": ["صديق جعفر", "صديق", "لصديق"],
        "أحمد رضا": ["احمد رضا", "لاحمد رضا"],
        "أدهم": ["ادهم", "لادهم"],
    }
    for cname in known_clients:
        nc = normalize_arabic(cname)
        if nc and nc in norm:
            rules["client_name"] = cname
            break
    if not rules["client_name"]:
        for canonical, aliases in client_aliases.items():
            if any(a in norm for a in aliases):
                rules["client_name"] = canonical
                break

    # 2. Detect Invoice Number (فاتورة 3 / 12 or بيان 1188)
    m_inv = re.search(r"(فاتور[ةه]\s*\d+\s*/\s*\d+|بيان\s*\d+)", raw)
    if m_inv:
        rules["invoice_no"] = m_inv.group(1).strip()

    # 3. Detect Date (YYYY-MM-DD or DD/MM/YYYY or يوم D/M)
    m_iso = re.search(r"\b(20\d{2}[-/]\d{1,2}[-/]\d{1,2})\b", raw)
    if m_iso:
        parts = re.split(r"[-/]", m_iso.group(1))
        rules["invoice_date"] = f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    else:
        m_dm = re.search(r"(?:يوم|بتاريخ|تاريخ)\s*(\d{1,2})\s*/\s*(\d{1,2})(?:\s*/\s*(20\d{2}))?", raw)
        if m_dm:
            d, mo, y = int(m_dm.group(1)), int(m_dm.group(2)), int(m_dm.group(3) or datetime.now().year)
            if 1 <= mo <= 12 and 1 <= d <= 31:
                rules["invoice_date"] = f"{y:04d}-{mo:02d}-{d:02d}"

    # 4. Detect Loading Place
    m_load = re.search(r"(?:تحميل|مكان التحميل)\s+([^\n،,]+)", raw)
    if m_load:
        rules["loading_place"] = m_load.group(1).strip()[:40]

    # 5. Material Remapping (e.g. "اعمل الريشة سيلفيا" / "الريشه سيلفيا")
    if re.search(r"(?:اعمل|حول|خلي|تبديل)?\s*(?:ال)?ريش[ةه]\s+(?:الي|ل)?\s*(?:ال)?سيلفيا", norm):
        rules["material_remaps"]["ريشه"] = "سيلفيا 3 سم"

    # 6. Per-Material Prices (e.g. "سيلفيا ب 185", "السيلفيا 190", "صني 165", "ريشة 165")
    mat_price_patterns = [
        ("سيلفيا", r"(?:ال)?سيلفيا(?:\s*\d+\s*سم)?\s*(?:بـ|ب|سعر|=|:)?\s*(\d+(?:\.\d+)?)"),
        ("صني", r"(?:ال)?صني(?:\s*\d+\s*سم)?\s*(?:بـ|ب|سعر|=|:)?\s*(\d+(?:\.\d+)?)"),
        ("ريشه", r"(?:ال)?ريش[ةه](?:\s*\d+\s*سم)?\s*(?:بـ|ب|سعر|=|:)?\s*(\d+(?:\.\d+)?)"),
        ("جلاله", r"(?:ال)?جلال[ةه](?:\s*\d+\s*سم)?\s*(?:بـ|ب|سعر|=|:)?\s*(\d+(?:\.\d+)?)"),
        ("فولاكاس", r"(?:ال)?فولاكاس(?:\s*\d+\s*سم)?\s*(?:بـ|ب|سعر|=|:)?\s*(\d+(?:\.\d+)?)"),
    ]
    for key_norm, pat in mat_price_patterns:
        m = re.search(pat, norm)
        if m:
            val = float(m.group(1))
            if val >= 20:
                rules["material_prices"][key_norm] = val

    # 7. Global Price (e.g. "السعر 165" or "165 السعر" or "سعر 165")
    m_gp = re.search(r"(?:السعر|سعر المتر|سعر)\s*(?:هو|بـ|ب|=|:)?\s*(\d+(?:\.\d+)?)", norm)
    if not m_gp:
        m_gp = re.search(r"(\d+(?:\.\d+)?)\s*(?:السعر|جنيه للمتر|ج للمتر)", norm)
    if m_gp:
        val = float(m_gp.group(1))
        if val >= 20:
            rules["global_price"] = val

    # 8. Default Material mentioned in instructions
    for label, token in [
        ("صني 3 سم", "صني"),
        ("سيلفيا 3 سم", "سيلفيا"),
        ("ريشة 3 سم", "ريشه"),
        ("جلالة 3 سم", "جلاله"),
        ("فولاكاس 2 سم", "فولاكاس"),
    ]:
        if token in norm:
            rules["default_material"] = label
            break

    return rules


def parse_text_lines_to_items(
    text: str,
    known_materials: Dict[str, float],
    rules: Dict[str, Any],
) -> List[Dict[str, Any]]:
    raw = (text or "").translate(ARABIC_DIGITS_MAP)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    items: List[Dict[str, Any]] = []

    for idx, line in enumerate(lines, 1):
        norm_line = normalize_arabic(line)
        is_free = bool(re.search(r"(فري|هديه|مجاني|عينات|بلاش)", norm_line))

        # Skip pure instruction/header lines without 3 dimension numbers
        # Remove thickness like "3 سم" or "2 سم" before extracting qty/len/wid
        line_no_thick = re.sub(r"\b\d+(?:\.\d+)?\s*(?:سم|مم|cm|mm)\b", " ", line, flags=re.I)
        # Remove dates like 2026/12/03 or 17/10
        line_no_thick = re.sub(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b", " ", line_no_thick)
        line_no_thick = re.sub(r"(?:فاتور[ةه]|يوم|بتاريخ)\s*\d+\s*/\s*\d+", " ", line_no_thick)

        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", line_no_thick)]
        if len(nums) < 3:
            continue

        # Handle notebook format: "296 = 200 x 285   52" or standard "52 x 2.85 x 2.00"
        if "=" in line_no_thick and len(nums) >= 4:
            # Usually area = width * length  qty  OR qty * length * width = area
            left_part, right_part = line_no_thick.split("=", 1)
            l_nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", left_part)]
            r_nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", right_part)]
            if len(l_nums) == 1 and len(r_nums) >= 3:
                # e.g. "296 = 200 x 285 52" -> width=200, len=285, qty=52
                w, l, q = r_nums[0], r_nums[1], r_nums[2]
                p = r_nums[3] if len(r_nums) >= 4 else 0.0
            else:
                q, l, w = nums[0], nums[1], nums[2]
                p = nums[3] if len(nums) >= 4 else 0.0
        else:
            q, l, w = nums[0], nums[1], nums[2]
            p = nums[3] if len(nums) >= 4 else 0.0

        # Auto-convert centimeters (> 10) to meters for length & width
        if l > 10:
            l = round(l / 100.0, 3)
        if w > 10:
            w = round(w / 100.0, 3)

        # Detect material
        mat_name = rules.get("default_material") or "رخام / جرانيت"
        matched_default_price = 0.0
        for km, dp in known_materials.items():
            km_norm = normalize_arabic(km)
            first_word = km_norm.split()[0] if km_norm.split() else ""
            if km_norm in norm_line or (first_word and len(first_word) >= 3 and first_word in norm_line):
                mat_name = km
                matched_default_price = float(dp or 0)
                break

        if p == 0 and not is_free:
            p = matched_default_price

        items.append({
            "package_no": str(idx),
            "block_no": "",
            "material_name": mat_name,
            "qty": q,
            "length": l,
            "width": w,
            "price": 0.0 if is_free else p,
            "is_free": is_free,
            "notes": "فري" if is_free else "",
        })

    return items


def apply_rules_and_finalize(
    meta: Dict[str, Any],
    items: List[Dict[str, Any]],
    rules: Dict[str, Any],
    known_materials: Dict[str, float],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
    final_meta = {
        "client_name": (meta.get("client_name") or rules.get("client_name") or "").strip(),
        "invoice_no": (meta.get("invoice_no") or rules.get("invoice_no") or "").strip(),
        "invoice_date": (meta.get("invoice_date") or rules.get("invoice_date") or datetime.now().strftime("%Y-%m-%d")).strip(),
        "driver_name": (meta.get("driver_name") or "").strip(),
        "car_no": (meta.get("car_no") or "").strip(),
        "loading_place": (meta.get("loading_place") or rules.get("loading_place") or "").strip(),
        "notes": (meta.get("notes") or "").strip(),
    }

    # Explicit user client override always wins if specified in instructions
    if rules.get("client_name"):
        final_meta["client_name"] = rules["client_name"]
    if rules.get("invoice_no"):
        final_meta["invoice_no"] = rules["invoice_no"]
    if rules.get("invoice_date"):
        final_meta["invoice_date"] = rules["invoice_date"]

    remaps = rules.get("material_remaps") or {}
    mat_prices = rules.get("material_prices") or {}
    global_price = float(rules.get("global_price") or 0)

    final_items: List[Dict[str, Any]] = []
    tot_pieces = 0.0
    tot_area = 0.0
    tot_amount = 0.0

    for idx, it in enumerate(items, 1):
        mat = str(it.get("material_name") or rules.get("default_material") or "رخام / جرانيت").strip()
        mat_norm = normalize_arabic(mat)

        # Apply material remap rules (e.g. ريشة -> سيلفيا 3 سم)
        for src_k, dst_v in remaps.items():
            if src_k in mat_norm:
                mat = dst_v
                mat_norm = normalize_arabic(mat)

        q = float(it.get("qty") or 0)
        l = float(it.get("length") or 0)
        w = float(it.get("width") or 0)
        if l > 10:
            l = round(l / 100.0, 3)
        if w > 10:
            w = round(w / 100.0, 3)

        is_free = bool(it.get("is_free", False))
        p = 0.0 if is_free else float(it.get("price") or 0)

        if not is_free:
            # Per-material explicit instruction price overrides
            for mp_key, mp_val in mat_prices.items():
                if mp_key in mat_norm:
                    p = float(mp_val)
                    break
            # Global explicit instruction price if still 0 or if no per-material rule
            if global_price > 0 and not mat_prices:
                p = global_price
            elif p == 0 and global_price > 0:
                p = global_price
            elif p == 0:
                for km, dp in known_materials.items():
                    if normalize_arabic(km).split()[0] in mat_norm:
                        p = float(dp or 0)
                        break

        if q <= 0 or l <= 0 or w <= 0:
            continue

        area = round(q * l * w, 3)
        total = 0.0 if is_free else round(area * p, 2)

        tot_pieces += q
        tot_area += area
        tot_amount += total

        final_items.append({
            "package_no": str(it.get("package_no") or idx),
            "block_no": str(it.get("block_no") or ""),
            "material_name": mat,
            "qty": q,
            "length": l,
            "width": w,
            "area": area,
            "price": p,
            "total": total,
            "is_free": is_free,
            "notes": str(it.get("notes") or ("فري" if is_free else "")),
        })

    summary = {
        "count": len(final_items),
        "total_pieces": round(tot_pieces, 2),
        "total_area": round(tot_area, 3),
        "total_amount": round(tot_amount, 2),
    }
    return final_meta, final_items, summary


def parse_smart_order(
    instructions: str,
    image_bytes: Optional[bytes],
    known_clients: List[str],
    known_materials: Dict[str, float],
    override_api_key: str = "",
    override_provider: str = "",
) -> Dict[str, Any]:
    """
    Unified smart order parser supporting:
    1) Image + Arabic instructions (via Gemini Vision / OpenAI-compat Vision / Free OCR fallback)
    2) Pure Arabic text commands with automatic client, price, remap & cm->m intelligence
    """
    rules = extract_instruction_rules(instructions, known_clients)
    warnings: List[str] = []
    engine = "smart-arabic-text"
    raw_meta: Dict[str, Any] = {}
    raw_items: List[Dict[str, Any]] = []

    provider, api_key = detect_provider_and_key(override_api_key, override_provider)

    if image_bytes:
        comp_bytes, mime_type = _compress_image_to_jpeg(image_bytes)
        prompt = _build_vision_prompt(instructions, known_clients, known_materials)

        if api_key:
            try:
                if provider == "gemini":
                    res = _call_gemini_vision(api_key, prompt, comp_bytes, mime_type)
                else:
                    res = _call_openai_compat_vision(provider, api_key, prompt, comp_bytes, mime_type)
                engine = res["engine"]
                raw_meta = res["data"].get("meta") or {}
                raw_items = res["data"].get("items") or []
            except Exception as e:
                warnings.append(f"تعذر قراءة الصورة عبر محرك الذكاء الاصطناعي ({str(e)[:120]})، تم التحويل للمحلل البديل.")

        if not raw_items:
            # Try free OCR.space fallback for printed/Excel images
            try:
                ocr_text = _call_ocr_space_fallback(comp_bytes)
                if ocr_text.strip():
                    raw_items = parse_text_lines_to_items(ocr_text + "\n" + (instructions or ""), known_materials, rules)
                    if raw_items:
                        engine = "ocr-fallback"
            except Exception:
                pass

        if not raw_items and instructions.strip():
            # Also try text instructions if user typed rows alongside photo
            raw_items = parse_text_lines_to_items(instructions, known_materials, rules)

        if not raw_items and not api_key:
            return {
                "status": "needs_ai_key",
                "engine": "none",
                "needs_ai_key": True,
                "message": "لقراءة صور أوراق المقاسات بخط اليد أو لقطات الإكسيل بدقة 99% مع تنفيذ تعليماتك، أضف مفتاح Gemini المجاني مرة واحدة من إعدادات الذكاء الاصطناعي بالأسفل.",
                "meta": apply_rules_and_finalize({}, [], rules, known_materials)[0],
                "parsed_items": [],
                "summary": {"count": 0, "total_pieces": 0, "total_area": 0, "total_amount": 0},
                "warnings": warnings,
            }
    else:
        # Text-only mode: try AI if available and complex natural text without direct rows, otherwise instant local parser
        raw_items = parse_text_lines_to_items(instructions, known_materials, rules)
        if not raw_items and api_key and instructions.strip():
            try:
                prompt = _build_vision_prompt(instructions, known_clients, known_materials)
                if provider == "gemini":
                    res = _call_gemini_vision(api_key, prompt, None, "image/jpeg")
                else:
                    res = _call_openai_compat_vision(provider, api_key, prompt, None, "image/jpeg")
                engine = res["engine"]
                raw_meta = res["data"].get("meta") or {}
                raw_items = res["data"].get("items") or []
            except Exception as e:
                warnings.append(str(e)[:120])

    final_meta, final_items, summary = apply_rules_and_finalize(raw_meta, raw_items, rules, known_materials)
    return {
        "status": "success",
        "engine": engine,
        "needs_ai_key": False,
        "meta": final_meta,
        "parsed_items": final_items,
        "summary": summary,
        "warnings": warnings,
    }
