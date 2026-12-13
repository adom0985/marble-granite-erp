/* ============================================================================
   Al-Qersh Marble & Granite ERP v3.0 — Enterprise UI Controller
   Inventory/Blocks, Client Price Lists, Accounting/Aging/P&L/Trial Balance,
   Period Closing, RBAC Users, Audit Trail, Backup/Restore, AI Assistant,
   Anomaly Detector, Measurement Comparator & Offline PWA Queue
   ============================================================================ */

(function () {
  "use strict";

  const fmtM = (n) => (typeof fmtMoney === "function" ? fmtMoney(n) : Number(n || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  const fmtA = (n) => (typeof fmtArea === "function" ? fmtArea(n) : Number(n || 0).toLocaleString("en-US", { minimumFractionDigits: 3, maximumFractionDigits: 3 }));
  const fmtI = (n) => (typeof fmtInt === "function" ? fmtInt(n) : Math.round(Number(n || 0)).toLocaleString("en-US"));
  const esc = (s) => (typeof escapeHtml === "function" ? escapeHtml(s) : String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m])));
  const toast = (msg, type = "info") => (typeof showToast === "function" ? showToast(msg, type) : alert(msg));

  // Register PWA Service Worker & Offline Banner
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/static/sw.js").catch(() => {});
    });
  }

  function updateOfflineBanner() {
    const bar = document.getElementById("v3-offline-banner");
    if (!bar) return;
    bar.style.display = navigator.onLine ? "none" : "flex";
  }
  window.addEventListener("online", () => {
    updateOfflineBanner();
    syncOfflineQueue();
  });
  window.addEventListener("offline", updateOfflineBanner);

  // Offline queue for invoices/payments saved while offline in the marble yard
  const OFFLINE_QUEUE_KEY = "alqersh_erp_offline_queue_v1";
  window.queueOfflineAction = function (endpoint, method, payload, label) {
    const q = JSON.parse(localStorage.getItem(OFFLINE_QUEUE_KEY) || "[]");
    q.push({ id: Date.now(), endpoint, method, payload, label, ts: new Date().toISOString() });
    localStorage.setItem(OFFLINE_QUEUE_KEY, JSON.stringify(q));
    toast(`تم حفظ "${label}" مؤقتاً على جهازك (أوفلاين) وسيُرفع تلقائياً عند عودة الإنترنت`, "warning");
  };

  async function syncOfflineQueue() {
    const q = JSON.parse(localStorage.getItem(OFFLINE_QUEUE_KEY) || "[]");
    if (!q.length || !navigator.onLine) return;
    const remain = [];
    let synced = 0;
    for (const item of q) {
      try {
        const res = await fetch(item.endpoint, {
          method: item.method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(item.payload),
        });
        if (res.ok) synced++;
        else remain.push(item);
      } catch {
        remain.push(item);
      }
    }
    localStorage.setItem(OFFLINE_QUEUE_KEY, JSON.stringify(remain));
    if (synced > 0) {
      toast(`تمت مزامنة ${synced} عملية كانت محفوظة أوفلاين بنجاح`, "success");
    }
  }

  // Register TAB_META entries cleanly if TAB_META exists
  if (typeof TAB_META === "object" && TAB_META !== null) {
    TAB_META["inventory-pane"] = {
      title: "المخزون والبلوكات وقوائم الأسعار",
      subtitle: "تتبع البلوكات والشرائح ونسبة الاستفادة والهالك والأسعار الخاصة لكل عميل",
    };
    TAB_META["accounting-pane"] = {
      title: "المحاسبة، أعمار الديون والأمان",
      subtitle: "ميزان المراجعة، الأرباح والخسائر، أعمار الديون، إقفال الفترات، الصلاحيات والنسخ الاحتياطي",
    };
    TAB_META["ai-hub-pane"] = {
      title: "المساعد الذكي وكاشف الأخطاء والمقارنة",
      subtitle: "اسأل بالعربي عن أي حساب، راجع الشذوذ والأخطاء، وقارن فاتورة الكمبيوتر بالقياس اليدوي",
    };
  }

  // =========================================================================
  // TAB 1: INVENTORY, BLOCKS, WASTAGE & CLIENT PRICE LISTS
  // =========================================================================
  let cachedPriceLists = [];

  window.loadInventoryPane = async function () {
    await Promise.all([loadBlocksData(), loadWastageData(), loadPriceListsData()]);
  };

  async function loadBlocksData() {
    try {
      const res = await fetch("/api/inventory/blocks");
      if (!res.ok) return;
      const data = await res.json();
      const setT = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
      setT("v3-inv-blocks-cnt", fmtI(data.totals?.blocks_count || 0));
      setT("v3-inv-sold-area", `${fmtA(data.totals?.sold_area || 0)} م²`);
      setT("v3-inv-waste-area", `${fmtA(data.totals?.waste_area || 0)} م²`);
      setT("v3-inv-low-cnt", fmtI(data.totals?.low_stock_count || 0));

      const tbody = document.getElementById("v3-blocks-tbody");
      if (tbody) {
        const blocks = data.blocks || [];
        if (!blocks.length) {
          tbody.innerHTML = `<tr><td colspan="9" class="empty-state">لا توجد بلوكات مسجلة بعد</td></tr>`;
        } else {
          tbody.innerHTML = blocks.map((b) => `
            <tr>
              <td class="fw-bold" style="direction:ltr; text-align:center;">${esc(b.block_code)}</td>
              <td class="fw-bold">${esc(b.material_name)}</td>
              <td class="tabular-nums">${fmtI(b.sold_slabs)} شريحة • ${fmtA(b.sold_area)} م²</td>
              <td class="tabular-nums text-danger">${fmtA(b.waste_area)} م²</td>
              <td class="tabular-nums">${b.gross_area_m2 > 0 ? fmtA(b.remaining_area) + " م²" : "-"}</td>
              <td><span class="badge ${b.yield_pct >= 90 ? "badge-success" : "badge-warning"}">${b.yield_pct}%</span></td>
              <td class="tabular-nums fw-bold">${fmtM(b.sold_revenue)} ج</td>
              <td class="text-muted" style="font-size:12px;">${esc(b.clients)}</td>
              <td>
                <span class="badge ${b.low_stock ? "badge-danger" : "badge-primary"}">${b.low_stock ? "مخزون منخفض" : esc(b.status || "نشط")}</span>
              </td>
            </tr>
          `).join("");
        }
      }

      const matTbody = document.getElementById("v3-mat-sales-tbody");
      if (matTbody) {
        matTbody.innerHTML = (data.materials_summary || []).slice(0, 12).map((m) => `
          <tr>
            <td class="fw-bold">${esc(m.material_name)}</td>
            <td class="tabular-nums">${fmtI(m.invoices_cnt)}</td>
            <td class="tabular-nums">${fmtI(m.total_slabs)}</td>
            <td class="tabular-nums">${fmtA(m.total_area)} م²</td>
            <td class="tabular-nums">${fmtM(m.avg_price)} ج</td>
            <td class="tabular-nums fw-bold text-primary">${fmtM(m.total_revenue)} ج</td>
          </tr>
        `).join("");
      }
    } catch (e) {
      console.error(e);
    }
  }

  window.submitBlockForm = async function (ev) {
    ev.preventDefault();
    const payload = {
      block_code: (document.getElementById("v3-blk-code")?.value || "").trim(),
      material_name: (document.getElementById("v3-blk-mat")?.value || "").trim(),
      thickness_cm: parseFloat(document.getElementById("v3-blk-th")?.value) || 1.8,
      supplier_name: (document.getElementById("v3-blk-sup")?.value || "").trim(),
      cost_egp: parseFloat(document.getElementById("v3-blk-cost")?.value) || 0,
      gross_area_m2: parseFloat(document.getElementById("v3-blk-gross")?.value) || 0,
      notes: (document.getElementById("v3-blk-notes")?.value || "").trim(),
    };
    if (!payload.block_code || !payload.material_name) {
      toast("أدخل كود البلوك ونوع الخامة", "warning");
      return;
    }
    const res = await fetch("/api/inventory/blocks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.detail || "فشل حفظ البلوك", "error");
    toast(`تم حفظ البلوك ${payload.block_code} بنجاح`, "success");
    ev.target.reset();
    loadBlocksData();
  };

  async function loadWastageData() {
    try {
      const res = await fetch("/api/inventory/wastage");
      if (!res.ok) return;
      const data = await res.json();
      const tbody = document.getElementById("v3-wastage-tbody");
      if (!tbody) return;
      const items = data.items || [];
      if (!items.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">لا توجد شرائح مكسورة أو مستبعدة مسجلة بعد</td></tr>`;
        return;
      }
      tbody.innerHTML = items.map((w) => `
        <tr>
          <td class="tabular-nums text-muted">${esc(w.record_date || "-")}</td>
          <td style="direction:ltr; text-align:center;">${esc(w.block_code || "-")}</td>
          <td class="fw-bold">${esc(w.material_name)}</td>
          <td class="tabular-nums">${w.qty} × ${Number(w.length).toFixed(2)} × ${Number(w.width).toFixed(2)}</td>
          <td class="tabular-nums fw-bold text-danger">${fmtA(w.area)} م²</td>
          <td>${esc(w.reason || "-")}</td>
          <td><button type="button" class="btn btn-danger-soft btn-xs" onclick="deleteWastageRow(${w.id})"><i class="fa-solid fa-trash"></i></button></td>
        </tr>
      `).join("");
    } catch (e) {
      console.error(e);
    }
  }

  window.submitWastageForm = async function (ev) {
    ev.preventDefault();
    const payload = {
      block_code: (document.getElementById("v3-wst-blk")?.value || "-").trim(),
      material_name: (document.getElementById("v3-wst-mat")?.value || "").trim(),
      qty: parseFloat(document.getElementById("v3-wst-qty")?.value) || 1,
      length: parseFloat(document.getElementById("v3-wst-len")?.value) || 0,
      width: parseFloat(document.getElementById("v3-wst-wid")?.value) || 0,
      reason: (document.getElementById("v3-wst-reason")?.value || "كسر / مستبعد").trim(),
    };
    if (!payload.material_name || payload.length <= 0 || payload.width <= 0) {
      return toast("أدخل الخامة والطول والعرض بشكل صحيح", "warning");
    }
    const res = await fetch("/api/inventory/wastage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.detail || "فشل التسجيل", "error");
    toast(`تم تسجيل الهالك (${fmtA(d.area)} م²)`, "success");
    ev.target.reset();
    loadInventoryPane();
  };

  window.deleteWastageRow = async function (id) {
    const res = await fetch(`/api/inventory/wastage/${id}`, { method: "DELETE" });
    if (res.ok) {
      toast("تم حذف السجل", "success");
      loadInventoryPane();
    }
  };

  async function loadPriceListsData() {
    try {
      const res = await fetch("/api/price-lists");
      if (!res.ok) return;
      cachedPriceLists = await res.json();
      const tbody = document.getElementById("v3-pricelist-tbody");
      if (!tbody) return;
      if (!cachedPriceLists.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="empty-state">لم تُسجّل قوائم أسعار خاصة بعد — أضف سعر عميل ليُطبّق تلقائياً في الفاتورة</td></tr>`;
        return;
      }
      tbody.innerHTML = cachedPriceLists.map((p) => `
        <tr>
          <td class="fw-bold">${esc(p.client_name)}</td>
          <td>${esc(p.material_name)}</td>
          <td class="tabular-nums fw-bold text-primary">${fmtM(p.custom_price)}</td>
          <td><span class="badge badge-gold">${esc(p.currency || "EGP")}</span></td>
          <td><button type="button" class="btn btn-danger-soft btn-xs" onclick="deletePriceListRow(${p.id})"><i class="fa-solid fa-trash"></i></button></td>
        </tr>
      `).join("");
    } catch (e) {
      console.error(e);
    }
  }

  window.submitPriceListForm = async function (ev) {
    ev.preventDefault();
    const payload = {
      client_name: (document.getElementById("v3-pl-client")?.value || "").trim(),
      material_name: (document.getElementById("v3-pl-mat")?.value || "").trim(),
      custom_price: parseFloat(document.getElementById("v3-pl-price")?.value) || 0,
      currency: document.getElementById("v3-pl-curr")?.value || "EGP",
    };
    const res = await fetch("/api/price-lists", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.detail || "فشل حفظ السعر", "error");
    toast("تم حفظ السعر الخاص للعميل وسيُطبّق تلقائياً عند إنشاء الفاتورة", "success");
    ev.target.reset();
    loadPriceListsData();
  };

  window.deletePriceListRow = async function (id) {
    const res = await fetch(`/api/price-lists/${id}`, { method: "DELETE" });
    if (res.ok) {
      toast("تم حذف السعر الخاص", "success");
      loadPriceListsData();
    }
  };

  // Helper for invoice builder: auto-lookup client custom price
  window.lookupClientCustomPrice = function (clientName, materialName) {
    if (!clientName || !materialName || !cachedPriceLists.length) return null;
    const hit = cachedPriceLists.find(
      (p) => p.client_name.trim() === clientName.trim() && p.material_name.trim() === materialName.trim()
    );
    return hit ? Number(hit.custom_price) : null;
  };

  // =========================================================================
  // TAB 2: ACCOUNTING, AGING, P&L, TRIAL BALANCE, PERIODS, BACKUP & RBAC
  // =========================================================================
  window.loadAccountingPane = async function () {
    await Promise.all([
      loadAccountingOverview(),
      loadAgingTable(),
      loadPeriodsTable(),
      loadPersistenceStatus(),
      loadUsersTable(),
      loadAuditLogsTable(),
    ]);
  };

  async function loadAccountingOverview() {
    try {
      const [ovRes, digRes] = await Promise.all([
        fetch("/api/accounting/overview"),
        fetch("/api/accounting/owner-digest"),
      ]);
      if (ovRes.ok) {
        const ov = await ovRes.json();
        const p = ov.pnl || {};
        const setT = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
        setT("v3-pnl-rev", `${fmtM(p.total_revenue)} ج.م`);
        setT("v3-pnl-col", `${fmtM(p.total_collections)} ج.م`);
        setT("v3-pnl-cost", `${fmtM(p.total_costs)} ج.م`);
        setT("v3-pnl-cash", `${fmtM(p.net_cashflow)} ج.م`);

        const tbBody = document.getElementById("v3-tb-tbody");
        if (tbBody) {
          const rows = ov.trial_balance?.rows || [];
          tbBody.innerHTML = rows.map((r) => `
            <tr>
              <td class="fw-bold">${esc(r.account)}</td>
              <td class="tabular-nums text-primary">${r.debit > 0 ? fmtM(r.debit) : "—"}</td>
              <td class="tabular-nums text-success">${r.credit > 0 ? fmtM(r.credit) : "—"}</td>
            </tr>
          `).join("") + `
            <tr style="background:#eef3f8; font-weight:900;">
              <td>الإجمالي (${ov.trial_balance?.balanced ? "متوازن ✓" : "مراجعة"})</td>
              <td class="tabular-nums">${fmtM(ov.trial_balance?.total_debit)}</td>
              <td class="tabular-nums">${fmtM(ov.trial_balance?.total_credit)}</td>
            </tr>`;
        }

        const supBody = document.getElementById("v3-suppliers-tbody");
        if (supBody) {
          const sups = ov.suppliers || [];
          supBody.innerHTML = sups.length
            ? sups.map((s) => `
                <tr>
                  <td class="fw-bold">${esc(s.name)}</td>
                  <td class="tabular-nums">${fmtI(s.inv_cnt)}</td>
                  <td class="tabular-nums">${fmtM(s.billed)} ج</td>
                  <td class="tabular-nums text-success">${fmtM(s.paid)} ج</td>
                  <td class="tabular-nums fw-bold text-danger">${fmtM(s.payable)} ج</td>
                </tr>`).join("")
            : `<tr><td colspan="5" class="empty-state">لا يوجد موردون</td></tr>`;
        }

        if (typeof renderMonthlyBarsChart === "function") renderMonthlyBarsChart(ov.monthly || []);
        const curBody = document.getElementById("v3-currencies-wrap");
        if (curBody) {
          curBody.innerHTML = (ov.currencies || []).map((c) =>
            `<span class="badge badge-gold" style="font-size:12px; padding:6px 10px;">${esc(c.currency)}: ${fmtM(c.total)} (${c.cnt} فاتورة)</span>`
          ).join(" ");
        }
      }

      if (digRes.ok) {
        const dig = await digRes.json();
        const waBtn = document.getElementById("v3-owner-digest-wa");
        if (waBtn && dig.whatsapp_url) waBtn.href = dig.whatsapp_url;
      }
    } catch (e) {
      console.error(e);
    }
  }

  async function loadAgingTable() {
    try {
      const res = await fetch("/api/accounting/aging");
      if (!res.ok) return;
      const data = await res.json();
      const tbody = document.getElementById("v3-aging-tbody");
      if (!tbody) return;
      if (typeof renderAgingVisualBar === "function") renderAgingVisualBar(data.summary_buckets, data.total_receivables);
      const rows = data.clients || [];
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="8" class="empty-state">لا توجد مديونيات متأخرة</td></tr>`;
        return;
      }
      tbody.innerHTML = rows.map((r) => `
        <tr>
          <td class="fw-bold">${esc(r.client_name)}</td>
          <td class="tabular-nums fw-bold text-danger">${fmtM(r.remaining)} ج</td>
          <td class="tabular-nums">${fmtM(r.buckets["0_15"])}</td>
          <td class="tabular-nums">${fmtM(r.buckets["16_30"])}</td>
          <td class="tabular-nums">${fmtM(r.buckets["31_60"])}</td>
          <td class="tabular-nums text-danger">${fmtM(r.buckets["over_60"])}</td>
          <td>
            <span class="badge ${r.risk === "عالي" ? "badge-danger" : r.risk === "متوسط" ? "badge-warning" : "badge-success"}">
              ${r.risk} (${r.oldest_unpaid_days} يوم)
            </span>
          </td>
          <td>
            <a href="${esc(r.whatsapp_url)}" target="_blank" class="btn btn-whatsapp btn-xs">
              <i class="fa-brands fa-whatsapp"></i> تذكير
            </a>
          </td>
        </tr>
      `).join("");
    } catch (e) {
      console.error(e);
    }
  }

  async function loadPeriodsTable() {
    try {
      const res = await fetch("/api/accounting/periods");
      if (!res.ok) return;
      const rows = await res.json();
      const tbody = document.getElementById("v3-periods-tbody");
      if (!tbody) return;
      tbody.innerHTML = rows.map((p) => `
        <tr>
          <td class="fw-bold tabular-nums">${esc(p.period_ym)}</td>
          <td><span class="badge ${p.is_locked ? "badge-danger" : "badge-success"}">${p.is_locked ? "مقفولة 🔒" : "مفتوحة 🔓"}</span></td>
          <td class="text-muted" style="font-size:12px;">${esc(p.locked_by || "-")} ${esc(p.locked_at || "")}</td>
          <td>
            <button type="button" class="btn ${p.is_locked ? "btn-outline" : "btn-danger-soft"} btn-xs"
              onclick="toggleAccountingPeriod('${esc(p.period_ym)}', ${!p.is_locked})">
              ${p.is_locked ? "فتح الفترة" : "إقفال الشهر"}
            </button>
          </td>
        </tr>
      `).join("");
    } catch (e) {
      console.error(e);
    }
  }

  window.toggleAccountingPeriod = async function (ym, lock) {
    const res = await fetch("/api/accounting/periods/toggle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ period_ym: ym, lock }),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.detail || "تعذر تغيير حالة الفترة", "error");
    toast(`تم ${lock ? "إقفال" : "فتح"} الفترة ${ym}`, "success");
    loadPeriodsTable();
    loadAuditLogsTable();
  };

  async function loadPersistenceStatus() {
    try {
      const res = await fetch("/api/system/persistence-status");
      if (!res.ok) return;
      const d = await res.json();
      const box = document.getElementById("v3-persistence-status");
      if (!box) return;
      box.innerHTML = `
        <div style="display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between;">
          <div>
            <strong>حالة قاعدة البيانات:</strong>
            <span class="badge ${d.ephemeral_warning ? "badge-warning" : "badge-success"}">
              ${d.postgres_configured ? "PostgreSQL سحابي دائم ✓" : (d.is_vercel ? "SQLite على Vercel (يُنصح بالنسخ الاحتياطي أو ربط DATABASE_URL)" : "SQLite محلي دائم (" + d.db_size_kb + " KB)")}
            </span>
            <span class="badge badge-primary">إصدار: ${esc(d.db_version)}</span>
          </div>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <a href="${typeof buildDownloadUrl === "function" ? buildDownloadUrl("/api/backup/export-json") : "/api/backup/export-json"}" class="btn btn-primary btn-xs">
              <i class="fa-solid fa-download"></i> تحميل نسخة JSON
            </a>
            <a href="${typeof buildDownloadUrl === "function" ? buildDownloadUrl("/api/backup/export-db") : "/api/backup/export-db"}" class="btn btn-outline btn-xs">
              <i class="fa-solid fa-database"></i> تحميل SQLite (.db)
            </a>
            <label class="btn btn-gold btn-xs" style="cursor:pointer; margin:0;">
              <i class="fa-solid fa-upload"></i> استعادة JSON
              <input type="file" accept=".json" style="display:none;" onchange="handleRestoreBackupFile(event)">
            </label>
          </div>
        </div>
      `;
    } catch (e) {
      console.error(e);
    }
  }

  window.handleRestoreBackupFile = async function (ev) {
    const file = ev.target.files?.[0];
    if (!file) return;
    if (!confirm("تأكيد استعادة النسخة الاحتياطية؟ سيتم استبدال البيانات الحالية بمحتوى الملف.")) {
      ev.target.value = "";
      return;
    }
    try {
      const snapshot = JSON.parse(await file.text());
      const res = await fetch("/api/backup/restore-json", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ snapshot, confirm: true }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || "فشل الاستعادة");
      toast("تمت استعادة النسخة الاحتياطية بنجاح!", "success");
      loadAccountingPane();
    } catch (err) {
      toast(err.message || "ملف نسخة احتياطية غير صالح", "error");
    } finally {
      ev.target.value = "";
    }
  };

  async function loadUsersTable() {
    try {
      const res = await fetch("/api/users");
      if (!res.ok) return;
      const rows = await res.json();
      const tbody = document.getElementById("v3-users-tbody");
      if (!tbody) return;
      const roleLabels = { admin: "مدير كامل", accountant: "محاسب", viewer: "عرض فقط" };
      tbody.innerHTML = rows.map((u) => `
        <tr>
          <td class="fw-bold">${esc(u.username)}</td>
          <td>${esc(u.full_name || "-")}</td>
          <td><span class="badge ${u.role === "admin" ? "badge-gold" : "badge-primary"}">${roleLabels[u.role] || esc(u.role)}</span></td>
          <td>${u.username === "admin" ? '<span class="text-muted">محمي</span>' : `<button type="button" class="btn btn-danger-soft btn-xs" onclick="deleteErpUser(${u.id})"><i class="fa-solid fa-trash"></i></button>`}</td>
        </tr>
      `).join("");
    } catch (e) {
      console.error(e);
    }
  }

  window.submitNewUserForm = async function (ev) {
    ev.preventDefault();
    const payload = {
      username: (document.getElementById("v3-u-name")?.value || "").trim(),
      full_name: (document.getElementById("v3-u-full")?.value || "").trim(),
      password: (document.getElementById("v3-u-pass")?.value || "").trim(),
      role: document.getElementById("v3-u-role")?.value || "accountant",
    };
    const res = await fetch("/api/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.detail || "تعذر إضافة المستخدم", "error");
    toast(`تم إنشاء المستخدم ${payload.username} بصلاحية ${payload.role}`, "success");
    ev.target.reset();
    loadUsersTable();
    loadAuditLogsTable();
  };

  window.deleteErpUser = async function (id) {
    const res = await fetch(`/api/users/${id}`, { method: "DELETE" });
    if (res.ok) {
      toast("تم حذف المستخدم", "success");
      loadUsersTable();
    }
  };

  async function loadAuditLogsTable() {
    try {
      const res = await fetch("/api/audit-logs?limit=40");
      if (!res.ok) return;
      const rows = await res.json();
      const tbody = document.getElementById("v3-audit-tbody");
      if (!tbody) return;
      tbody.innerHTML = rows.map((a) => `
        <tr>
          <td class="tabular-nums text-muted" style="font-size:11px;">${esc(a.created_at || "")}</td>
          <td class="fw-bold">${esc(a.username)} <span class="badge badge-primary" style="font-size:10px;">${esc(a.role)}</span></td>
          <td><span class="badge badge-gold">${esc(a.action)} • ${esc(a.entity_type)}</span></td>
          <td style="font-size:12px;">${esc(a.summary)}</td>
        </tr>
      `).join("");
    } catch (e) {
      console.error(e);
    }
  }

  // =========================================================================
  // TAB 3: ARABIC AI ASSISTANT, ANOMALY DETECTOR & MEASUREMENT COMPARATOR
  // =========================================================================
  window.loadAiHubPane = async function () {
    await loadAnomaliesList();
  };

  window.askAiAssistant = async function (presetQuestion) {
    const inp = document.getElementById("v3-ai-input");
    const q = (presetQuestion || inp?.value || "").trim();
    if (!q) return toast("اكتب سؤالك بالعربي أولاً", "warning");
    if (inp && !presetQuestion) inp.value = "";

    const feed = document.getElementById("v3-ai-chat-feed");
    if (feed) {
      feed.innerHTML += `<div style="background:#eef3f8; padding:10px 14px; border-radius:10px; margin-bottom:8px; font-weight:700; color:#0f2942;">👤 ${esc(q)}</div>`;
    }

    try {
      const res = await fetch("/api/ai/assistant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || "تعذر الإجابة");
      const formatted = esc(d.answer || "").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br>");
      const actionBtn = d.action_url
        ? `<div style="margin-top:8px;"><a href="${typeof buildDownloadUrl === "function" ? buildDownloadUrl(d.action_url) : d.action_url}" target="_blank" class="btn btn-danger-soft btn-xs"><i class="fa-solid fa-file-pdf"></i> ${esc(d.action_label || "فتح الكشف")}</a></div>`
        : "";
      if (feed) {
        feed.innerHTML += `<div style="background:#ffffff; border:1px solid #cbd5e1; border-right:4px solid #c8943a; padding:12px 14px; border-radius:10px; margin-bottom:10px; line-height:1.7;">🤖 ${formatted}${actionBtn}</div>`;
        feed.scrollTop = feed.scrollHeight;
      }
    } catch (err) {
      toast(err.message, "error");
    }
  };

  window.loadAnomaliesList = async function () {
    try {
      const res = await fetch("/api/ai/anomalies");
      if (!res.ok) return;
      const d = await res.json();
      const badge = document.getElementById("v3-anomaly-count");
      if (badge) badge.textContent = `${d.count} تنبيه`;
      const list = document.getElementById("v3-anomalies-list");
      if (!list) return;
      if (!d.alerts?.length) {
        list.innerHTML = `<div class="badge badge-success" style="padding:10px 14px; font-size:13px;">✓ ممتاز — لا توجد أخطاء شاذة أو تكرارات في البيانات الحالية</div>`;
        return;
      }
      list.innerHTML = d.alerts.map((a) => `
        <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; padding:10px 12px; border:1px solid #fecaca; background:#fffbeb; border-radius:8px; margin-bottom:8px;">
          <div>
            <span class="badge ${a.severity === "مرتفع" ? "badge-danger" : "badge-warning"}">${esc(a.category)}</span>
            <strong style="margin-right:6px;">${esc(a.title)}</strong>
            <div style="font-size:12px; color:#475569; margin-top:3px;">${esc(a.detail)}</div>
          </div>
          ${a.invoice_id ? `<button type="button" class="btn btn-outline btn-xs" onclick="viewInvoiceDetail(${a.invoice_id})">مراجعة</button>` : ""}
        </div>
      `).join("");
    } catch (e) {
      console.error(e);
    }
  };

  window.runMeasurementCompare = async function (ev) {
    ev.preventDefault();
    const payload = {
      material_name: (document.getElementById("v3-cmp-mat")?.value || "رويال 1.8سم").trim(),
      width_m: parseFloat(document.getElementById("v3-cmp-width")?.value) || 0.80,
      price_per_m2: parseFloat(document.getElementById("v3-cmp-price")?.value) || 360,
      computer_text: document.getElementById("v3-cmp-comp")?.value || "",
      handwritten_text: document.getElementById("v3-cmp-hand")?.value || "",
    };
    const res = await fetch("/api/tools/compare-measurements", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.detail || "تأكد من إدخال الأطوال", "warning");
    const out = document.getElementById("v3-cmp-result");
    if (out) {
      out.style.display = "block";
      out.innerHTML = `
        <div style="display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:8px;">
          <div style="background:#f8fafc; padding:10px; border-radius:8px; border:1px solid #cbd5e1; text-align:center;">
            <div style="font-size:11px; color:#475569;">متوسط الكمبيوتر (${d.computer_count} شريحة)</div>
            <div class="fw-bold tabular-nums" style="font-size:16px;">${d.avg_computer_m} م</div>
          </div>
          <div style="background:#f0fdf4; padding:10px; border-radius:8px; border:1px solid #86efac; text-align:center;">
            <div style="font-size:11px; color:#065f46;">متوسط القياس اليدوي (${d.handwritten_count} شريحة)</div>
            <div class="fw-bold tabular-nums" style="font-size:16px; color:#047857;">${d.avg_handwritten_m} م</div>
          </div>
          <div style="background:#fffbeb; padding:10px; border-radius:8px; border:1px solid #fcd34d; text-align:center;">
            <div style="font-size:11px; color:#92400e;">معدل الزيادة الطبيعي المقترح</div>
            <div class="fw-bold tabular-nums" style="font-size:16px; color:#b45309;">+${d.suggested_natural_increase_cm} سم</div>
          </div>
          <div style="background:#eff6ff; padding:10px; border-radius:8px; border:1px solid #93c5fd; text-align:center;">
            <div style="font-size:11px; color:#1e3a8a;">الزيادة المتوقعة</div>
            <div class="fw-bold tabular-nums" style="font-size:15px; color:#1d4ed8;">+${fmtA(d.area_increase_m2)} م² / +${fmtM(d.value_increase_egp)} ج</div>
          </div>
        </div>
      `;
    }
  };

  // Preload custom price lists once user logs in so invoice builder can use them
  setTimeout(() => {
    updateOfflineBanner();
    loadPriceListsData();
  }, 1500);

  // --- v3.0 UI Overhaul: Visual Charts, Sub-Tabs, Floating AI Drawer & Mobile Nav ---
  window.switchV3AccSubtab = function (panelId, btn) {
    document.querySelectorAll(".v3-acc-subpanel").forEach((el) => {
      el.style.display = el.id === panelId ? "block" : "none";
    });
    document.querySelectorAll(".v3-subtab-btn").forEach((b) => b.classList.remove("active"));
    if (btn) btn.classList.add("active");
  };

  window.toggleQuickAiDrawer = function (force) {
    const dr = document.getElementById("v3-ai-drawer");
    if (!dr) return;
    const isOpen = typeof force === "boolean" ? force : !dr.classList.contains("open");
    dr.classList.toggle("open", isOpen);
    if (isOpen) document.getElementById("v3-quick-ai-input")?.focus();
  };

  window.askQuickAi = async function (preset) {
    const inp = document.getElementById("v3-quick-ai-input");
    const q = (preset || inp?.value || "").trim();
    if (!q) return;
    if (inp && !preset) inp.value = "";
    const feed = document.getElementById("v3-quick-ai-feed");
    if (feed) {
      feed.innerHTML += `<div style="background:#e8f0f8; padding:8px 11px; border-radius:10px; margin-bottom:7px; font-weight:800; font-size:12.5px; color:#0f2942;">👤 ${esc(q)}</div>`;
    }
    try {
      const res = await fetch("/api/ai/assistant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || "تعذر الإجابة");
      const formatted = esc(d.answer || "").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br>");
      const act = d.action_url
        ? `<div style="margin-top:6px;"><a href="${typeof buildDownloadUrl === "function" ? buildDownloadUrl(d.action_url) : d.action_url}" target="_blank" class="btn btn-danger-soft btn-xs"><i class="fa-solid fa-file-pdf"></i> ${esc(d.action_label || "فتح PDF")}</a></div>`
        : "";
      if (feed) {
        feed.innerHTML += `<div style="background:#fff; border:1px solid #cbd5e1; border-right:3px solid #c8943a; padding:9px 11px; border-radius:10px; margin-bottom:9px; font-size:12.5px; line-height:1.65;">🤖 ${formatted}${act}</div>`;
        feed.scrollTop = feed.scrollHeight;
      }
    } catch (e) {
      toast(e.message, "error");
    }
  };

  window.renderAgingVisualBar = function (buckets, total) {
    const bar = document.getElementById("v3-aging-bar");
    const leg = document.getElementById("v3-aging-legend");
    if (!bar || !leg || !buckets) return;
    const t = Math.max(Number(total || 0), 0.01);
    const segs = [
      { key: "0_15", label: "0–15 يوم", cls: "v3-aging-seg-0", color: "#10b981" },
      { key: "16_30", label: "16–30 يوم", cls: "v3-aging-seg-1", color: "#f59e0b" },
      { key: "31_60", label: "31–60 يوم", cls: "v3-aging-seg-2", color: "#f97316" },
      { key: "over_60", label: "+60 يوم", cls: "v3-aging-seg-3", color: "#dc2626" },
    ];
    bar.innerHTML = segs.map((s) => {
      const val = Number(buckets[s.key] || 0);
      const pct = Math.max(0, (val / t) * 100);
      return pct > 0 ? `<div class="${s.cls}" style="width:${pct.toFixed(1)}%;" title="${s.label}: ${fmtM(val)} ج.م"></div>` : "";
    }).join("");
    leg.innerHTML = segs.map((s) => {
      const val = Number(buckets[s.key] || 0);
      return `<span><i class="v3-dot" style="background:${s.color};"></i>${s.label}: <strong class="tabular-nums">${fmtM(val)} ج</strong></span>`;
    }).join("");
  };

  window.renderMonthlyBarsChart = function (monthly) {
    const wrap = document.getElementById("v3-monthly-chart");
    if (!wrap) return;
    if (!monthly || !monthly.length) {
      wrap.innerHTML = `<div class="empty-state">لا توجد بيانات شهرية كافية</div>`;
      return;
    }
    const maxV = Math.max(...monthly.map((m) => Math.max(m.sales || 0, m.collected || 0)), 1);
    wrap.innerHTML = monthly.slice(-8).map((m) => {
      const hs = Math.max(6, Math.round(((m.sales || 0) / maxV) * 114));
      const hc = Math.max(6, Math.round(((m.collected || 0) / maxV) * 114));
      return `
        <div class="v3-m-col" title="شهر ${esc(m.ym)} | مبيعات: ${fmtM(m.sales)} ج | تحصيل: ${fmtM(m.collected)} ج">
          <div class="v3-m-bars">
            <div class="v3-bar-sales" style="height:${hs}px;"></div>
            <div class="v3-bar-col" style="height:${hc}px;"></div>
          </div>
          <div class="v3-m-lbl">${esc(m.ym)}</div>
        </div>
      `;
    }).join("");
  };

  window.syncMobileBottomNav = function (tabId) {
    document.querySelectorAll(".v3-mnav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.mtab === tabId);
    });
  };

})();
