/* ==========================================================================
   منظومة القرش للرخام والجرانيت - المنصة التنفيذية المطورة (v5)
   جميع الحسابات والأرقام تعتمد مباشرةً على قاعدة البيانات الحية بدون أي تعديل.
   ========================================================================== */

(function attachAuthFetchInterceptor() {
  const originalFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    init = init ? Object.assign({}, init) : {};
    const token = localStorage.getItem("erp_token");
    if (token) {
      if (init.headers instanceof Headers) {
        if (!init.headers.has("Authorization")) {
          init.headers.set("Authorization", "Bearer " + token);
        }
      } else {
        init.headers = Object.assign({}, init.headers || {});
        if (!init.headers["Authorization"] && !init.headers["authorization"]) {
          init.headers["Authorization"] = "Bearer " + token;
        }
      }
    }
    return originalFetch(input, init);
  };
})();

/* ==================== GLOBAL STATE ==================== */
let materialsList = [];
let clientsList = [];
let currentViewingInvoiceId = null;
let repoTreeData = [];
let selectedRepoFolder = null;
let currentArchiveFilterClient = "";
let currentStatementClient = "";
let currentStatementData = null;
let currentStatementFilter = "all";
let currentActiveTab = "dashboard-pane";
let appInitialized = false;
let confirmModalCallback = null;
let smartSelectedFile = null;
let smartLastResult = null;
let pendingSmartAttachmentFile = null;
let currentVipTypeFilter = "all";
let currentClientsTypeFilter = "all";
let convSourceInvoice = null;

const SPECIAL_EXCEL_CLIENTS = new Set([
  "الحاج صلاح",
  "صديق جعفر",
  "عيسى",
  "شركة ألفا (علي السيوفي وأحمد رضا)",
  "مصطفى شيخون"
]);

const VIP_PRIORITY_ORDER = [
  "الحاج صلاح",
  "مصطفى شيخون",
  "عيسى",
  "شركة ألفا (علي السيوفي وأحمد رضا)",
  "صديق جعفر"
];

function isSupplierAccount(clientOrName) {
  if (!clientOrName) return false;
  if (typeof clientOrName === "object") {
    if (clientOrName.account_type) return clientOrName.account_type === "supplier";
    return clientOrName.name === "عيسى";
  }
  const found = clientsList.find((c) => c.name === clientOrName);
  if (found && found.account_type) return found.account_type === "supplier";
  return clientOrName === "عيسى";
}

const TAB_META = {
  "dashboard-pane": {
    title: "لوحة التحكم التنفيذية",
    subtitle: "ملخص حي ودقيق لجميع الحسابات والفواتير والمدفوعات"
  },
  "new-invoice-pane": {
    title: "الفاتورة الرسمية (الاسطنبة)",
    subtitle: "إنشاء وتعديل الفواتير بحساب تلقائي للمسطحات وملخص الجرار"
  },
  "archive-pane": {
    title: "أرشيف الفواتير الكامل",
    subtitle: "بحث فوري، تصفية حسب العميل والحالة، وتصدير PDF وإكسيل"
  },
  "clients-pane": {
    title: "حسابات العملاء والموردين",
    subtitle: "متابعة الأرصدة الحية وكشوف الحسابات والمدفوعات"
  },
  "repository-pane": {
    title: "مستودع الملفات والشغل",
    subtitle: "استعراض ومعاينة وتحميل ملفات الإكسيل والـ PDF والصور"
  },
  "prices-pane": {
    title: "قائمة الأسعار والخامات",
    subtitle: "إدارة الخامات وأسعارها الافتراضية للإدراج السريع في الفواتير"
  }
};

/* ==================== UTILITY HELPERS ==================== */
function escapeHtml(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtMoney(val) {
  const n = Number(val || 0);
  return n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  });
}

function fmtArea(val) {
  const n = Number(val || 0);
  return n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 3
  });
}

function fmtInt(val) {
  return Math.round(Number(val || 0)).toLocaleString("en-US");
}

function todayISO() {
  return new Date().toISOString().split("T")[0];
}

function getAuthQuery() {
  const token = localStorage.getItem("erp_token");
  return token ? `?token=${encodeURIComponent(token)}` : "";
}

function buildDownloadUrl(path, forceDownload = false) {
  let url = path;
  if (forceDownload) {
    url = url.includes("?") ? `${url}&download=1` : `${url}?download=1`;
  }
  const q = getAuthQuery();
  if (!q) return url;
  return url.includes("?") ? `${url}&${q.slice(1)}` : `${url}${q}`;
}

async function syncAllDiskFiles() {
  const btn = document.getElementById("btn-sync-disk");
  const prevHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> <span class="hide-mobile">جاري المزامنة...</span>`;
  }
  try {
    const res = await fetch("/api/sync-disk", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "تعذرت المزامنة مع الجهاز");
    showToast(data.message || "تمت مزامنة ملفات الجهاز بنجاح", "success", 4500);
    if (currentActiveTab === "repository-pane") await loadRepository();
  } catch (err) {
    showToast(err.message || "حدث خطأ أثناء مزامنة الجهاز", "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = prevHtml;
    }
  }
}

/* ==================== TOAST NOTIFICATIONS & CONFIRM MODAL ==================== */
function showToast(message, type = "info", duration = 4200) {
  const container = document.getElementById("toast-container");
  if (!container) return;

  const icons = {
    success: "fa-circle-check",
    error: "fa-circle-exclamation",
    warning: "fa-triangle-exclamation",
    info: "fa-circle-info"
  };

  const toast = document.createElement("div");
  toast.className = `toast-item toast-${type}`;
  toast.innerHTML = `
    <i class="fa-solid ${icons[type] || icons.info} toast-icon"></i>
    <div class="toast-msg">${escapeHtml(message)}</div>
    <button type="button" class="toast-close" aria-label="إغلاق"><i class="fa-solid fa-xmark"></i></button>
  `;

  const removeToast = () => {
    toast.style.opacity = "0";
    toast.style.transform = "translateY(8px)";
    toast.style.transition = "opacity 0.18s ease, transform 0.18s ease";
    setTimeout(() => toast.remove(), 190);
  };

  toast.querySelector(".toast-close").addEventListener("click", removeToast);
  container.appendChild(toast);

  if (duration > 0) {
    setTimeout(removeToast, duration);
  }
}

function showConfirmModal(title, message, onConfirm, okLabel = "تأكيد", okClass = "btn-danger") {
  const modal = document.getElementById("confirm-modal");
  const titleEl = document.getElementById("confirm-modal-title");
  const msgEl = document.getElementById("confirm-modal-msg");
  const okBtn = document.getElementById("confirm-modal-ok-btn");
  if (!modal || !okBtn) {
    if (window.confirm(message)) onConfirm();
    return;
  }

  titleEl.innerHTML = `<i class="fa-solid fa-triangle-exclamation text-danger"></i> ${escapeHtml(title)}`;
  msgEl.textContent = message;
  okBtn.textContent = okLabel;
  okBtn.className = `btn ${okClass}`;
  confirmModalCallback = onConfirm;

  okBtn.onclick = async () => {
    const cb = confirmModalCallback;
    closeConfirmModal();
    if (typeof cb === "function") await cb();
  };

  modal.classList.add("open");
}

function closeConfirmModal() {
  const modal = document.getElementById("confirm-modal");
  if (modal) modal.classList.remove("open");
  confirmModalCallback = null;
}

function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("open");
}

function closeModals() {
  document.querySelectorAll(".modal-overlay").forEach((m) => m.classList.remove("open"));
  confirmModalCallback = null;
}

/* ==================== NAVIGATION & SHELL ==================== */
function toggleMobileSidebar(forceState) {
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  if (!sidebar || !backdrop) return;

  const isOpen = typeof forceState === "boolean"
    ? forceState
    : !sidebar.classList.contains("mobile-open");

  sidebar.classList.toggle("mobile-open", isOpen);
  backdrop.classList.toggle("mobile-open", isOpen);
}

function switchTab(targetId) {
  currentActiveTab = targetId;

  document.querySelectorAll(".nav-tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === targetId);
  });

  document.querySelectorAll(".tab-pane").forEach((pane) => {
    pane.style.display = pane.id === targetId ? "block" : "none";
  });

  const meta = TAB_META[targetId];
  if (meta) {
    const tEl = document.getElementById("topbar-page-title");
    const sEl = document.getElementById("topbar-page-subtitle");
    if (tEl) tEl.textContent = meta.title;
    if (sEl) sEl.textContent = meta.subtitle;
  }

  toggleMobileSidebar(false);
  if (typeof syncMobileBottomNav === "function") syncMobileBottomNav(targetId);

  if (targetId === "dashboard-pane") loadDashboardStats();
  else if (targetId === "archive-pane") loadInvoicesArchive();
  else if (targetId === "clients-pane") loadClientsList();
  else if (targetId === "repository-pane") loadRepository();
  else if (targetId === "prices-pane") renderPricesTab();
  else if (targetId === "accounting-pane" && typeof loadAccountingPane === "function") loadAccountingPane();
  else if (targetId === "ai-hub-pane" && typeof loadAiHubPane === "function") loadAiHubPane();

  window.scrollTo({ top: 0, behavior: "smooth" });
}

function initTabs() {
  document.querySelectorAll(".nav-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchTab(btn.dataset.tab);
    });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModals();
      toggleMobileSidebar(false);
    }
  });
}

async function refreshCurrentView() {
  await Promise.all([loadMaterials(), loadClients()]);
  if (currentActiveTab === "dashboard-pane") await loadDashboardStats();
  else if (currentActiveTab === "archive-pane") await loadInvoicesArchive();
  else if (currentActiveTab === "clients-pane") await loadClientsList();
  else if (currentActiveTab === "repository-pane") await loadRepository();
  else if (currentActiveTab === "prices-pane") renderPricesTab();
  showToast("تم تحديث البيانات بنجاح", "success", 2200);
}

function openQuickNewInvoice() {
  setupInitialInvoiceRows();
  switchTab("new-invoice-pane");
  const clientInput = document.getElementById("meta-client-name");
  if (clientInput) clientInput.focus();
}

function startNewInvoiceForClient(clientName) {
  closeModals();
  setupInitialInvoiceRows();
  const clientInput = document.getElementById("meta-client-name");
  if (clientInput) clientInput.value = clientName || "";
  switchTab("new-invoice-pane");
  const invNoInput = document.getElementById("meta-inv-no");
  if (invNoInput) invNoInput.focus();
}

/* ==================== DASHBOARD & VIP ACCOUNTS ==================== */
async function loadDashboardStats() {
  const dateLbl = document.getElementById("hero-date-label");
  if (dateLbl) {
    try {
      const formatted = new Intl.DateTimeFormat("ar-EG", {
        weekday: "long",
        year: "numeric",
        month: "long",
        day: "numeric"
      }).format(new Date());
      dateLbl.textContent = `محدث لحظياً • ${formatted}`;
    } catch {
      dateLbl.textContent = "نظام محاسبي محدث لحظياً من قاعدة البيانات";
    }
  }

  try {
    const [statsRes, clientsRes] = await Promise.all([
      fetch("/api/dashboard/stats"),
      fetch("/api/clients")
    ]);
    if (!statsRes.ok) throw new Error("فشل تحميل الإحصائيات");
    const data = await statsRes.json();
    const clients = clientsRes.ok ? await clientsRes.json() : clientsList;
    if (Array.isArray(clients)) {
      clientsList = clients;
      syncClientsDatalistAndSelect();
    }

    const setEl = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = val;
    };

    const heroPdfBtn = document.getElementById("hero-hs-pdf-btn");
    if (heroPdfBtn) {
      heroPdfBtn.href = buildDownloadUrl(`/api/clients/${encodeURIComponent("الحاج صلاح")}/statement/pdf`);
    }

    setEl("stat-sales", fmtMoney(data.clients_sales ?? data.total_sales));
    setEl("stat-paid", fmtMoney(data.clients_paid ?? data.total_paid));
    setEl("stat-receivables", `${fmtMoney(data.clients_receivables ?? data.total_receivables)} ج.م`);
    setEl("stat-suppliers-payable", `${fmtMoney(data.suppliers_payable ?? 0)} ج.م`);
    setEl("stat-suppliers-purchases", fmtMoney(data.suppliers_purchases ?? 0));
    setEl("stat-suppliers-paid", fmtMoney(data.suppliers_paid ?? 0));
    setEl("stat-net-position", `${fmtMoney(data.net_position ?? data.total_receivables)} ج.م`);
    setEl("stat-area", `${fmtArea(data.total_area)} م²`);
    setEl("stat-pieces", fmtInt(data.total_pieces));
    setEl("stat-inv-count", fmtInt(data.inv_count));
    setEl("stat-clients-count", `${fmtInt(data.clients_count_only ?? 0)} عميل • ${fmtInt(data.suppliers_count_only ?? 0)} مورد`);
    setEl("stat-disk-files", fmtInt(data.disk_files_count));
    setEl("stat-expenses", `${fmtMoney(data.total_expenses || 0)} ج.م`);

    const outsideNoteEl = document.getElementById("stat-outside-note");
    if (outsideNoteEl) {
      if ((data.outside_count || 0) > 0) {
        outsideNoteEl.textContent = `بخلاف ${data.outside_count} فاتورة خارج الحساب (${fmtMoney(data.outside_total)} ج.م)`;
      } else {
        outsideNoteEl.textContent = "مطابق تماماً لكشوف الحسابات";
      }
    }

    renderVipCards(clientsList);
    renderDashboardRecentInvoices(data.recent_invoices || []);
    renderDashboardTopMaterials(data.top_materials || []);
  } catch (err) {
    console.error("Dashboard load error:", err);
    showToast("تعذر تحميل إحصائيات لوحة التحكم", "error");
  }
}

function setVipTypeFilter(type) {
  currentVipTypeFilter = type || "all";
  document.querySelectorAll("#vip-type-pills .filter-pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.vipType === currentVipTypeFilter);
  });
  renderVipCards(clientsList);
}

function renderVipCards(clients) {
  const grid = document.getElementById("vip-accounts-grid");
  if (!grid) return;

  const filtered = (clients || []).filter((c) => {
    if (currentVipTypeFilter === "client") return !isSupplierAccount(c);
    if (currentVipTypeFilter === "supplier") return isSupplierAccount(c);
    return true;
  });

  if (!filtered.length) {
    grid.innerHTML = `<div class="empty-state"><i class="fa-solid fa-users-slash"></i>لا توجد حسابات في هذا التصنيف حالياً</div>`;
    return;
  }

  const ordered = [...filtered].sort((a, b) => {
    const ia = VIP_PRIORITY_ORDER.indexOf(a.name);
    const ib = VIP_PRIORITY_ORDER.indexOf(b.name);
    if (ia !== -1 && ib !== -1) return ia - ib;
    if (ia !== -1) return -1;
    if (ib !== -1) return 1;
    return (b.net_remaining || 0) - (a.net_remaining || 0);
  });

  grid.innerHTML = ordered.map((c) => {
    const isFeatured = c.name === "الحاج صلاح";
    const isSupplier = isSupplierAccount(c);
    const hasExcel = SPECIAL_EXCEL_CLIENTS.has(c.name);
    const safeName = escapeHtml(c.name);
    const encodedName = encodeURIComponent(c.name);
    const initial = escapeHtml((c.name || "؟").trim().charAt(0));
    const roleBadge = isSupplier
      ? `<span class="badge badge-supplier"><i class="fa-solid fa-truck-field"></i> مورد (علينا)</span>`
      : isFeatured
        ? `<span class="badge badge-gold"><i class="fa-solid fa-star"></i> عميل رئيسي</span>`
        : `<span class="badge badge-primary">عميل (لنا)</span>`;

    const outsideHtml = (c.outside_count || 0) > 0
      ? `<div class="vip-outside-pill" style="display:flex; flex-direction:column; gap:3px; padding:7px 10px; line-height:1.45;">
          <div><i class="fa-solid fa-gem"></i> <strong>الفولاكوس (${c.outside_count}):</strong> إجمالي ${fmtMoney(c.outside_total_invoiced || 0)} • واصل ${fmtMoney(c.outside_total_paid || 0)} • متبقي <strong>${fmtMoney(c.outside_net_remaining || 0)} ج</strong></div>
          <div style="color:#0f2942; font-weight:900; border-top:1px dashed rgba(146,64,14,0.3); padding-top:3px;"><i class="fa-solid fa-layer-group"></i> إجمالي الكل عند ${safeName}: واصل ${fmtMoney(c.combined_total_paid || 0)} • متبقي كلي <strong style="color:#b91c1c;">${fmtMoney(c.combined_net_remaining || 0)} ج</strong></div>
        </div>`
      : "";

    const pdfUrl = buildDownloadUrl(`/api/clients/${encodedName}/statement/pdf`);
    const excelUrl = buildDownloadUrl(`/api/special-files/${encodedName}/download`);

    return `
      <div class="vip-card ${isFeatured ? "featured" : ""} ${isSupplier ? "supplier" : ""}">
        <div class="vip-card-head">
          <div class="vip-identity">
            <div class="vip-avatar">${initial}</div>
            <div>
              <div class="vip-name">${safeName}</div>
              <div class="vip-meta-line">${fmtInt(c.invoices_count)} فاتورة معتمدة • ${fmtInt(c.payments_count || 0)} دفعة</div>
            </div>
          </div>
          ${roleBadge}
        </div>

        <div class="vip-metrics">
          <div class="vip-metric-cell">
            <span>${isSupplier ? "التوريدات" : "الفواتير"}</span>
            <strong>${fmtMoney(c.total_invoiced)}</strong>
          </div>
          <div class="vip-metric-cell paid">
            <span>${isSupplier ? "المسدد له" : "الواصل"}</span>
            <strong>${fmtMoney(c.total_paid)}</strong>
          </div>
          <div class="vip-metric-cell ${isSupplier && (c.net_remaining || 0) < 0 ? "paid" : "due"}">
            <span>${isSupplier ? ((c.net_remaining || 0) < 0 ? "لنا عنده (رصيد)" : "له عندنا") : "لنا عنده"}</span>
            <strong>${fmtMoney(isSupplier && (c.net_remaining || 0) < 0 ? Math.abs(c.net_remaining) : c.net_remaining)}</strong>
          </div>
        </div>

        ${outsideHtml}

        <div class="vip-actions">
          <button type="button" class="btn btn-primary btn-xs" data-action="statement" data-client="${safeName}">
            <i class="fa-solid fa-eye"></i> كشف الحساب
          </button>
          <a href="${pdfUrl}" target="_blank" class="btn btn-danger-soft btn-xs" title="عرض كشف PDF في تاب جديدة">
            <i class="fa-solid fa-eye"></i> عرض PDF
          </a>
          ${hasExcel ? `
            <a href="${excelUrl}" target="_blank" class="btn btn-outline btn-xs" title="تحميل شيت إكسيل">
              <i class="fa-solid fa-file-excel text-success"></i> إكسيل
            </a>
          ` : ""}
          <button type="button" class="btn btn-success btn-xs" data-action="payment" data-client="${safeName}" title="تسجيل دفعة جديدة أو قديمة">
            <i class="fa-solid fa-plus"></i> دفعة
          </button>
          <button type="button" class="btn btn-outline btn-xs" data-action="invoice" data-client="${safeName}" title="إنشاء فاتورة بضاعة عادية">
            <i class="fa-solid fa-file-circle-plus"></i> ${isSupplier ? "فاتورة بضاعة" : "فاتورة"}
          </button>
          ${isSupplier ? `
            <button type="button" class="btn btn-gold btn-xs" data-action="sawing" data-client="${safeName}" title="حاسبة النشر واللمعة">
              <i class="fa-solid fa-industry"></i> نشر ولمعة
            </button>
          ` : ""}
        </div>
      </div>
    `;
  }).join("");

  grid.querySelectorAll("button[data-action]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const client = btn.dataset.client;
      const action = btn.dataset.action;
      if (action === "statement") showClientStatement(client);
      else if (action === "payment") openAddPaymentModal(client);
      else if (action === "invoice") startNewInvoiceForClient(client);
      else if (action === "sawing") openSawingPolishingModal(client);
    });
  });
}

function renderDashboardRecentInvoices(invoices) {
  const tbody = document.getElementById("recent-invoices-tbody");
  if (!tbody) return;

  if (!invoices.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="empty-state">لا توجد فواتير مسجلة حتى الآن</td></tr>`;
    return;
  }

  tbody.innerHTML = invoices.map((inv) => {
    const isOutside = (inv.status || "").includes("خارج الحساب");
    const pdfUrl = buildDownloadUrl(`/api/invoices/${inv.id}/export-pdf`);
    const excelUrl = buildDownloadUrl(`/api/invoices/${inv.id}/export-excel`);

    return `
      <tr>
        <td class="cell-nowrap">
          <div class="fw-bold text-primary">${escapeHtml(inv.invoice_no)}</div>
          ${isOutside ? `<span class="badge badge-warning">خارج الحساب</span>` : ""}
        </td>
        <td class="cell-nowrap">
          <button type="button" class="client-name-link" data-open-stmt="${escapeHtml(inv.client_name)}">
            ${escapeHtml(inv.client_name)}
          </button>
        </td>
        <td class="text-muted tabular-nums cell-nowrap">${escapeHtml(inv.invoice_date)}</td>
        <td class="fw-bold tabular-nums cell-nowrap">${fmtMoney(inv.net_amount)} ج</td>
        <td class="text-center">
          <div class="action-group">
            <button type="button" class="btn btn-outline btn-icon" title="فتح / تعديل" onclick="viewInvoiceDetail(${inv.id})">
              <i class="fa-solid fa-pen-to-square"></i>
            </button>
            <button type="button" class="btn btn-warning btn-icon" title="تحويل لعميل/مورد آخر مع تعديل الأسعار" onclick="openConvertInvoiceModal(${inv.id})">
              <i class="fa-solid fa-right-left"></i>
            </button>
            <a href="${pdfUrl}" target="_blank" class="btn btn-danger-soft btn-icon" title="عرض PDF في تاب جديدة">
              <i class="fa-solid fa-file-pdf"></i>
            </a>
            <a href="${excelUrl}" target="_blank" class="btn btn-outline btn-icon" title="تصدير إكسيل">
              <i class="fa-solid fa-file-excel text-success"></i>
            </a>
          </div>
        </td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll("[data-open-stmt]").forEach((btn) => {
    btn.addEventListener("click", () => showClientStatement(btn.dataset.openStmt));
  });
}

function renderDashboardTopMaterials(materials) {
  const tbody = document.getElementById("top-materials-tbody");
  if (!tbody) return;

  if (!materials.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="empty-state">لا توجد بيانات خامات بعد</td></tr>`;
    return;
  }

  const maxRev = Math.max(...materials.map((m) => Number(m.total_revenue || 0)), 1);

  tbody.innerHTML = materials.map((m) => {
    const rev = Number(m.total_revenue || 0);
    const pct = Math.max(8, Math.round((rev / maxRev) * 100));
    return `
      <tr>
        <td>
          <div class="fw-bold">${escapeHtml(m.material_name)}</div>
          <div class="material-bar-track">
            <div class="material-bar-fill" style="width: ${pct}%;"></div>
          </div>
        </td>
        <td class="text-center tabular-nums fw-bold">${fmtArea(m.total_m2)} م²</td>
        <td class="text-left tabular-nums fw-bold text-primary">${fmtMoney(rev)} ج</td>
      </tr>
    `;
  }).join("");
}

/* ==================== INVOICE BUILDER ==================== */
function setInvoiceEditMode(invoiceNo, invoiceId) {
  currentViewingInvoiceId = invoiceId || null;
  const banner = document.getElementById("invoice-edit-banner");
  const label = document.getElementById("invoice-edit-label");
  const saveBtn = document.getElementById("btn-save-invoice");
  const toggleIds = [
    "btn-export-pdf-current",
    "btn-download-pdf-current",
    "btn-export-excel-current",
    "btn-send-whatsapp",
    "btn-attach-photos"
  ];

  if (currentViewingInvoiceId) {
    if (banner) banner.classList.add("visible");
    if (label) label.textContent = `وضع تعديل الفاتورة المحفوظة: ${invoiceNo || ("#" + invoiceId)}`;
    if (saveBtn) saveBtn.innerHTML = `<i class="fa-solid fa-floppy-disk"></i> حفظ التعديلات`;
    toggleIds.forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.style.display = "inline-flex";
    });
  } else {
    if (banner) banner.classList.remove("visible");
    if (saveBtn) saveBtn.innerHTML = `<i class="fa-solid fa-floppy-disk"></i> حفظ الفاتورة`;
    toggleIds.forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.style.display = "none";
    });
    const attSec = document.getElementById("invoice-attachments-section");
    if (attSec) attSec.style.display = "none";
  }
}

function setupInitialInvoiceRows() {
  setInvoiceEditMode(null, null);

  const setVal = (id, v) => {
    const el = document.getElementById(id);
    if (el) el.value = v;
  };

  setVal("meta-inv-date", todayISO());
  setVal("meta-client-name", "");
  setVal("meta-inv-no", "");
  setVal("meta-driver-name", "");
  setVal("meta-car-no", "");
  setVal("meta-loading-place", "");
  setVal("meta-supervisor", "أحمد جلال");
  setVal("meta-discount", "0");
  setVal("meta-paid", "0");
  setVal("meta-notes", "");

  const tbody = document.getElementById("invoice-items-tbody");
  if (tbody) {
    tbody.innerHTML = "";
    for (let i = 0; i < 4; i++) addRowToInvoice();
  }
  recalculateAll();
}

function addRowToInvoice(itemData = null) {
  const tbody = document.getElementById("invoice-items-tbody");
  if (!tbody) return null;

  const tr = document.createElement("tr");
  const isFree = Boolean(itemData && itemData.is_free);
  if (isFree) tr.classList.add("free-row");

  const pkg = itemData?.package_no ?? "";
  const blk = itemData?.block_no ?? "";
  const mat = itemData?.material_name ?? "";
  const qty = itemData?.qty ?? "";
  const len = itemData?.length ?? "";
  const wid = itemData?.width ?? "";
  const area = itemData?.area ? Number(itemData.area).toFixed(4).replace(/\.?0+$/, "") : "";
  const prc = itemData?.price ?? "";
  const tot = itemData?.total ? Number(itemData.total).toFixed(2) : "";
  const notes = itemData?.notes ?? "";

  tr.innerHTML = `
    <td><input type="text" class="col-pkg" value="${escapeHtml(pkg)}" placeholder="-"></td>
    <td><input type="text" class="col-blk" value="${escapeHtml(blk)}" placeholder="-"></td>
    <td><input type="text" class="col-mat" list="materials-datalist" value="${escapeHtml(mat)}" placeholder="اختر أو اكتب الخامة..." onchange="onCellChange(this, true)" oninput="onCellChange(this, false)"></td>
    <td><input type="number" class="col-qty" step="any" value="${escapeHtml(qty)}" placeholder="0" oninput="onCellChange(this, false)"></td>
    <td><input type="number" class="col-len" step="any" value="${escapeHtml(len)}" placeholder="0.00" oninput="onCellChange(this, false)"></td>
    <td><input type="number" class="col-wid" step="any" value="${escapeHtml(wid)}" placeholder="0.00" oninput="onCellChange(this, false)"></td>
    <td><input type="number" class="col-area" step="any" value="${escapeHtml(area)}" placeholder="0.000" oninput="onCellChange(this, false)"></td>
    <td><input type="number" class="col-prc" step="any" value="${escapeHtml(prc)}" placeholder="0" oninput="onCellChange(this, false)" ${isFree ? "readonly" : ""}></td>
    <td><input type="number" class="col-tot" step="any" value="${escapeHtml(tot)}" readonly tabindex="-1"></td>
    <td class="no-print"><input type="checkbox" class="col-free" ${isFree ? "checked" : ""} onchange="onToggleFree(this)" title="مجاني / هدية"></td>
    <td><input type="text" class="col-notes" value="${escapeHtml(notes)}" placeholder="ملاحظة..."></td>
    <td class="no-print">
      <button type="button" class="btn btn-danger-soft btn-icon" onclick="removeInvoiceRow(this)" title="حذف السطر">
        <i class="fa-solid fa-trash-can"></i>
      </button>
    </td>
  `;

  const notesInput = tr.querySelector(".col-notes");
  notesInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (!tr.nextElementSibling) {
        const newRow = addRowToInvoice();
        if (newRow) newRow.querySelector(".col-mat")?.focus();
      } else {
        tr.nextElementSibling.querySelector(".col-mat")?.focus();
      }
    }
  });

  tbody.appendChild(tr);
  return tr;
}

function onToggleFree(checkbox) {
  const tr = checkbox.closest("tr");
  const prcInput = tr.querySelector(".col-prc");
  if (checkbox.checked) {
    tr.classList.add("free-row");
    prcInput.dataset.prevPrice = prcInput.value;
    prcInput.value = 0;
    prcInput.readOnly = true;
  } else {
    tr.classList.remove("free-row");
    prcInput.readOnly = false;
    if (prcInput.dataset.prevPrice) prcInput.value = prcInput.dataset.prevPrice;
  }
  recalculateAll();
}

function removeInvoiceRow(btn) {
  const tbody = document.getElementById("invoice-items-tbody");
  const tr = btn.closest("tr");
  if (tbody && tbody.rows.length > 1) {
    tr.remove();
  } else if (tr) {
    tr.querySelectorAll("input").forEach((inp) => {
      if (inp.type === "checkbox") inp.checked = false;
      else inp.value = "";
    });
    tr.classList.remove("free-row");
  }
  recalculateAll();
}

function onCellChange(input, autoLookupPrice = false) {
  if (autoLookupPrice && input.classList.contains("col-mat")) {
    const val = (input.value || "").trim();
    const matched = materialsList.find((m) => m.name === val);
    if (matched) {
      const tr = input.closest("tr");
      const prcInput = tr.querySelector(".col-prc");
      const isFree = tr.querySelector(".col-free")?.checked;
      if (prcInput && !isFree && (!prcInput.value || Number(prcInput.value) === 0)) {
        prcInput.value = matched.default_price;
      }
    }
  }
  recalculateAll();
}

function recalculateAll() {
  const rows = document.querySelectorAll("#invoice-items-tbody tr");
  let sumPieces = 0;
  let sumArea = 0;
  let sumAmount = 0;
  const truckMap = {};

  rows.forEach((tr) => {
    const mat = (tr.querySelector(".col-mat")?.value || "").trim();
    const qty = parseFloat(tr.querySelector(".col-qty")?.value) || 0;
    const len = parseFloat(tr.querySelector(".col-len")?.value) || 0;
    const wid = parseFloat(tr.querySelector(".col-wid")?.value) || 0;
    const isFree = Boolean(tr.querySelector(".col-free")?.checked);
    const prc = isFree ? 0 : (parseFloat(tr.querySelector(".col-prc")?.value) || 0);

    const areaEl = tr.querySelector(".col-area");
    const totEl = tr.querySelector(".col-tot");
    const hasDims = (qty > 0 && len > 0 && wid > 0);
    const area = hasDims ? (qty * len * wid) : (parseFloat(areaEl?.value) || 0);
    const tot = isFree ? 0 : area * prc;

    if (areaEl && hasDims) areaEl.value = area > 0 ? area.toFixed(3) : "";
    if (totEl) totEl.value = (area > 0 && prc > 0) ? tot.toFixed(2) : (isFree && area > 0 ? "0.00" : "");

    if (qty > 0 || area > 0 || mat) {
      sumPieces += qty;
      sumArea += area;
      sumAmount += tot;

      if (mat && (qty > 0 || area > 0)) {
        const key = `${mat}||${isFree ? "free" : "paid"}`;
        if (!truckMap[key]) {
          truckMap[key] = {
            label: isFree ? `${mat} (مجاني)` : mat,
            qty: 0,
            area: 0,
            amount: 0
          };
        }
        truckMap[key].qty += qty;
        truckMap[key].area += area;
        truckMap[key].amount += tot;
      }
    }
  });

  const discount = parseFloat(document.getElementById("meta-discount")?.value) || 0;
  const paid = parseFloat(document.getElementById("meta-paid")?.value) || 0;
  const netAmount = Math.max(0, sumAmount - discount);
  const remaining = netAmount - paid;

  const setText = (id, v) => {
    const el = document.getElementById(id);
    if (el) el.textContent = v;
  };

  setText("lbl-total-pieces", fmtInt(sumPieces));
  setText("lbl-total-area", sumArea.toFixed(3));
  setText("lbl-total-amount", fmtMoney(sumAmount));

  setText("lbl-ribbon-pieces", fmtInt(sumPieces));
  setText("lbl-ribbon-area", sumArea.toFixed(3));
  setText("lbl-net-amount", `${fmtMoney(netAmount)} ج.م`);
  setText("lbl-ribbon-paid", `${fmtMoney(paid)} ج.م`);
  setText("lbl-remaining-amount", `${fmtMoney(remaining)} ج.م`);

  const truckTbody = document.getElementById("truck-summary-tbody");
  if (truckTbody) {
    const entries = Object.values(truckMap);
    if (!entries.length) {
      truckTbody.innerHTML = `<tr><td colspan="4" class="text-muted">أضف أصنافاً ومقاسات ليظهر ملخص الجرار تلقائياً</td></tr>`;
    } else {
      truckTbody.innerHTML = entries.map((e) => `
        <tr>
          <td>${escapeHtml(e.label)}</td>
          <td class="tabular-nums">${fmtInt(e.qty)}</td>
          <td class="tabular-nums">${e.area.toFixed(3)}</td>
          <td class="tabular-nums">${fmtMoney(e.amount)}</td>
        </tr>
      `).join("");
    }
  }

  setText("sum-tot-qty", fmtInt(sumPieces));
  setText("sum-tot-area", sumArea.toFixed(3));
  setText("sum-tot-amount", fmtMoney(sumAmount));
}

function getCurrentInvoicePayload() {
  const items = [];
  document.querySelectorAll("#invoice-items-tbody tr").forEach((tr) => {
    const mat = (tr.querySelector(".col-mat")?.value || "").trim();
    const qty = parseFloat(tr.querySelector(".col-qty")?.value) || 0;
    const len = parseFloat(tr.querySelector(".col-len")?.value) || 0;
    const wid = parseFloat(tr.querySelector(".col-wid")?.value) || 0;
    const isFree = Boolean(tr.querySelector(".col-free")?.checked);
    const prc = isFree ? 0 : (parseFloat(tr.querySelector(".col-prc")?.value) || 0);
    const hasDims = (qty > 0 && len > 0 && wid > 0);
    const area = hasDims ? (qty * len * wid) : (parseFloat(tr.querySelector(".col-area")?.value) || 0);
    const total = isFree ? 0 : area * prc;

    if (mat && (qty > 0 || area > 0)) {
      items.push({
        package_no: (tr.querySelector(".col-pkg")?.value || "").trim(),
        block_no: (tr.querySelector(".col-blk")?.value || "").trim(),
        material_name: mat,
        qty,
        length: len,
        width: wid,
        area: Number(area.toFixed(4)),
        price: prc,
        total: Number(total.toFixed(2)),
        is_free: isFree,
        notes: (tr.querySelector(".col-notes")?.value || "").trim()
      });
    }
  });

  return {
    invoice_no: (document.getElementById("meta-inv-no")?.value || "").trim(),
    invoice_date: document.getElementById("meta-inv-date")?.value || todayISO(),
    client_name: (document.getElementById("meta-client-name")?.value || "").trim(),
    driver_name: (document.getElementById("meta-driver-name")?.value || "").trim(),
    car_no: (document.getElementById("meta-car-no")?.value || "").trim(),
    loading_place: (document.getElementById("meta-loading-place")?.value || "").trim(),
    supervisor: (document.getElementById("meta-supervisor")?.value || "").trim(),
    discount: parseFloat(document.getElementById("meta-discount")?.value) || 0,
    paid_amount: parseFloat(document.getElementById("meta-paid")?.value) || 0,
    currency: document.getElementById("meta-currency")?.value || "EGP",
    account_group: document.getElementById("meta-account-group")?.value || "main",
    status: (document.getElementById("meta-account-group")?.value === "outside") ? "خارج الحساب" : "معتمدة",
    notes: (document.getElementById("meta-notes")?.value || "").trim(),
    items
  };
}

async function saveCurrentInvoice() {
  const payload = getCurrentInvoicePayload();
  if (!payload.client_name) {
    showToast("يرجى إدخال اسم العميل أولاً", "warning");
    document.getElementById("meta-client-name")?.focus();
    return;
  }
  if (!payload.invoice_no) {
    payload.invoice_no = `فاتورة ${payload.invoice_date}`;
    const invInput = document.getElementById("meta-inv-no");
    if (invInput) invInput.value = payload.invoice_no;
  }
  if (!payload.items.length) {
    showToast("يرجى إدخال بند واحد على الأقل بمقاسات صحيحة", "warning");
    return;
  }

  const btn = document.getElementById("btn-save-invoice");
  const prevHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> جاري الحفظ...`;
  }

  try {
    const isUpdate = Boolean(currentViewingInvoiceId);
    const url = isUpdate ? `/api/invoices/${currentViewingInvoiceId}` : "/api/invoices";
    const method = isUpdate ? "PUT" : "POST";

    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "تعذر حفظ الفاتورة");

    setInvoiceEditMode(data.invoice_no || payload.invoice_no, data.invoice_id);

    // If user created this invoice from a Smart Order photo and checked auto-attach, upload photo now
    if (pendingSmartAttachmentFile && data.invoice_id) {
      try {
        const fd = new FormData();
        fd.append("file", pendingSmartAttachmentFile);
        fd.append("caption", "صورة الورقة الأصلية (أمر ذكي)");
        await fetch(`/api/invoices/${data.invoice_id}/attachments`, { method: "POST", body: fd });
        pendingSmartAttachmentFile = null;
      } catch (_) {}
    }

    showToast(
      isUpdate ? "تم تحديث الفاتورة وحفظها بنجاح" : "تم حفظ الفاتورة وتحديث الحسابات بنجاح",
      "success"
    );

    await Promise.all([loadClients(), loadDashboardStats()]);
  } catch (err) {
    showToast(err.message || "حدث خطأ أثناء حفظ الفاتورة", "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = currentViewingInvoiceId
        ? `<i class="fa-solid fa-floppy-disk"></i> حفظ التعديلات`
        : prevHtml;
    }
  }
}

async function viewInvoiceDetail(invoiceId) {
  try {
    const res = await fetch(`/api/invoices/${invoiceId}`);
    if (!res.ok) throw new Error("تعذر تحميل تفاصيل الفاتورة");
    const inv = await res.json();

    closeModals();
    switchTab("new-invoice-pane");
    setInvoiceEditMode(inv.invoice_no, inv.id);

    const setVal = (id, v) => {
      const el = document.getElementById(id);
      if (el) el.value = v ?? "";
    };

    setVal("meta-inv-no", inv.invoice_no);
    setVal("meta-inv-date", inv.invoice_date);
    setVal("meta-client-name", inv.client_name);
    setVal("meta-driver-name", inv.driver_name);
    setVal("meta-car-no", inv.car_no);
    setVal("meta-loading-place", inv.loading_place);
    setVal("meta-supervisor", inv.supervisor || "أحمد جلال");
    setVal("meta-discount", inv.discount || 0);
    setVal("meta-paid", inv.paid_amount || 0);
    setVal("meta-notes", inv.notes);

    const tbody = document.getElementById("invoice-items-tbody");
    if (tbody) {
      tbody.innerHTML = "";
      if (inv.items && inv.items.length) {
        inv.items.forEach((it) => addRowToInvoice(it));
      } else {
        addRowToInvoice();
      }
    }

    renderInvoiceAttachments(inv.attachments || []);
    recalculateAll();
    showToast(`تم فتح الفاتورة: ${inv.invoice_no}`, "info", 2200);
  } catch (err) {
    showToast(err.message || "خطأ في تحميل الفاتورة", "error");
  }
}

function renderInvoiceAttachments(attachments) {
  const section = document.getElementById("invoice-attachments-section");
  const gallery = document.getElementById("invoice-attachments-gallery");
  if (!section || !gallery) return;

  if (!attachments || !attachments.length) {
    section.style.display = "none";
    gallery.innerHTML = "";
    return;
  }

  section.style.display = "block";
  gallery.innerHTML = attachments.map((att) => `
    <div class="gallery-item">
      <a href="/uploads/${encodeURIComponent(att.file_name)}" target="_blank">
        <img src="/uploads/${encodeURIComponent(att.file_name)}" alt="${escapeHtml(att.caption || att.file_name)}">
      </a>
      <div style="padding: 0.5rem 0.65rem; font-size: 0.78rem; font-weight: 700;">
        ${escapeHtml(att.caption || att.file_name)}
      </div>
    </div>
  `).join("");
}

function exportCurrentInvoicePDF(forceDownload = false) {
  if (!currentViewingInvoiceId) {
    showToast("يرجى حفظ الفاتورة أولاً قبل عرض أو تحميل ملف PDF", "warning");
    return;
  }
  window.open(buildDownloadUrl(`/api/invoices/${currentViewingInvoiceId}/export-pdf`, forceDownload), "_blank");
}

function exportCurrentInvoiceExcel() {
  if (!currentViewingInvoiceId) {
    showToast("يرجى حفظ الفاتورة أولاً قبل تصدير ملف الإكسيل", "warning");
    return;
  }
  window.open(buildDownloadUrl(`/api/invoices/${currentViewingInvoiceId}/export-excel`), "_blank");
}

async function shareInvoiceWhatsApp() {
  if (!currentViewingInvoiceId) {
    showToast("يرجى حفظ الفاتورة أولاً لمشاركتها عبر واتساب", "warning");
    return;
  }
  await directShareWhatsApp(currentViewingInvoiceId);
}

async function directShareWhatsApp(invoiceId) {
  try {
    const res = await fetch(`/api/invoices/${invoiceId}/whatsapp-link`);
    const data = await res.json();
    if (!res.ok || !data.url) throw new Error(data.detail || "تعذر تجهيز رابط واتساب");
    window.open(data.url, "_blank");
  } catch (err) {
    showToast(err.message || "تعذر فتح واتساب", "error");
  }
}

function openAttachPhotosModal() {
  if (!currentViewingInvoiceId) {
    showToast("يرجى حفظ الفاتورة أولاً لإرفاق الصور", "warning");
    return;
  }
  const lbl = document.getElementById("attach-inv-id-lbl");
  if (lbl) lbl.textContent = `رقم الفاتورة في النظام: #${currentViewingInvoiceId}`;
  const fileEl = document.getElementById("attach-file-input");
  const capEl = document.getElementById("attach-caption-input");
  if (fileEl) fileEl.value = "";
  if (capEl) capEl.value = "";
  openModal("attach-modal");
}

async function uploadInvoicePhoto() {
  if (!currentViewingInvoiceId) return;
  const fileInput = document.getElementById("attach-file-input");
  const caption = (document.getElementById("attach-caption-input")?.value || "").trim();
  if (!fileInput || !fileInput.files.length) {
    showToast("يرجى اختيار صورة أولاً", "warning");
    return;
  }

  const fd = new FormData();
  fd.append("file", fileInput.files[0]);
  fd.append("caption", caption);

  try {
    const res = await fetch(`/api/invoices/${currentViewingInvoiceId}/attachments`, {
      method: "POST",
      body: fd
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "فشل رفع الصورة");
    closeModals();
    showToast("تم رفع وإرفاق الصورة بنجاح", "success");
    await viewInvoiceDetail(currentViewingInvoiceId);
  } catch (err) {
    showToast(err.message || "خطأ أثناء رفع الصورة", "error");
  }
}

function openMobileLinkModal() {
  openModal("mobile-link-modal");
}

async function copyShortMobileLink() {
  const url = "https://is.gd/alqersh";
  try {
    await navigator.clipboard.writeText(url);
    showToast("تم نسخ الرابط المختصر (is.gd/alqersh) بنجاح", "success", 3000);
  } catch {
    const tmp = document.createElement("input");
    tmp.value = url;
    document.body.appendChild(tmp);
    tmp.select();
    document.execCommand("copy");
    tmp.remove();
    showToast("تم نسخ الرابط المختصر (is.gd/alqersh)", "success", 3000);
  }
}

function toggleAiSettingsDrawer(forceOpen) {
  const form = document.getElementById("ai-settings-form");
  if (!form) return;
  if (typeof forceOpen === "boolean") form.classList.toggle("open", forceOpen);
  else form.classList.toggle("open");
}

async function refreshAiStatusBadge() {
  const badge = document.getElementById("ai-status-badge");
  if (!badge) return;
  const localKey = (localStorage.getItem("erp_ai_api_key") || "").trim();
  try {
    const res = await fetch("/api/ai/settings");
    const data = res.ok ? await res.json() : { configured: false };
    if (data.configured || localKey) {
      const prov = data.configured ? data.provider : ((localKey.startsWith("AIza") || localKey.startsWith("AQ.")) ? "gemini" : "openai");
      badge.className = "badge badge-success";
      badge.innerHTML = `<i class="fa-solid fa-circle-check"></i> مفعّل (${escapeHtml(prov.toUpperCase())})`;
    } else {
      badge.className = "badge badge-warning";
      badge.innerHTML = `<i class="fa-solid fa-key"></i> النصوص تعمل فوراً • أضف مفتاح Gemini المجاني لصور خط اليد`;
    }
  } catch {
    badge.className = localKey ? "badge badge-success" : "badge badge-slate";
    badge.textContent = localKey ? "مفعّل (محفوظ بالمتصفح)" : "جاهز للنصوص";
  }
}

async function saveAiKeySettings() {
  const inp = document.getElementById("ai-key-input");
  const key = (inp?.value || "").trim();
  if (!key) {
    showToast("يرجى لصق مفتاح الـ API أولاً", "warning");
    return;
  }
  localStorage.setItem("erp_ai_api_key", key);
  try {
    const res = await fetch("/api/ai/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: key, provider: "auto" })
    });
    if (!res.ok) throw new Error("تعذر حفظ المفتاح على الخادم");
    if (inp) inp.value = "";
    toggleAiSettingsDrawer(false);
    await refreshAiStatusBadge();
    showToast("تم حفظ مفتاح الذكاء الاصطناعي بنجاح — يمكنك الآن رفع أي صورة!", "success", 4200);
  } catch (err) {
    await refreshAiStatusBadge();
    showToast("تم حفظ المفتاح في المتصفح وجاهز للاستخدام فوراً", "success", 3500);
  }
}

function handleSmartImageSelect(file) {
  if (!file || !file.type.startsWith("image/")) {
    showToast("يرجى اختيار ملف صورة صالح (JPG / PNG / WEBP)", "warning");
    return;
  }
  smartSelectedFile = file;
  const reader = new FileReader();
  reader.onload = (e) => {
    const img = document.getElementById("smart-img-preview");
    const wrap = document.getElementById("smart-img-preview-wrap");
    const dz = document.getElementById("smart-dropzone");
    if (img) img.src = e.target.result;
    if (wrap) wrap.classList.add("visible");
    if (dz) dz.style.display = "none";
  };
  reader.readAsDataURL(file);
  showToast(`تم إرفاق الصورة: ${file.name || "صورة ملصقة"}`, "info", 2200);
}

function clearSmartImage() {
  smartSelectedFile = null;
  const inp = document.getElementById("smart-image-input");
  const wrap = document.getElementById("smart-img-preview-wrap");
  const dz = document.getElementById("smart-dropzone");
  if (inp) inp.value = "";
  if (wrap) wrap.classList.remove("visible");
  if (dz) dz.style.display = "block";
}

function appendSmartChip(snippet) {
  const ta = document.getElementById("smart-order-input");
  if (!ta) return;
  const cur = ta.value.trim();
  ta.value = cur ? `${cur} ${snippet}` : snippet;
  ta.focus();
}

function initSmartDropzoneEvents() {
  const dz = document.getElementById("smart-dropzone");
  if (dz && !dz.dataset.wired) {
    dz.dataset.wired = "1";
    ["dragenter", "dragover"].forEach((ev) => {
      dz.addEventListener(ev, (e) => {
        e.preventDefault();
        dz.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      dz.addEventListener(ev, (e) => {
        e.preventDefault();
        dz.classList.remove("drag-over");
      });
    });
    dz.addEventListener("drop", (e) => {
      const f = e.dataTransfer?.files?.[0];
      if (f) handleSmartImageSelect(f);
    });
  }

  if (!document.body.dataset.smartPasteWired) {
    document.body.dataset.smartPasteWired = "1";
    document.addEventListener("paste", (e) => {
      const modal = document.getElementById("smart-order-modal");
      if (!modal || !modal.classList.contains("open")) return;
      const items = e.clipboardData?.items || [];
      for (const it of items) {
        if (it.type && it.type.startsWith("image/")) {
          const f = it.getAsFile();
          if (f) {
            handleSmartImageSelect(f);
            e.preventDefault();
            break;
          }
        }
      }
    });
  }
}

function openSmartOrderModal() {
  initSmartDropzoneEvents();
  clearSmartImage();
  smartLastResult = null;
  const input = document.getElementById("smart-order-input");
  const panel = document.getElementById("smart-result-panel");
  const applyBtn = document.getElementById("btn-smart-apply");
  if (input) input.value = "";
  if (panel) panel.classList.remove("visible");
  if (applyBtn) applyBtn.style.display = "none";
  openModal("smart-order-modal");
  refreshAiStatusBadge();
  setTimeout(() => input?.focus(), 60);
}

async function processSmartOrderText() {
  const instructions = (document.getElementById("smart-order-input")?.value || "").trim();
  if (!instructions && !smartSelectedFile) {
    showToast("يرجى رفع صورة أو كتابة تعليمات / مقاسات أولاً", "warning");
    return;
  }

  const btn = document.getElementById("btn-smart-analyze");
  const prevHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> جاري التحليل الذكي...`;
  }

  try {
    const fd = new FormData();
    fd.append("instructions", instructions);
    const localKey = (localStorage.getItem("erp_ai_api_key") || "").trim();
    if (localKey) fd.append("ai_api_key", localKey);
    if (smartSelectedFile) fd.append("image", smartSelectedFile);

    const res = await fetch("/api/orders/parse-smart", {
      method: "POST",
      body: fd
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "تعذر تحليل الأمر");

    if (data.needs_ai_key) {
      toggleAiSettingsDrawer(true);
      showToast(data.message || "يرجى إضافة مفتاح Gemini المجاني لقراءة الصور بخط اليد", "warning", 6500);
      return;
    }

    const parsed = data.parsed_items || [];
    if (!parsed.length) {
      showToast("لم يتم العثور على بنود صالحة — تأكد من وضوح الصورة أو المقاسات", "warning", 4500);
      return;
    }

    smartLastResult = data;
    renderSmartOrderPreview(data);

    if (data.warnings && data.warnings.length) {
      showToast(data.warnings[0], "warning", 4500);
    } else {
      showToast(`تم استخراج ${parsed.length} بنداً بنجاح — راجعهم ثم اضغط «إدراج في الفاتورة»`, "success", 3800);
    }
  } catch (err) {
    showToast(err.message || "حدث خطأ أثناء التحليل الذكي", "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = prevHtml;
    }
  }
}

function renderSmartOrderPreview(data) {
  const panel = document.getElementById("smart-result-panel");
  const engEl = document.getElementById("smart-result-engine");
  const metaEl = document.getElementById("smart-result-meta");
  const tbody = document.getElementById("smart-result-tbody");
  const applyBtn = document.getElementById("btn-smart-apply");
  if (!panel || !tbody) return;

  const meta = data.meta || {};
  const sum = data.summary || {};
  const items = data.parsed_items || [];

  if (engEl) engEl.textContent = data.engine || "smart-parser";
  if (metaEl) {
    const badges = [];
    if (meta.client_name) badges.push(`<span class="badge badge-primary">العميل: ${escapeHtml(meta.client_name)}</span>`);
    if (meta.invoice_no) badges.push(`<span class="badge badge-gold">رقم: ${escapeHtml(meta.invoice_no)}</span>`);
    if (meta.invoice_date) badges.push(`<span class="badge badge-slate">التاريخ: ${escapeHtml(meta.invoice_date)}</span>`);
    if (meta.loading_place) badges.push(`<span class="badge badge-slate">التحميل: ${escapeHtml(meta.loading_place)}</span>`);
    badges.push(`<span class="badge badge-success">الإجمالي: ${fmtMoney(sum.total_amount)} ج.م (${fmtArea(sum.total_area)} م² • ${fmtInt(sum.total_pieces)} قطعة)</span>`);
    metaEl.innerHTML = badges.join("");
  }

  tbody.innerHTML = items.map((it) => `
    <tr>
      <td class="fw-bold">${escapeHtml(it.material_name)}${it.is_free ? ' <span class="badge badge-warning">فري</span>' : ""}</td>
      <td class="text-center tabular-nums fw-bold">${fmtInt(it.qty)}</td>
      <td class="text-center tabular-nums">${Number(it.length || 0).toFixed(2)}</td>
      <td class="text-center tabular-nums">${Number(it.width || 0).toFixed(2)}</td>
      <td class="text-center tabular-nums fw-bold">${Number(it.area || 0).toFixed(3)}</td>
      <td class="text-center tabular-nums">${fmtMoney(it.price)}</td>
      <td class="text-left tabular-nums fw-bold text-primary">${fmtMoney(it.total)}</td>
    </tr>
  `).join("");

  panel.classList.add("visible");
  if (applyBtn) applyBtn.style.display = "inline-flex";
}

function applySmartOrderToInvoice() {
  if (!smartLastResult || !(smartLastResult.parsed_items || []).length) {
    showToast("يرجى تحليل الأمر أولاً", "warning");
    return;
  }

  const meta = smartLastResult.meta || {};
  const items = smartLastResult.parsed_items || [];
  const autoAttach = Boolean(document.getElementById("smart-auto-attach")?.checked);

  if (autoAttach && smartSelectedFile) {
    pendingSmartAttachmentFile = smartSelectedFile;
  } else {
    pendingSmartAttachmentFile = null;
  }

  // Switch to Invoice Builder pane cleanly if we are on another tab
  if (currentActiveTab !== "new-invoice-pane") {
    setupInitialInvoiceRows();
    switchTab("new-invoice-pane");
  }

  const setIfVal = (id, v) => {
    const el = document.getElementById(id);
    if (el && v) el.value = v;
  };
  setIfVal("meta-client-name", meta.client_name);
  setIfVal("meta-inv-no", meta.invoice_no);
  setIfVal("meta-inv-date", meta.invoice_date);
  setIfVal("meta-driver-name", meta.driver_name);
  setIfVal("meta-car-no", meta.car_no);
  setIfVal("meta-loading-place", meta.loading_place);
  setIfVal("meta-notes", meta.notes);

  const tbody = document.getElementById("invoice-items-tbody");
  if (tbody) {
    Array.from(tbody.querySelectorAll("tr")).forEach((tr) => {
      const mat = (tr.querySelector(".col-mat")?.value || "").trim();
      const qty = parseFloat(tr.querySelector(".col-qty")?.value) || 0;
      if (!mat && qty === 0) tr.remove();
    });
    items.forEach((it) => addRowToInvoice(it));
  }

  recalculateAll();
  closeModals();
  showToast(`تم إدراج ${items.length} بنداً وبيانات الفاتورة بنجاح — راجعها واضغط «حفظ الفاتورة»`, "success", 4800);
}

function prefillSampleInvoice() {
  setupInitialInvoiceRows();
  document.getElementById("meta-client-name").value = "الحاج صلاح";
  document.getElementById("meta-inv-no").value = "فاتورة تجربة";
  document.getElementById("meta-loading-place").value = "شق الثعبان";

  const tbody = document.getElementById("invoice-items-tbody");
  tbody.innerHTML = "";
  addRowToInvoice({ package_no: "1", block_no: "101", material_name: "سيلفيا 3 سم", qty: 40, length: 2.9, width: 1.8, price: 190 });
  addRowToInvoice({ package_no: "2", block_no: "102", material_name: "صني 3 سم", qty: 30, length: 2.85, width: 1.75, price: 165 });
  recalculateAll();
  showToast("تم تعبئة نموذج تجريبي للفاتورة", "info");
}

function clearInvoiceForm() {
  showConfirmModal(
    "تفريغ الفاتورة",
    "هل أنت متأكد من تفريغ الشاشة وبدء فاتورة جديدة؟ لن تتأثر الفواتير المحفوظة سابقاً.",
    () => {
      setupInitialInvoiceRows();
      showToast("تم تجهيز فاتورة جديدة", "info", 2000);
    },
    "نعم، فاتورة جديدة",
    "btn-primary"
  );
}

/* ==================== ARCHIVE PANE ==================== */
function filterArchiveByClient(clientName) {
  currentArchiveFilterClient = clientName || "";
  document.querySelectorAll("#archive-client-pills .filter-pill").forEach((btn) => {
    btn.classList.toggle("active", (btn.dataset.client || "") === currentArchiveFilterClient);
  });
  loadInvoicesArchive();
}

async function loadInvoicesArchive() {
  const search = (document.getElementById("archive-search")?.value || "").trim();
  const statusFilter = document.getElementById("archive-status-filter")?.value || "";
  const typeFilter = document.getElementById("archive-type-filter")?.value || "";
  const tbody = document.getElementById("archive-tbody");
  if (!tbody) return;

  try {
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (currentArchiveFilterClient) params.set("client", currentArchiveFilterClient);
    if (typeFilter) params.set("account_type", typeFilter);

    const url = `/api/invoices${params.toString() ? "?" + params.toString() : ""}`;
    const res = await fetch(url);
    if (!res.ok) throw new Error("تعذر تحميل أرشيف الفواتير");
    let invoices = await res.json();

    if (statusFilter === "active") {
      invoices = invoices.filter((i) => !(i.status || "").includes("خارج الحساب"));
    } else if (statusFilter === "outside") {
      invoices = invoices.filter((i) => (i.status || "").includes("خارج الحساب"));
    }

    const totalArea = invoices.reduce((acc, i) => acc + Number(i.total_area || 0), 0);
    const totalAmt = invoices.reduce((acc, i) => acc + Number(i.net_amount || 0), 0);

    const setText = (id, v) => {
      const el = document.getElementById(id);
      if (el) el.textContent = v;
    };
    setText("archive-sum-count", fmtInt(invoices.length));
    setText("archive-sum-area", `${fmtArea(totalArea)} م²`);
    setText("archive-sum-amount", `${fmtMoney(totalAmt)} ج.م`);

    if (!invoices.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-state"><i class="fa-regular fa-folder-open"></i>لا توجد فواتير مطابقة للبحث الحالي</td></tr>`;
      return;
    }

    tbody.innerHTML = invoices.map((inv) => {
      const isOutside = (inv.status || "").includes("خارج الحساب");
      const statusBadge = isOutside
        ? `<span class="badge badge-warning">خارج الحساب</span>`
        : `<span class="badge badge-success">معتمدة</span>`;
      const driverInfo = [inv.driver_name, inv.loading_place].filter(Boolean).join(" • ") || "—";
      const pdfViewUrl = buildDownloadUrl(`/api/invoices/${inv.id}/export-pdf`, false);
      const pdfDlUrl = buildDownloadUrl(`/api/invoices/${inv.id}/export-pdf`, true);
      const excelUrl = buildDownloadUrl(`/api/invoices/${inv.id}/export-excel`);

      return `
        <tr>
          <td class="fw-bold text-primary cell-nowrap">${escapeHtml(inv.invoice_no)}</td>
          <td class="tabular-nums text-muted cell-nowrap">${escapeHtml(inv.invoice_date)}</td>
          <td class="cell-nowrap">
            <button type="button" class="client-name-link" data-archive-client="${escapeHtml(inv.client_name)}">
              ${escapeHtml(inv.client_name)}
            </button>
          </td>
          <td class="text-muted" style="max-width:170px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(driverInfo)}">${escapeHtml(driverInfo)}</td>
          <td class="text-center tabular-nums fw-bold cell-nowrap">${fmtInt(inv.total_pieces)}</td>
          <td class="text-center tabular-nums cell-nowrap">${fmtArea(inv.total_area)}</td>
          <td class="text-left tabular-nums fw-bold cell-nowrap">${fmtMoney(inv.net_amount)} ج</td>
          <td class="text-center">${statusBadge}</td>
          <td class="text-center">
            <div class="action-group">
              <button type="button" class="btn btn-outline btn-icon" title="فتح وتعديل" onclick="viewInvoiceDetail(${inv.id})">
                <i class="fa-solid fa-pen-to-square"></i>
              </button>
              <button type="button" class="btn btn-warning btn-icon" title="تحويل / نسخ بأسعار جديدة (مورد ⇄ عميل)" onclick="openConvertInvoiceModal(${inv.id})">
                <i class="fa-solid fa-right-left"></i>
              </button>
              <a href="${pdfViewUrl}" target="_blank" class="btn btn-danger-soft btn-icon" title="عرض PDF في تاب جديدة">
                <i class="fa-solid fa-file-pdf"></i>
              </a>
              <a href="${pdfDlUrl}" target="_blank" class="btn btn-outline btn-icon" title="تحميل PDF على الجهاز">
                <i class="fa-solid fa-download"></i>
              </a>
              <a href="${excelUrl}" target="_blank" class="btn btn-outline btn-icon" title="تحميل إكسيل">
                <i class="fa-solid fa-file-excel text-success"></i>
              </a>
              <button type="button" class="btn btn-whatsapp btn-icon" title="إرسال واتساب" onclick="directShareWhatsApp(${inv.id})">
                <i class="fa-brands fa-whatsapp"></i>
              </button>
              <button type="button" class="btn btn-danger-soft btn-icon" title="حذف الفاتورة" onclick="deleteInvoiceItem(${inv.id})">
                <i class="fa-solid fa-trash-can"></i>
              </button>
            </div>
          </td>
        </tr>
      `;
    }).join("");

    tbody.querySelectorAll("[data-archive-client]").forEach((btn) => {
      btn.addEventListener("click", () => showClientStatement(btn.dataset.archiveClient));
    });
  } catch (err) {
    console.error(err);
    showToast("حدث خطأ أثناء تحميل أرشيف الفواتير", "error");
  }
}

function deleteInvoiceItem(invoiceId) {
  showConfirmModal(
    "حذف الفاتورة",
    "هل أنت متأكد من حذف هذه الفاتورة نهائياً؟ سيتم تحديث أرصدة العميل ولوحة التحكم تلقائياً.",
    async () => {
      try {
        const res = await fetch(`/api/invoices/${invoiceId}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "فشل حذف الفاتورة");
        showToast("تم حذف الفاتورة وتحديث الأرصدة بنجاح", "success");
        await Promise.all([loadInvoicesArchive(), loadDashboardStats(), loadClientsList()]);
      } catch (err) {
        showToast(err.message || "خطأ أثناء الحذف", "error");
      }
    },
    "نعم، احذف الفاتورة",
    "btn-danger"
  );
}

/* ==================== CLIENTS & STATEMENTS ==================== */
function syncClientsDatalistAndSelect() {
  const datalist = document.getElementById("clients-datalist");
  if (datalist) {
    datalist.innerHTML = clientsList
      .map((c) => `<option value="${escapeHtml(c.name)}"></option>`)
      .join("");
  }

  const select = document.getElementById("client-statement-select");
  if (select) {
    const prev = select.value;
    select.innerHTML = `<option value="">فتح كشف حساب سريع...</option>` +
      clientsList.map((c) => `<option value="${escapeHtml(c.name)}">${escapeHtml(c.name)}</option>`).join("");
    select.value = prev;
  }
}

async function loadClients() {
  try {
    const res = await fetch("/api/clients");
    if (!res.ok) return;
    clientsList = await res.json();
    syncClientsDatalistAndSelect();
  } catch (err) {
    console.error("loadClients error:", err);
  }
}

function setClientsTypeFilter(type) {
  currentClientsTypeFilter = type || "all";
  document.querySelectorAll("#clients-type-pills .filter-pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.clientsType === currentClientsTypeFilter);
  });
  filterClientsTable();
}

async function loadClientsList() {
  await loadClients();
  filterClientsTable();
}

function filterClientsTable() {
  const q = (document.getElementById("client-search-input")?.value || "").trim().toLowerCase();
  const filtered = clientsList.filter((c) => {
    const sup = isSupplierAccount(c);
    if (currentClientsTypeFilter === "client" && sup) return false;
    if (currentClientsTypeFilter === "supplier" && !sup) return false;
    if (!q) return true;
    return (c.name || "").toLowerCase().includes(q) || (c.phone || "").toLowerCase().includes(q);
  });
  renderClientsTable(filtered);
}

function renderClientsTable(list) {
  const tbody = document.getElementById("clients-tbody");
  if (!tbody) return;

  const totalInv = list.reduce((s, c) => s + Number(c.total_invoiced || 0), 0);
  const totalPaid = list.reduce((s, c) => s + Number(c.total_paid || 0), 0);
  const totalRem = list.reduce((s, c) => s + Number(c.net_remaining || 0), 0);

  const setEl = (id, v) => {
    const el = document.getElementById(id);
    if (el) el.textContent = v;
  };
  setEl("clients-total-invoiced", `${fmtMoney(totalInv)} ج.م`);
  setEl("clients-total-paid", `${fmtMoney(totalPaid)} ج.م`);
  setEl("clients-total-remaining", `${fmtMoney(totalRem)} ج.م`);

  if (!list.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state"><i class="fa-solid fa-users-slash"></i>لا توجد حسابات مطابقة</td></tr>`;
    return;
  }

  tbody.innerHTML = list.map((c) => {
    const safeName = escapeHtml(c.name);
    const encoded = encodeURIComponent(c.name);
    const isSupplier = isSupplierAccount(c);
    const rem = Number(c.net_remaining || 0);
    const remClass = rem > 0 ? (isSupplier ? "text-primary" : "text-danger") : "text-success";
    const pdfUrl = buildDownloadUrl(`/api/clients/${encoded}/statement/pdf`);

    return `
      <tr>
        <td>
          <div style="display:flex; align-items:center; gap:0.45rem; flex-wrap:wrap;">
            <button type="button" class="client-name-link" data-c-action="statement" data-client="${safeName}">${safeName}</button>
            ${isSupplier
              ? `<span class="badge badge-supplier">مورد</span>`
              : `<span class="badge badge-primary">عميل</span>`}
            ${(c.outside_count || 0) > 0 ? `<span class="badge badge-warning">+${c.outside_count} خارج الحساب</span>` : ""}
          </div>
          ${c.phone && !/^010000000\d\d$/.test(c.phone.trim()) ? `<div class="text-muted" style="font-size:0.76rem; direction:ltr; display:inline-block;">${escapeHtml(c.phone)}</div>` : ""}
        </td>
        <td class="text-center tabular-nums fw-bold cell-nowrap">${fmtInt(c.invoices_count)}</td>
        <td class="text-center tabular-nums cell-nowrap">${fmtInt(c.total_pieces_count)}</td>
        <td class="text-left tabular-nums fw-bold cell-nowrap">${fmtMoney(c.total_invoiced)}</td>
        <td class="text-left tabular-nums fw-bold text-success cell-nowrap">${fmtMoney(c.total_paid)}</td>
        <td class="text-left tabular-nums fw-bold cell-nowrap ${remClass}">${fmtMoney(rem)} ج</td>
        <td class="text-center cell-nowrap">
          <div class="action-group">
            <button type="button" class="btn btn-primary btn-xs" data-c-action="statement" data-client="${safeName}">
              <i class="fa-solid fa-eye"></i> كشف
            </button>
            <a href="${pdfUrl}" target="_blank" class="btn btn-danger-soft btn-icon" title="عرض كشف PDF في تاب جديدة">
              <i class="fa-solid fa-file-pdf"></i>
            </a>
            <button type="button" class="btn btn-success btn-xs" data-c-action="payment" data-client="${safeName}" title="تسجيل دفعة">
              <i class="fa-solid fa-plus"></i> دفعة
            </button>
            <button type="button" class="btn btn-outline btn-icon" data-c-action="invoice" data-client="${safeName}" title="فاتورة جديدة">
              <i class="fa-solid fa-file-circle-plus"></i>
            </button>
            <button type="button" class="btn btn-ghost btn-icon" data-c-action="toggle-type" data-client="${safeName}" data-cur-type="${isSupplier ? "supplier" : "client"}" title="${isSupplier ? "تغيير إلى عميل" : "تغيير إلى مورد"}">
              <i class="fa-solid fa-repeat"></i>
            </button>
          </div>
        </td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll("[data-c-action]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const client = btn.dataset.client;
      const action = btn.dataset.cAction;
      if (action === "statement") showClientStatement(client);
      else if (action === "payment") openAddPaymentModal(client);
      else if (action === "invoice") startNewInvoiceForClient(client);
      else if (action === "toggle-type") toggleClientAccountType(client, btn.dataset.curType);
    });
  });
}

function selectNewAccountType(type) {
  const val = type === "supplier" ? "supplier" : "client";
  const hidden = document.getElementById("new-client-type");
  if (hidden) hidden.value = val;
  const optC = document.getElementById("acct-opt-client");
  const optS = document.getElementById("acct-opt-supplier");
  if (optC) optC.classList.toggle("selected-client", val === "client");
  if (optS) optS.classList.toggle("selected-supplier", val === "supplier");
}

function openAddClientModal(defaultType = "client") {
  ["new-client-name", "new-client-phone", "new-client-address", "new-client-notes"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = "";
  });
  selectNewAccountType(defaultType);
  openModal("add-client-modal");
  setTimeout(() => document.getElementById("new-client-name")?.focus(), 60);
}

async function submitNewClient() {
  const name = (document.getElementById("new-client-name")?.value || "").trim();
  const phone = (document.getElementById("new-client-phone")?.value || "").trim();
  const address = (document.getElementById("new-client-address")?.value || "").trim();
  const notes = (document.getElementById("new-client-notes")?.value || "").trim();
  const account_type = document.getElementById("new-client-type")?.value || "client";

  if (!name) {
    showToast("يرجى إدخال اسم العميل أو المورد", "warning");
    return;
  }

  const btn = document.getElementById("submit-new-client-btn");
  if (btn) btn.disabled = true;

  try {
    const res = await fetch("/api/clients", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, phone, address, opening_balance: 0, account_type, notes })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "تعذر إضافة الحساب");

    closeModals();
    showToast(data.message || `تمت إضافة "${name}" بنجاح`, "success");
    await Promise.all([loadClientsList(), loadDashboardStats()]);
  } catch (err) {
    showToast(err.message || "خطأ في إضافة الحساب", "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

function toggleClientAccountType(clientName, currentType) {
  const nextType = currentType === "supplier" ? "client" : "supplier";
  const nextLabel = nextType === "supplier" ? "مورد (مشتريات — له عندنا)" : "عميل (مبيعات — لنا عنده)";
  showConfirmModal(
    "تغيير تصنيف الحساب",
    `هل تريد تغيير تصنيف "${clientName}" إلى: ${nextLabel}؟ لن تتغير أي أرقام أو فواتير.`,
    async () => {
      try {
        const res = await fetch(`/api/clients/${encodeURIComponent(clientName)}/type`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ account_type: nextType })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "تعذر تحديث التصنيف");
        showToast(data.message || "تم تحديث التصنيف بنجاح", "success");
        await Promise.all([loadClientsList(), loadDashboardStats()]);
      } catch (err) {
        showToast(err.message || "حدث خطأ أثناء التعديل", "error");
      }
    },
    "نعم، حدّث التصنيف",
    "btn-primary"
  );
}

/* ==================== CLIENT STATEMENT MODAL ==================== */
function setStatementFilter(filterType) {
  currentStatementFilter = filterType || "all";
  document.querySelectorAll("#stmt-filter-pills .filter-pill").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.stmtFilter === currentStatementFilter);
  });
  if (currentStatementData) renderStatementLedgerRows(currentStatementData);
}

async function showClientStatement(clientName) {
  if (!clientName) return;
  currentStatementClient = clientName;
  currentStatementFilter = "all";
  document.querySelectorAll("#stmt-filter-pills .filter-pill").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.stmtFilter === "all");
  });

  const titleEl = document.getElementById("stmt-client-title");
  const subEl = document.getElementById("stmt-client-subtitle");
  if (titleEl) {
    const rolePrefix = isSupplierAccount(clientName) ? "كشف حساب المورد" : "كشف حساب العميل";
    titleEl.innerHTML = `<i class="fa-solid fa-file-invoice-dollar text-primary"></i> ${rolePrefix}: ${escapeHtml(clientName)}`;
  }
  if (subEl) subEl.textContent = "جاري تحميل أحدث الحركات...";

  const tbody = document.getElementById("stmt-tbody");
  if (tbody) tbody.innerHTML = `<tr><td colspan="7" class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i> جاري التحميل...</td></tr>`;

  openModal("client-statement-modal");

  try {
    const res = await fetch(`/api/clients/${encodeURIComponent(clientName)}/statement`);
    if (!res.ok) throw new Error("تعذر تحميل كشف الحساب");
    const stmt = await res.json();
    currentStatementData = stmt;

    const activeCount = (stmt.active_invoices || []).length;
    const payCount = (stmt.payments || []).length;
    if (subEl) {
      const cleanPhone = (stmt.phone || "").trim();
      const showPhone = cleanPhone && !/^010000000\d\d$/.test(cleanPhone);
      subEl.textContent = `${activeCount} فاتورة معتمدة • ${payCount} دفعة مسجلة${showPhone ? " • " + cleanPhone : ""}`;
    }

    const setEl = (id, v) => {
      const el = document.getElementById(id);
      if (el) el.textContent = v;
    };
    setEl("stmt-debit", `${fmtMoney(stmt.total_active_invoices)} ج.م`);
    setEl("stmt-credit", `${fmtMoney(stmt.total_payments)} ج.م`);
    setEl("stmt-balance", `${fmtMoney(stmt.net_remaining)} ج.م`);

    const encoded = encodeURIComponent(clientName);
    const viewPdfBtn = document.getElementById("stmt-view-pdf-btn");
    if (viewPdfBtn) viewPdfBtn.href = buildDownloadUrl(`/api/clients/${encoded}/statement/pdf`, false);
    const pdfBtn = document.getElementById("stmt-download-pdf-btn");
    if (pdfBtn) pdfBtn.href = buildDownloadUrl(`/api/clients/${encoded}/statement/pdf`, true);

    const excelBtn = document.getElementById("stmt-download-special-btn");
    if (excelBtn) {
      if (SPECIAL_EXCEL_CLIENTS.has(clientName)) {
        excelBtn.style.display = "inline-flex";
        excelBtn.href = buildDownloadUrl(`/api/special-files/${encoded}/download`);
      } else {
        excelBtn.style.display = "none";
      }
    }

    renderStatementLedgerRows(stmt);
    renderOutsideAccountInvoices(stmt);
  } catch (err) {
    console.error(err);
    showToast(err.message || "خطأ في تحميل كشف الحساب", "error");
    if (tbody) tbody.innerHTML = `<tr><td colspan="7" class="empty-state text-danger">تعذر تحميل كشف الحساب</td></tr>`;
  }
}

function renderStatementLedgerRows(stmt) {
  const tbody = document.getElementById("stmt-tbody");
  if (!tbody) return;

  // STRICT: Use ONLY active_invoices (never fall back to outside_account_invoices)
  const activeInvoices = Array.isArray(stmt.active_invoices) ? stmt.active_invoices : [];
  const payments = Array.isArray(stmt.payments) ? stmt.payments : [];

  const events = [];
  activeInvoices.forEach((inv) => {
    events.push({
      type: "invoice",
      id: inv.id,
      date: inv.invoice_date || "",
      sortOrder: 0,
      label: inv.invoice_no || `فاتورة #${inv.id}`,
      sub: `${fmtInt(inv.total_pieces)} قطعة • ${fmtArea(inv.total_area)} م²${inv.notes ? " — " + inv.notes : ""}`,
      debit: Number(inv.net_amount || 0),
      credit: 0
    });
  });

  payments.forEach((p) => {
    events.push({
      type: "payment",
      id: p.id,
      date: p.payment_date || "",
      sortOrder: 1,
      label: `دفعة / واصل (${p.payment_method || "نقداً"})`,
      sub: p.notes || (p.currency && p.currency !== "EGP" ? `${fmtMoney(p.amount)} ${p.currency}` : "دفعة مسددة"),
      debit: 0,
      credit: Number(p.amount_egp || 0)
    });
  });

  events.sort((a, b) => {
    if (a.date !== b.date) return a.date.localeCompare(b.date);
    if (a.sortOrder !== b.sortOrder) return a.sortOrder - b.sortOrder;
    return (a.id || 0) - (b.id || 0);
  });

  let runningBalance = 0;
  const enriched = events.map((ev) => {
    runningBalance = Number((runningBalance + ev.debit - ev.credit).toFixed(2));
    return Object.assign({}, ev, { balance: runningBalance });
  });

  const visible = enriched.filter((ev) => {
    if (currentStatementFilter === "invoices") return ev.type === "invoice";
    if (currentStatementFilter === "payments") return ev.type === "payment";
    return true;
  });

  if (!visible.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">لا توجد حركات مسجلة ضمن هذا الفلتر</td></tr>`;
    return;
  }

  tbody.innerHTML = visible.map((ev) => {
    const rowCls = ev.type === "payment" ? "statement-row-payment" : "statement-row-invoice";
    const typeBadge = ev.type === "payment"
      ? `<span class="badge badge-success">دفعة واصلة</span>`
      : `<span class="badge badge-primary">فاتورة</span>`;

    const actionHtml = ev.type === "invoice"
      ? `
        <div class="action-group">
          <button type="button" class="btn btn-outline btn-icon" title="فتح الفاتورة" onclick="viewInvoiceDetail(${ev.id})">
            <i class="fa-solid fa-eye"></i>
          </button>
          <button type="button" class="btn btn-warning btn-icon" title="تحويل / نسخ بأسعار جديدة" onclick="openConvertInvoiceModal(${ev.id})">
            <i class="fa-solid fa-right-left"></i>
          </button>
          <a href="${buildDownloadUrl(`/api/invoices/${ev.id}/export-pdf`, false)}" target="_blank" class="btn btn-danger-soft btn-icon" title="عرض PDF في تاب جديدة">
            <i class="fa-solid fa-file-pdf"></i>
          </a>
        </div>
      `
      : `
        <button type="button" class="btn btn-danger-soft btn-xs" data-del-payment="${ev.id}" title="حذف الدفعة">
          <i class="fa-solid fa-trash-can"></i> حذف
        </button>
      `;

    return `
      <tr class="${rowCls}">
        <td class="tabular-nums text-muted cell-nowrap">${escapeHtml(ev.date)}</td>
        <td class="cell-nowrap">${typeBadge}</td>
        <td>
          <div class="fw-bold">${escapeHtml(ev.label)}</div>
          <div class="text-muted" style="font-size:0.77rem;">${escapeHtml(ev.sub)}</div>
        </td>
        <td class="text-left tabular-nums fw-bold cell-nowrap">${ev.debit > 0 ? fmtMoney(ev.debit) : "—"}</td>
        <td class="text-left tabular-nums fw-bold text-success cell-nowrap">${ev.credit > 0 ? fmtMoney(ev.credit) : "—"}</td>
        <td class="text-left tabular-nums fw-bold cell-nowrap ${ev.balance > 0 ? "text-danger" : "text-success"}">${fmtMoney(ev.balance)}</td>
        <td class="text-center no-print cell-nowrap">${actionHtml}</td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll("[data-del-payment]").forEach((btn) => {
    btn.addEventListener("click", () => {
      deletePayment(Number(btn.dataset.delPayment), stmt.client_name);
    });
  });
}

function renderOutsideAccountInvoices(stmt) {
  const outsideList = Array.isArray(stmt) ? stmt : (stmt?.outside_account_invoices || []);
  const outsidePays = Array.isArray(stmt) ? [] : (stmt?.outside_account_payments || []);
  const section = document.getElementById("stmt-outside-section");
  const tbody = document.getElementById("stmt-outside-tbody");
  const sumBar = document.getElementById("stmt-outside-summary");
  const payWrap = document.getElementById("stmt-outside-payments-wrap");
  const payTbody = document.getElementById("stmt-outside-pay-tbody");
  const outPdfBtn = document.getElementById("stmt-outside-pdf-btn");
  if (!section || !tbody) return;

  const combBanner = document.getElementById("stmt-combined-banner");
  if (!outsideList.length && !outsidePays.length) {
    if (combBanner) combBanner.style.display = "none";
    section.style.display = "none";
    tbody.innerHTML = "";
    if (payTbody) payTbody.innerHTML = "";
    if (sumBar) sumBar.style.display = "none";
    if (payWrap) payWrap.style.display = "none";
    if (outPdfBtn) outPdfBtn.style.display = "none";
    return;
  }

  section.style.display = "block";
  if (outPdfBtn && stmt?.client_name) {
    outPdfBtn.style.display = "inline-flex";
    outPdfBtn.href = buildDownloadUrl(`/api/clients/${encodeURIComponent(stmt.client_name)}/outside-statement/pdf`, false);
  }

  const outInvTot = Number(stmt?.outside_total_invoices ?? outsideList.reduce((a, b) => a + Number(b.net_amount || 0), 0));
  const outPayTot = Number(stmt?.outside_total_payments ?? outsidePays.reduce((a, b) => a + Number(b.amount_egp || 0), 0));
  const outRemTot = Number(stmt?.outside_net_remaining ?? (outInvTot - outPayTot));

  if (sumBar) {
    sumBar.style.display = "grid";
    const setEl = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
    setEl("stmt-out-inv-tot", `${fmtMoney(outInvTot)} ج.م`);
    setEl("stmt-out-pay-tot", `${fmtMoney(outPayTot)} ج.م`);
    setEl("stmt-out-rem-tot", `${fmtMoney(outRemTot)} ج.م`);
  }
  if (combBanner) {
    const mainInv = Number(stmt?.total_active_invoices || 0);
    const mainPay = Number(stmt?.total_payments || 0);
    const combInv = Number(stmt?.combined_total_invoices ?? (mainInv + outInvTot));
    const combPay = Number(stmt?.combined_total_payments ?? (mainPay + outPayTot));
    const combRem = Number(stmt?.combined_net_remaining ?? (combInv - combPay));
    const setC = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
    setC("stmt-comb-client-name", stmt?.client_name || "العميل");
    setC("stmt-comb-vol-line", `الفولاكوس: ${fmtMoney(outInvTot)} ج | واصل: ${fmtMoney(outPayTot)} ج | متبقي: ${fmtMoney(outRemTot)} ج`);
    setC("stmt-comb-inv", `${fmtMoney(combInv)} ج.م`);
    setC("stmt-comb-pay", `${fmtMoney(combPay)} ج.م`);
    setC("stmt-comb-rem", `${fmtMoney(combRem)} ج.م`);
    combBanner.style.display = "block";
  }

  tbody.innerHTML = outsideList.map((inv) => `
    <tr>
      <td class="fw-bold">${escapeHtml(inv.invoice_no)}</td>
      <td class="tabular-nums text-muted">${escapeHtml(inv.invoice_date)}</td>
      <td class="tabular-nums">${fmtInt(inv.total_pieces)} قطعة • ${fmtArea(inv.total_area)} م²</td>
      <td class="text-left tabular-nums fw-bold">${fmtMoney(inv.net_amount)} ج.م</td>
      <td class="text-center no-print">
        <div class="action-group">
          <button type="button" class="btn btn-outline btn-xs" onclick="viewInvoiceDetail(${inv.id})">
            <i class="fa-solid fa-eye"></i> فتح
          </button>
          <a href="${buildDownloadUrl(`/api/invoices/${inv.id}/export-pdf`, false)}" target="_blank" class="btn btn-danger-soft btn-xs" title="عرض PDF في تاب جديدة">
            <i class="fa-solid fa-eye"></i> عرض PDF
          </a>
        </div>
      </td>
    </tr>
  `).join("");

  if (payWrap && payTbody) {
    if (outsidePays.length) {
      payWrap.style.display = "block";
      payTbody.innerHTML = outsidePays.map((p) => `
        <tr>
          <td class="tabular-nums text-muted">${escapeHtml(p.payment_date)}</td>
          <td>${escapeHtml(p.notes || "واصل خارج الحساب")}</td>
          <td>${escapeHtml(p.payment_method || "نقداً")}</td>
          <td class="text-left tabular-nums fw-bold" style="color:#047857;">${fmtMoney(p.amount_egp)} ج.م</td>
        </tr>
      `).join("");
    } else {
      payWrap.style.display = "none";
      payTbody.innerHTML = "";
    }
  }
}

function printClientStatement() {
  document.body.classList.add("printing-statement");
  window.print();
  setTimeout(() => document.body.classList.remove("printing-statement"), 400);
}

async function shareClientStatementWhatsApp() {
  if (!currentStatementClient) return;
  try {
    const res = await fetch(`/api/clients/${encodeURIComponent(currentStatementClient)}/whatsapp-statement`);
    const data = await res.json();
    if (!res.ok || !data.url) throw new Error(data.detail || "تعذر تجهيز رسالة واتساب");
    window.open(data.url, "_blank");
  } catch (err) {
    showToast(err.message || "تعذر فتح واتساب", "error");
  }
}

/* ==================== INLINE BULK EDIT (INVOICE BUILDER) ==================== */
function toggleInvoiceBulkEditBar(forceState) {
  const bar = document.getElementById("invoice-bulk-edit-bar");
  if (!bar) return;
  const isOpen = typeof forceState === "boolean" ? forceState : !bar.classList.contains("open");
  bar.classList.toggle("open", isOpen);
  if (isOpen) populateBulkMaterialOptions();
}

function populateBulkMaterialOptions() {
  const sel = document.getElementById("bulk-match-mat");
  if (!sel) return;
  const mats = new Set();
  document.querySelectorAll("#invoice-items-tbody tr").forEach((tr) => {
    const m = (tr.querySelector(".col-mat")?.value || "").trim();
    if (m) mats.add(m);
  });
  sel.innerHTML = `<option value="__ALL__">كل بنود الفاتورة</option>` +
    Array.from(mats).map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("");
}

function parsePriceRuleInput(rawStr, currentPrice) {
  const s = (rawStr || "").trim();
  if (!s) return null;
  if (s.startsWith("+") || s.startsWith("-")) {
    const delta = parseFloat(s);
    if (!isNaN(delta)) return Math.max(0, Number((currentPrice + delta).toFixed(2)));
  }
  const exact = parseFloat(s);
  return isNaN(exact) ? null : exact;
}

function applyInvoiceBulkEdit() {
  const targetMat = document.getElementById("bulk-match-mat")?.value || "__ALL__";
  const newMat = (document.getElementById("bulk-new-mat")?.value || "").trim();
  const priceRule = (document.getElementById("bulk-new-price")?.value || "").trim();

  if (!newMat && !priceRule) {
    showToast("أدخل اسم الصنف الجديد أو السعر الجديد أولاً", "warning");
    return;
  }

  let updated = 0;
  document.querySelectorAll("#invoice-items-tbody tr").forEach((tr) => {
    const matEl = tr.querySelector(".col-mat");
    const prcEl = tr.querySelector(".col-prc");
    const isFree = Boolean(tr.querySelector(".col-free")?.checked);
    const curMat = (matEl?.value || "").trim();
    const qty = parseFloat(tr.querySelector(".col-qty")?.value) || 0;
    if (!curMat && qty === 0) return;

    if (targetMat === "__ALL__" || curMat === targetMat) {
      if (newMat && matEl) matEl.value = newMat;
      if (priceRule && prcEl && !isFree) {
        const nextP = parsePriceRuleInput(priceRule, parseFloat(prcEl.value) || 0);
        if (nextP !== null) prcEl.value = nextP;
      }
      updated++;
    }
  });

  recalculateAll();
  populateBulkMaterialOptions();
  document.getElementById("bulk-new-mat").value = "";
  document.getElementById("bulk-new-price").value = "";
  showToast(`تم تحديث ${updated} بنداً في الفاتورة فوراً`, "success");
}

/* ==================== INVOICE CONVERTER STUDIO (SUPPLIER <-> CLIENT) ==================== */
async function openConvertInvoiceModal(invoiceId) {
  try {
    const res = await fetch(`/api/invoices/${invoiceId}`);
    if (!res.ok) throw new Error("تعذر تحميل بيانات الفاتورة");
    const inv = await res.json();
    initConvertModalWithData(inv);
  } catch (err) {
    showToast(err.message || "خطأ في تحميل الفاتورة", "error");
  }
}

function openConvertCurrentInvoiceModal() {
  const payload = getCurrentInvoicePayload();
  if (!payload.items.length) {
    showToast("لا توجد بنود في الفاتورة الحالية لتحويلها", "warning");
    return;
  }
  const origTotal = payload.items.reduce((s, it) => s + Number(it.total || 0), 0);
  initConvertModalWithData({
    invoice_no: payload.invoice_no || "فاتورة حالية",
    invoice_date: payload.invoice_date || todayISO(),
    client_name: payload.client_name || "الحساب الحالي",
    driver_name: payload.driver_name,
    car_no: payload.car_no,
    loading_place: payload.loading_place,
    supervisor: payload.supervisor || "أحمد جلال",
    net_amount: origTotal,
    items: payload.items
  });
}

function initConvertModalWithData(inv) {
  closeModals();
  convSourceInvoice = inv;

  const srcClient = inv.client_name || "—";
  const srcIsSupplier = isSupplierAccount(srcClient);
  const titleEl = document.getElementById("conv-modal-title");
  const subEl = document.getElementById("conv-modal-subtitle");
  if (titleEl) {
    titleEl.innerHTML = `<i class="fa-solid fa-right-left text-primary"></i> تحويل ونسخ (${escapeHtml(inv.invoice_no)}) — من ${escapeHtml(srcClient)}`;
  }
  if (subEl) {
    subEl.textContent = srcIsSupplier
      ? "تحويل بيان المورد إلى فاتورة بيع لعميل مع تعديل الأصناف والأسعار وحساب صافي ربح الجرار"
      : "نسخ الفاتورة لحساب آخر (مورد أو عميل) مع تعديل أي بند أو سعر وحساب الفرق";
  }

  document.getElementById("conv-src-client-lbl").textContent = srcClient;
  document.getElementById("conv-target-client").value = srcIsSupplier ? "الحاج صلاح" : "";
  const dt = inv.invoice_date || todayISO();
  document.getElementById("conv-inv-date").value = dt;
  const parts = dt.split("-");
  const suggestedNo = parts.length === 3 ? `فاتورة ${parseInt(parts[2], 10)} / ${parseInt(parts[1], 10)}` : `نسخة ${inv.invoice_no}`;
  document.getElementById("conv-inv-no").value = suggestedNo;
  document.getElementById("conv-rule-rename").value = "";
  document.getElementById("conv-rule-price").value = "";

  const tbody = document.getElementById("conv-items-tbody");
  tbody.innerHTML = "";
  (inv.items || []).forEach((it) => addConvertRow(it));

  populateConvertMaterialDropdown();
  recalculateConvertModal();
  openModal("convert-invoice-modal");
}

function addConvertRow(it = null) {
  const tbody = document.getElementById("conv-items-tbody");
  if (!tbody) return;
  const tr = document.createElement("tr");
  const isFree = Boolean(it && it.is_free);
  const origP = Number(it?.price || 0);
  tr.dataset.origPrice = String(origP);
  tr.dataset.pkg = it?.package_no || "";
  tr.dataset.blk = it?.block_no || "";
  tr.dataset.notes = it?.notes || "";

  tr.innerHTML = `
    <td><input type="text" class="conv-inp conv-inp-mat conv-mat" list="materials-datalist" value="${escapeHtml(it?.material_name || "")}" oninput="recalculateConvertModal()"></td>
    <td><input type="number" class="conv-inp conv-qty" step="any" value="${escapeHtml(it?.qty ?? 0)}" oninput="recalculateConvertModal()"></td>
    <td><input type="number" class="conv-inp conv-len" step="any" value="${escapeHtml(it?.length ?? 0)}" oninput="recalculateConvertModal()"></td>
    <td><input type="number" class="conv-inp conv-wid" step="any" value="${escapeHtml(it?.width ?? 0)}" oninput="recalculateConvertModal()"></td>
    <td class="text-center tabular-nums fw-bold conv-area-lbl">0.000</td>
    <td class="text-center tabular-nums text-muted">${fmtMoney(origP)}</td>
    <td><input type="number" class="conv-inp conv-prc" step="any" value="${escapeHtml(origP)}" ${isFree ? "readonly" : ""} oninput="recalculateConvertModal()"></td>
    <td class="text-left tabular-nums fw-bold text-primary conv-tot-lbl">0.00</td>
    <td class="text-center"><input type="checkbox" class="conv-free" ${isFree ? "checked" : ""} onchange="onConvertToggleFree(this)"></td>
    <td class="text-center">
      <button type="button" class="btn btn-danger-soft btn-icon" onclick="this.closest('tr').remove(); recalculateConvertModal(); populateConvertMaterialDropdown();">
        <i class="fa-solid fa-trash-can"></i>
      </button>
    </td>
  `;
  tbody.appendChild(tr);
  recalculateConvertModal();
}

function onConvertToggleFree(cb) {
  const tr = cb.closest("tr");
  const prc = tr.querySelector(".conv-prc");
  if (cb.checked) {
    prc.dataset.prev = prc.value;
    prc.value = 0;
    prc.readOnly = true;
  } else {
    prc.readOnly = false;
    if (prc.dataset.prev) prc.value = prc.dataset.prev;
  }
  recalculateConvertModal();
}

function populateConvertMaterialDropdown() {
  const sel = document.getElementById("conv-rule-mat");
  if (!sel) return;
  const mats = new Set();
  document.querySelectorAll("#conv-items-tbody tr").forEach((tr) => {
    const m = (tr.querySelector(".conv-mat")?.value || "").trim();
    if (m) mats.add(m);
  });
  sel.innerHTML = `<option value="__ALL__">كل البنود</option>` +
    Array.from(mats).map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("");
}

function applyConvertBatchRule() {
  const targetMat = document.getElementById("conv-rule-mat")?.value || "__ALL__";
  const renameTo = (document.getElementById("conv-rule-rename")?.value || "").trim();
  const priceRule = (document.getElementById("conv-rule-price")?.value || "").trim();
  if (!renameTo && !priceRule) {
    showToast("أدخل اسم الصنف البديل أو السعر الجديد أولاً", "warning");
    return;
  }

  let cnt = 0;
  document.querySelectorAll("#conv-items-tbody tr").forEach((tr) => {
    const matEl = tr.querySelector(".conv-mat");
    const prcEl = tr.querySelector(".conv-prc");
    const isFree = Boolean(tr.querySelector(".conv-free")?.checked);
    const curMat = (matEl?.value || "").trim();
    if (targetMat === "__ALL__" || curMat === targetMat) {
      if (renameTo && matEl) matEl.value = renameTo;
      if (priceRule && prcEl && !isFree) {
        const nextP = parsePriceRuleInput(priceRule, parseFloat(prcEl.value) || 0);
        if (nextP !== null) prcEl.value = nextP;
      }
      cnt++;
    }
  });

  document.getElementById("conv-rule-rename").value = "";
  document.getElementById("conv-rule-price").value = "";
  populateConvertMaterialDropdown();
  recalculateConvertModal();
  showToast(`تم تطبيق التعديل على ${cnt} بنداً بنجاح`, "success", 2400);
}

function recalculateConvertModal() {
  let newTotal = 0;
  document.querySelectorAll("#conv-items-tbody tr").forEach((tr) => {
    const q = parseFloat(tr.querySelector(".conv-qty")?.value) || 0;
    const l = parseFloat(tr.querySelector(".conv-len")?.value) || 0;
    const w = parseFloat(tr.querySelector(".conv-wid")?.value) || 0;
    const isFree = Boolean(tr.querySelector(".conv-free")?.checked);
    const p = isFree ? 0 : (parseFloat(tr.querySelector(".conv-prc")?.value) || 0);
    const area = q * l * w;
    const tot = isFree ? 0 : area * p;
    newTotal += tot;

    const aEl = tr.querySelector(".conv-area-lbl");
    const tEl = tr.querySelector(".conv-tot-lbl");
    if (aEl) aEl.textContent = area.toFixed(3);
    if (tEl) tEl.textContent = fmtMoney(tot);
  });

  const origTotal = Number(convSourceInvoice?.net_amount || 0);
  const diff = Number((newTotal - origTotal).toFixed(2));

  document.getElementById("conv-orig-total").textContent = `${fmtMoney(origTotal)} ج.م`;
  document.getElementById("conv-new-total").textContent = `${fmtMoney(newTotal)} ج.م`;
  const diffEl = document.getElementById("conv-diff-total");
  const boxEl = document.getElementById("conv-profit-box");
  if (diffEl) diffEl.textContent = `${diff >= 0 ? "+" : ""}${fmtMoney(diff)} ج.م`;
  if (boxEl) {
    boxEl.classList.toggle("profit-pos", diff >= 0);
    boxEl.classList.toggle("profit-neg", diff < 0);
  }
}

function collectConvertedInvoicePayload() {
  const clientName = (document.getElementById("conv-target-client")?.value || "").trim();
  const invNo = (document.getElementById("conv-inv-no")?.value || "").trim();
  const invDate = document.getElementById("conv-inv-date")?.value || todayISO();
  const items = [];

  document.querySelectorAll("#conv-items-tbody tr").forEach((tr, idx) => {
    const mat = (tr.querySelector(".conv-mat")?.value || "").trim();
    const q = parseFloat(tr.querySelector(".conv-qty")?.value) || 0;
    const l = parseFloat(tr.querySelector(".conv-len")?.value) || 0;
    const w = parseFloat(tr.querySelector(".conv-wid")?.value) || 0;
    const isFree = Boolean(tr.querySelector(".conv-free")?.checked);
    const p = isFree ? 0 : (parseFloat(tr.querySelector(".conv-prc")?.value) || 0);
    const area = Number((q * l * w).toFixed(3));
    const total = isFree ? 0 : Number((area * p).toFixed(2));
    if (mat && q > 0) {
      items.push({
        package_no: tr.dataset.pkg || String(idx + 1),
        block_no: tr.dataset.blk || "",
        material_name: mat,
        qty: q,
        length: l,
        width: w,
        area,
        price: p,
        total,
        is_free: isFree,
        notes: isFree ? "فري" : (tr.dataset.notes || "")
      });
    }
  });

  const targetIsHajSalah = clientName === "الحاج صلاح";
  return {
    invoice_no: invNo,
    invoice_date: invDate,
    client_name: clientName,
    driver_name: targetIsHajSalah ? "" : (convSourceInvoice?.driver_name || ""),
    car_no: targetIsHajSalah ? "" : (convSourceInvoice?.car_no || ""),
    loading_place: targetIsHajSalah ? "" : (convSourceInvoice?.loading_place || ""),
    supervisor: convSourceInvoice?.supervisor || "أحمد جلال",
    discount: 0,
    paid_amount: 0,
    notes: convSourceInvoice?.invoice_no ? `محوّلة من ${convSourceInvoice.invoice_no}` : "",
    items
  };
}

function loadConvertIntoBuilder() {
  const payload = collectConvertedInvoicePayload();
  if (!payload.items.length) {
    showToast("لا توجد بنود صالحة للتحميل", "warning");
    return;
  }
  closeModals();
  setupInitialInvoiceRows();
  switchTab("new-invoice-pane");

  document.getElementById("meta-client-name").value = payload.client_name;
  document.getElementById("meta-inv-no").value = payload.invoice_no;
  document.getElementById("meta-inv-date").value = payload.invoice_date;
  document.getElementById("meta-driver-name").value = payload.driver_name;
  document.getElementById("meta-car-no").value = payload.car_no;
  document.getElementById("meta-loading-place").value = payload.loading_place;
  document.getElementById("meta-supervisor").value = payload.supervisor;
  document.getElementById("meta-notes").value = payload.notes;

  const tbody = document.getElementById("invoice-items-tbody");
  tbody.innerHTML = "";
  payload.items.forEach((it) => addRowToInvoice(it));
  recalculateAll();
  showToast("تم تجهيز الفاتورة الجديدة في الاسطنبة — راجعها واضغط «حفظ الفاتورة»", "success", 4200);
}

async function saveConvertedInvoiceDirect() {
  const payload = collectConvertedInvoicePayload();
  if (!payload.client_name) {
    showToast("يرجى تحديد العميل أو المورد المستهدف أولاً", "warning");
    document.getElementById("conv-target-client")?.focus();
    return;
  }
  if (!payload.invoice_no) {
    showToast("يرجى إدخال رقم الفاتورة الجديدة", "warning");
    document.getElementById("conv-inv-no")?.focus();
    return;
  }
  if (!payload.items.length) {
    showToast("يرجى إدخال بند واحد على الأقل", "warning");
    return;
  }

  const btn = document.getElementById("btn-conv-save-direct");
  const prevHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> جاري الحفظ والمزامنة...`;
  }

  try {
    const res = await fetch("/api/invoices", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "تعذر حفظ الفاتورة الجديدة");

    closeModals();
    showToast(`تم حفظ "${payload.invoice_no}" لحساب ${payload.client_name} وتحديث الكشف والـ PDF على الجهاز بنجاح`, "success", 5000);
    await Promise.all([loadDashboardStats(), loadClientsList(), loadInvoicesArchive()]);
  } catch (err) {
    showToast(err.message || "خطأ أثناء حفظ الفاتورة الجديدة", "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = prevHtml;
    }
  }
}

/* ==================== PAYMENTS ==================== */
function openAddPaymentModal(clientName = "") {
  const clientInput = document.getElementById("pay-client-name");
  const dateInput = document.getElementById("pay-date");
  const amountInput = document.getElementById("pay-amount");
  const currencyInput = document.getElementById("pay-currency");
  const rateInput = document.getElementById("pay-rate");
  const methodInput = document.getElementById("pay-method");
  const notesInput = document.getElementById("pay-notes");

  if (clientInput) clientInput.value = clientName || "";
  if (dateInput) dateInput.value = todayISO();
  if (amountInput) amountInput.value = "";
  if (currencyInput) currencyInput.value = "EGP";
  if (rateInput) rateInput.value = "1";
  if (methodInput) methodInput.value = "نقداً";
  if (notesInput) notesInput.value = "";

  updatePaymentEgpPreview();
  openModal("payment-modal");
  setTimeout(() => (clientName ? amountInput?.focus() : clientInput?.focus()), 60);
}

function onPaymentCurrencyChange() {
  const currency = document.getElementById("pay-currency")?.value || "EGP";
  const rateInput = document.getElementById("pay-rate");
  if (rateInput && currency === "EGP") rateInput.value = "1";
  updatePaymentEgpPreview();
}

function updatePaymentEgpPreview() {
  const amount = parseFloat(document.getElementById("pay-amount")?.value) || 0;
  const currency = document.getElementById("pay-currency")?.value || "EGP";
  const rate = parseFloat(document.getElementById("pay-rate")?.value) || 1;
  const box = document.getElementById("pay-egp-preview");
  const valEl = document.getElementById("pay-egp-value");
  if (!box || !valEl) return;

  if (amount > 0 && currency !== "EGP") {
    box.style.display = "flex";
    valEl.textContent = `${fmtMoney(amount * rate)} ج.م`;
  } else {
    box.style.display = "none";
  }
}

async function submitPayment() {
  const clientName = (document.getElementById("pay-client-name")?.value || "").trim();
  const paymentDate = (document.getElementById("pay-date")?.value || "").trim();
  const amount = parseFloat(document.getElementById("pay-amount")?.value);
  const currency = document.getElementById("pay-currency")?.value || "EGP";
  const exchangeRate = parseFloat(document.getElementById("pay-rate")?.value) || 1.0;
  const paymentMethod = document.getElementById("pay-method")?.value || "نقداً";
  const notes = (document.getElementById("pay-notes")?.value || "").trim();

  if (!clientName) {
    showToast("يرجى اختيار أو كتابة اسم العميل", "warning");
    document.getElementById("pay-client-name")?.focus();
    return;
  }
  if (!paymentDate) {
    showToast("يرجى تحديد تاريخ الدفعة", "warning");
    document.getElementById("pay-date")?.focus();
    return;
  }
  if (isNaN(amount) || amount <= 0) {
    showToast("يرجى إدخال مبلغ صحيح أكبر من الصفر", "warning");
    document.getElementById("pay-amount")?.focus();
    return;
  }

  const btn = document.getElementById("submit-payment-btn");
  const prevHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> جاري الحفظ وتحديث الحساب...`;
  }

  try {
    const res = await fetch("/api/payments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        client_name: clientName,
        payment_date: paymentDate,
        amount,
        currency,
        exchange_rate: exchangeRate,
        payment_method: paymentMethod,
        is_outside: document.getElementById("pay-is-outside")?.value === "1",
        notes
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "فشل تسجيل الدفعة");

    const wasStatementOpen = document.getElementById("client-statement-modal")?.classList.contains("open") &&
      currentStatementClient === clientName;

    document.getElementById("payment-modal")?.classList.remove("open");
    showToast(`تم تسجيل الدفعة (${fmtMoney(data.amount_egp)} ج.م) لحساب ${clientName} وتحديث كشف الحساب والـ PDF تلقائياً`, "success", 5000);

    await Promise.all([loadDashboardStats(), loadClientsList()]);
    if (wasStatementOpen || currentStatementClient === clientName) {
      await showClientStatement(clientName);
    }
  } catch (err) {
    showToast(err.message || "حدث خطأ أثناء تسجيل الدفعة", "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = prevHtml;
    }
  }
}

function deletePayment(paymentId, clientName) {
  showConfirmModal(
    "حذف الدفعة",
    "هل أنت متأكد من حذف هذه الدفعة؟ سيتم إعادة احتساب الرصيد وتحديث كشف الحساب والـ PDF تلقائياً.",
    async () => {
      try {
        const res = await fetch(`/api/payments/${paymentId}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "تعذر حذف الدفعة");
        showToast("تم حذف الدفعة وتحديث الحساب بنجاح", "success");
        await Promise.all([loadDashboardStats(), loadClientsList()]);
        if (clientName) await showClientStatement(clientName);
      } catch (err) {
        showToast(err.message || "خطأ أثناء حذف الدفعة", "error");
      }
    },
    "نعم، احذف الدفعة",
    "btn-danger"
  );
}

/* ==================== MATERIALS & PRICES ==================== */
async function loadMaterials() {
  try {
    const res = await fetch("/api/materials");
    if (!res.ok) return;
    materialsList = await res.json();
    const dl = document.getElementById("materials-datalist");
    if (dl) {
      dl.innerHTML = materialsList
        .map((m) => `<option value="${escapeHtml(m.name)}"></option>`)
        .join("");
    }
    if (currentActiveTab === "prices-pane") renderPricesTab();
  } catch (err) {
    console.error("loadMaterials error:", err);
  }
}

function renderPricesTab() {
  const tbody = document.getElementById("prices-tbody");
  if (!tbody) return;

  if (!materialsList.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="empty-state">لا توجد خامات مسجلة بعد</td></tr>`;
    return;
  }

  tbody.innerHTML = materialsList.map((m) => `
    <tr>
      <td class="fw-bold">${escapeHtml(m.name)}</td>
      <td><input type="text" id="price-thick-${m.id}" class="form-control" value="${escapeHtml(m.default_thickness || "2 سم")}" style="max-width:120px;"></td>
      <td><input type="number" id="price-val-${m.id}" class="form-control tabular-nums" step="any" value="${escapeHtml(m.default_price)}" style="max-width:140px;"></td>
      <td><input type="text" id="price-notes-${m.id}" class="form-control" value="${escapeHtml(m.notes || "")}" placeholder="ملاحظات..."></td>
      <td class="text-center">
        <button type="button" class="btn btn-primary btn-xs" data-save-mat-id="${m.id}" data-save-mat-name="${escapeHtml(m.name)}">
          <i class="fa-solid fa-floppy-disk"></i> حفظ
        </button>
      </td>
    </tr>
  `).join("");

  tbody.querySelectorAll("[data-save-mat-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      saveMaterialPrice(Number(btn.dataset.saveMatId), btn.dataset.saveMatName);
    });
  });
}

async function saveMaterialPrice(id, name) {
  const default_thickness = (document.getElementById(`price-thick-${id}`)?.value || "2 سم").trim();
  const default_price = parseFloat(document.getElementById(`price-val-${id}`)?.value) || 0;
  const notes = (document.getElementById(`price-notes-${id}`)?.value || "").trim();

  try {
    const res = await fetch("/api/materials", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, default_thickness, default_price, notes })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "فشل حفظ السعر");
    showToast(`تم تحديث سعر "${name}" بنجاح`, "success");
    await loadMaterials();
  } catch (err) {
    showToast(err.message || "خطأ في حفظ السعر", "error");
  }
}

async function addNewMaterial() {
  const name = (document.getElementById("new-mat-name")?.value || "").trim();
  const default_thickness = (document.getElementById("new-mat-thick")?.value || "3 سم").trim();
  const default_price = parseFloat(document.getElementById("new-mat-price")?.value) || 0;

  if (!name) {
    showToast("يرجى إدخال اسم الخامة الجديدة", "warning");
    return;
  }

  try {
    const res = await fetch("/api/materials", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, default_thickness, default_price, notes: "" })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "تعذر إضافة الخامة");

    document.getElementById("new-mat-name").value = "";
    document.getElementById("new-mat-price").value = "";
    showToast(`تمت إضافة الخامة "${name}" بنجاح`, "success");
    await loadMaterials();
  } catch (err) {
    showToast(err.message || "خطأ أثناء الإضافة", "error");
  }
}

/* ==================== FILE REPOSITORY ==================== */
async function loadRepository() {
  const tbody = document.getElementById("repo-files-tbody");
  if (tbody) tbody.innerHTML = `<tr><td colspan="5" class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i> جاري فحص الملفات...</td></tr>`;

  try {
    const res = await fetch("/api/repository/tree");
    const data = await res.json();
    if (data.error) {
      if (tbody) tbody.innerHTML = `<tr><td colspan="5" class="empty-state">${escapeHtml(data.error)}</td></tr>`;
      return;
    }

    repoTreeData = data.tree || [];
    const totalFilesEl = document.getElementById("repo-total-files");
    const totalFoldersEl = document.getElementById("repo-total-folders");
    if (totalFilesEl) totalFilesEl.textContent = fmtInt(data.total_files || 0);
    if (totalFoldersEl) totalFoldersEl.textContent = fmtInt(data.folders_count || 0);

    const pills = document.getElementById("repo-folder-pills");
    if (pills) {
      let html = `<button type="button" class="filter-pill ${selectedRepoFolder === null ? "active" : ""}" data-folder="">الكل (${fmtInt(data.total_files || 0)})</button>`;
      repoTreeData.forEach((folder) => {
        const active = selectedRepoFolder === folder.folder_name ? "active" : "";
        html += `<button type="button" class="filter-pill ${active}" data-folder="${escapeHtml(folder.folder_name)}">${escapeHtml(folder.folder_name)} (${folder.count})</button>`;
      });
      pills.innerHTML = html;
      pills.querySelectorAll("button").forEach((btn) => {
        btn.addEventListener("click", () => {
          selectedRepoFolder = btn.dataset.folder || null;
          pills.querySelectorAll("button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          renderRepoFiles();
        });
      });
    }

    renderRepoFiles();
  } catch (err) {
    console.error("loadRepository error:", err);
    showToast("تعذر تحميل مستودع الملفات", "error");
  }
}

function filterRepoFiles() {
  renderRepoFiles();
}

function getFileTypeIcon(ext) {
  const e = (ext || "").toLowerCase();
  if (e === ".xlsx" || e === ".xls" || e === ".csv") return `<i class="fa-solid fa-file-excel text-success"></i>`;
  if (e === ".pdf") return `<i class="fa-solid fa-file-pdf text-danger"></i>`;
  if ([".png", ".jpg", ".jpeg", ".webp"].includes(e)) return `<i class="fa-solid fa-file-image text-primary"></i>`;
  return `<i class="fa-solid fa-file-lines text-muted"></i>`;
}

function renderRepoFiles() {
  const tbody = document.getElementById("repo-files-tbody");
  if (!tbody) return;

  const q = (document.getElementById("repo-search-input")?.value || "").trim().toLowerCase();
  let files = [];

  repoTreeData.forEach((folder) => {
    if (selectedRepoFolder && folder.folder_name !== selectedRepoFolder) return;
    (folder.files || []).forEach((f) => {
      if (!q || (f.name || "").toLowerCase().includes(q) || (folder.folder_name || "").toLowerCase().includes(q)) {
        files.push(Object.assign({}, f, { folder_name: folder.folder_name }));
      }
    });
  });

  if (!files.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="empty-state"><i class="fa-regular fa-folder-open"></i>لا توجد ملفات مطابقة</td></tr>`;
    return;
  }

  tbody.innerHTML = files.map((f) => {
    const ext = (f.ext || "").toLowerCase();
    const canOpenInline = [".pdf", ".png", ".jpg", ".jpeg", ".webp", ".jfif"].includes(ext);
    const viewUrl = buildDownloadUrl(`/api/repository/download?path=${encodeURIComponent(f.rel_path)}`, false);
    const dlUrl = buildDownloadUrl(`/api/repository/download?path=${encodeURIComponent(f.rel_path)}`, true);
    return `
      <tr>
        <td class="fw-bold">${getFileTypeIcon(f.ext)} &nbsp;${escapeHtml(f.name)}</td>
        <td><span class="badge badge-slate">${escapeHtml(f.folder_name)}</span></td>
        <td class="text-center tabular-nums text-muted">${escapeHtml(f.size_kb)} KB</td>
        <td class="text-center tabular-nums text-muted">${escapeHtml(f.mtime)}</td>
        <td class="text-center">
          <div class="action-group">
            ${canOpenInline ? `
              <a href="${viewUrl}" target="_blank" class="btn btn-outline btn-xs" title="عرض في تاب جديدة بدون تحميل">
                <i class="fa-solid fa-up-right-from-square"></i> عرض
              </a>
            ` : `
              <button type="button" class="btn btn-outline btn-xs" data-preview-path="${escapeHtml(f.rel_path)}">
                <i class="fa-solid fa-eye"></i> معاينة
              </button>
            `}
            <a href="${dlUrl}" target="_blank" class="btn btn-primary btn-xs" title="تحميل على الجهاز">
              <i class="fa-solid fa-download"></i> تحميل
            </a>
          </div>
        </td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll("[data-preview-path]").forEach((btn) => {
    btn.addEventListener("click", () => previewRepoFile(btn.dataset.previewPath));
  });
}

async function previewRepoFile(relPath) {
  const titleEl = document.getElementById("preview-modal-title");
  const contentEl = document.getElementById("preview-modal-content");
  if (titleEl) titleEl.innerHTML = `<i class="fa-solid fa-eye text-primary"></i> معاينة الملف`;
  if (contentEl) contentEl.innerHTML = `<div class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i> جاري تجهيز المعاينة...</div>`;

  openModal("repo-preview-modal");

  try {
    const res = await fetch(`/api/repository/preview?path=${encodeURIComponent(relPath)}`);
    const data = await res.json();
    if (titleEl) titleEl.innerHTML = `<i class="fa-solid fa-file text-primary"></i> ${escapeHtml(data.filename || relPath)}`;

    const viewUrl = buildDownloadUrl(`/api/repository/download?path=${encodeURIComponent(relPath)}`, false);
    const dlUrl = buildDownloadUrl(`/api/repository/download?path=${encodeURIComponent(relPath)}`, true);

    if (data.type === "excel") {
      const sheets = data.sheets || [];
      let html = `<div style="margin-bottom:0.85rem; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem;">
        <span class="badge badge-success">ملف إكسيل • ${sheets.length} ورقة عمل</span>
        <a href="${dlUrl}" target="_blank" class="btn btn-success btn-sm"><i class="fa-solid fa-download"></i> تحميل الملف الأصلي</a>
      </div>`;

      sheets.forEach((sheetName) => {
        const rows = (data.sheets_data && data.sheets_data[sheetName]) || [];
        html += `<h4 style="margin:0.85rem 0 0.45rem; font-weight:800; color:var(--brand-primary);">${escapeHtml(sheetName)}</h4>`;
        html += `<div class="repo-preview-scroll"><table class="data-table"><tbody>`;
        rows.slice(0, 80).forEach((row) => {
          html += `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join("")}</tr>`;
        });
        html += `</tbody></table></div>`;
      });
      contentEl.innerHTML = html;
    } else if (data.type === "pdf") {
      contentEl.innerHTML = `
        <div style="margin-bottom:0.85rem; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem;">
          <span class="badge badge-danger">ملف PDF • ${escapeHtml(data.pages_count)} صفحة</span>
          <div class="action-group">
            <a href="${viewUrl}" target="_blank" class="btn btn-primary btn-sm"><i class="fa-solid fa-eye"></i> عرض في تاب جديدة</a>
            <a href="${dlUrl}" target="_blank" class="btn btn-danger btn-sm"><i class="fa-solid fa-download"></i> تحميل PDF</a>
          </div>
        </div>
        <div class="repo-pdf-text">${escapeHtml(data.text || "لا يوجد نص مستخرج — يمكنك فتح الملف مباشرة بالزر أعلاه.")}</div>
      `;
    } else if (data.type === "image") {
      const imgUrl = buildDownloadUrl(data.download_url || `/api/repository/download?path=${encodeURIComponent(relPath)}`);
      contentEl.innerHTML = `
        <div style="text-align:center;">
          <img src="${imgUrl}" alt="${escapeHtml(data.filename)}" style="max-width:100%; max-height:60vh; border-radius:12px; border:1px solid var(--border);">
          <div style="margin-top:0.9rem;">
            <a href="${dlUrl}" target="_blank" class="btn btn-primary btn-sm"><i class="fa-solid fa-download"></i> تحميل الصورة</a>
          </div>
        </div>
      `;
    } else {
      contentEl.innerHTML = `
        <div class="empty-state">
          <i class="fa-solid fa-file-circle-question"></i>
          <p style="margin-bottom:1rem;">${escapeHtml(data.error || "المعاينة المباشرة غير مدعومة لهذا النوع من الملفات")}</p>
          <a href="${dlUrl}" target="_blank" class="btn btn-primary"><i class="fa-solid fa-download"></i> تحميل الملف</a>
        </div>
      `;
    }
  } catch (err) {
    if (contentEl) contentEl.innerHTML = `<div class="empty-state text-danger">تعذر تحميل معاينة الملف</div>`;
  }
}

/* ==================== AUTHENTICATION & BOOTSTRAP ==================== */
function showLoginScreen() {
  const loginEl = document.getElementById("login-overlay");
  const appEl = document.getElementById("app-wrapper");
  if (loginEl) loginEl.style.display = "flex";
  if (appEl) appEl.style.display = "none";
}

async function unlockApp(username) {
  const loginEl = document.getElementById("login-overlay");
  const appEl = document.getElementById("app-wrapper");
  const userEl = document.getElementById("nav-username");

  if (loginEl) loginEl.style.display = "none";
  if (appEl) appEl.style.display = "block";
  if (userEl) userEl.textContent = username || "admin";

  if (!appInitialized) {
    appInitialized = true;
    initTabs();
    setupInitialInvoiceRows();
  }

  await Promise.all([loadMaterials(), loadClients(), loadDashboardStats()]);
}

async function checkAuthAndInit() {
  try {
    const res = await fetch("/api/auth/me");
    if (res.ok) {
      const data = await res.json();
      if (data.status === "authenticated") {
        await unlockApp(data.username || localStorage.getItem("erp_user") || "admin");
        return;
      }
    }
  } catch (err) {
    console.error("Auth check error:", err);
  }
  showLoginScreen();
}

async function handleLoginSubmit(event) {
  event.preventDefault();
  const username = (document.getElementById("login-username")?.value || "").trim();
  const password = document.getElementById("login-password")?.value || "";
  const errBox = document.getElementById("login-error-msg");
  const btn = document.getElementById("login-submit-btn");

  if (errBox) errBox.style.display = "none";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> جاري التحقق...`;
  }

  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "بيانات الدخول غير صحيحة");

    if (data.token) {
      localStorage.setItem("erp_token", data.token);
      document.cookie = `auth_token=${data.token}; path=/; max-age=86400; SameSite=Lax`;
    }
    localStorage.setItem("erp_user", data.username || username);

    await unlockApp(data.username || username);
    showToast(`أهلاً بك يا ${data.username || username}`, "success", 2600);
  } catch (err) {
    if (errBox) {
      errBox.textContent = err.message || "بيانات الدخول غير صحيحة";
      errBox.style.display = "block";
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i class="fa-solid fa-right-to-bracket"></i> تسجيل الدخول للنظام`;
    }
  }
}

async function handleLogout() {
  try {
    await fetch("/api/auth/logout", { method: "POST" });
  } catch (_) {}
  localStorage.removeItem("erp_token");
  localStorage.removeItem("erp_user");
  sessionStorage.clear();
  document.cookie = "auth_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  closeModals();
  showLoginScreen();
  showToast("تم تسجيل الخروج بنجاح", "info", 2200);
}

document.addEventListener("DOMContentLoaded", () => {
  checkAuthAndInit();
});


/* ==================== SAWING & POLISHING CALCULATOR (نشر ولمعة) ==================== */
function _normalizeSawDimMeters(val) {
  const n = parseFloat(val) || 0;
  return n > 10 ? n / 100 : n;
}

function openSawingPolishingModal(supplierName = null) {
  closeModals();
  const modal = document.getElementById("sawing-polishing-modal");
  if (!modal) return;

  const supInput = document.getElementById("saw-supplier-name");
  const curInvClient = (document.getElementById("meta-client-name")?.value || "").trim();
  if (supInput) {
    supInput.value = supplierName || (isSupplierAccount(curInvClient) ? curInvClient : "شركة ألفا (علي السيوفي وأحمد رضا)");
  }
  const dateInput = document.getElementById("saw-inv-date");
  if (dateInput && !dateInput.value) dateInput.value = todayISO();

  const tbody = document.getElementById("saw-calc-tbody");
  if (tbody && !tbody.rows.length) {
    addSawingCalcRow({ block_no: "", material_name: "ريشة 2 سم", qty: "", length: "", width: "" });
  }
  recalcSawingPolishingModal();
  modal.classList.add("open");
}

function addSawingCalcRow(data = null) {
  const tbody = document.getElementById("saw-calc-tbody");
  if (!tbody) return;
  const tr = document.createElement("tr");
  tr.innerHTML = `
    <td><input type="text" class="form-control saw-blk" value="${escapeHtml(data?.block_no ?? "")}" placeholder="D/26" style="padding:5px 7px;"></td>
    <td><input type="text" class="form-control saw-mat" list="materials-datalist" value="${escapeHtml(data?.material_name ?? "")}" placeholder="ريشة 2 سم..." style="padding:5px 7px;"></td>
    <td><input type="number" class="form-control saw-qty" step="any" value="${escapeHtml(data?.qty ?? "")}" placeholder="56" oninput="recalcSawingPolishingModal()" style="padding:5px 7px;"></td>
    <td><input type="number" class="form-control saw-len" step="any" value="${escapeHtml(data?.length ?? "")}" placeholder="292" oninput="recalcSawingPolishingModal()" style="padding:5px 7px;"></td>
    <td><input type="number" class="form-control saw-wid" step="any" value="${escapeHtml(data?.width ?? "")}" placeholder="164" oninput="recalcSawingPolishingModal()" style="padding:5px 7px;"></td>
    <td class="text-center tabular-nums saw-out-pol-area">0.000</td>
    <td class="text-center tabular-nums saw-out-pol-tot" style="color:#065f46; font-weight:700;">0.00</td>
    <td class="text-center tabular-nums saw-out-saw-area">0.000</td>
    <td class="text-center tabular-nums saw-out-saw-m3" style="color:#92400e; font-weight:700;">0.0000</td>
    <td class="text-center tabular-nums saw-out-saw-tot" style="color:#991b1b; font-weight:800;">0.00</td>
    <td class="text-center">
      <button type="button" class="btn btn-danger-soft btn-icon" onclick="removeSawingCalcRow(this)" title="حذف">
        <i class="fa-solid fa-trash-can"></i>
      </button>
    </td>
  `;
  tbody.appendChild(tr);
  recalcSawingPolishingModal();
}

function removeSawingCalcRow(btn) {
  const tbody = document.getElementById("saw-calc-tbody");
  const tr = btn.closest("tr");
  if (tbody && tbody.rows.length > 1) tr.remove();
  else if (tr) tr.querySelectorAll("input").forEach((i) => { i.value = ""; });
  recalcSawingPolishingModal();
}

function loadCurrentInvoiceIntoSawingModal() {
  const payload = getCurrentInvoicePayload();
  const dimItems = (payload.items || []).filter((it) => Number(it.qty) > 0 && Number(it.length) > 0 && Number(it.width) > 0);
  if (!dimItems.length) {
    showToast("لا توجد بنود مقاسات في الفاتورة الحالية لسحبها", "warning");
    return;
  }
  const tbody = document.getElementById("saw-calc-tbody");
  tbody.innerHTML = "";
  dimItems.forEach((it) => {
    addSawingCalcRow({
      block_no: it.block_no || "",
      material_name: (it.material_name || "").replace(/^لمعة\s*-\s*/, ""),
      qty: it.qty,
      length: it.length,
      width: it.width
    });
  });
  if (payload.invoice_no) {
    const noEl = document.getElementById("saw-inv-no");
    if (noEl && !noEl.value.trim()) noEl.value = payload.invoice_no;
  }
  if (payload.invoice_date) {
    const dtEl = document.getElementById("saw-inv-date");
    if (dtEl) dtEl.value = payload.invoice_date;
  }
  recalcSawingPolishingModal();
  showToast(`تم سحب ${dimItems.length} بند من الفاتورة الحالية`, "success");
}

function collectSawingPolishingPayload(mode = "both") {
  const addLenCm = parseFloat(document.getElementById("saw-add-len")?.value) || 0;
  const addWidCm = parseFloat(document.getElementById("saw-add-wid")?.value) || 0;
  const factor = parseFloat(document.getElementById("saw-cubic-factor")?.value) || 0.033;
  const sawPriceM3 = parseFloat(document.getElementById("saw-price-m3")?.value) || 1350;
  const polPriceM2 = parseFloat(document.getElementById("saw-polish-price")?.value) || 0;
  const tipAmount = 0;

  const items = [];
  document.querySelectorAll("#saw-calc-tbody tr").forEach((tr) => {
    const mat = (tr.querySelector(".saw-mat")?.value || "").trim();
    const blk = (tr.querySelector(".saw-blk")?.value || "").trim();
    const qty = parseFloat(tr.querySelector(".saw-qty")?.value) || 0;
    const len = parseFloat(tr.querySelector(".saw-len")?.value) || 0;
    const wid = parseFloat(tr.querySelector(".saw-wid")?.value) || 0;
    if (qty > 0 && len > 0 && wid > 0) {
      items.push({
        block_no: blk,
        material_name: mat || "رخام",
        qty,
        length: len,
        width: wid,
        polish_price: polPriceM2
      });
    }
  });

  return {
    supplier_name: (document.getElementById("saw-supplier-name")?.value || "").trim(),
    invoice_no: (document.getElementById("saw-inv-no")?.value || "").trim(),
    invoice_date: document.getElementById("saw-inv-date")?.value || todayISO(),
    length_add_cm: addLenCm,
    width_add_cm: addWidCm,
    cubic_factor: factor,
    sawing_price_m3: sawPriceM3,
    polishing_price_m2: polPriceM2,
    tip_amount: tipAmount,
    mode,
    notes: (document.getElementById("saw-extra-notes")?.value || "").trim(),
    items
  };
}

function recalcSawingPolishingModal() {
  const addL = (parseFloat(document.getElementById("saw-add-len")?.value) || 0) / 100;
  const addW = (parseFloat(document.getElementById("saw-add-wid")?.value) || 0) / 100;
  const factor = parseFloat(document.getElementById("saw-cubic-factor")?.value) || 0.033;
  const sawRate = parseFloat(document.getElementById("saw-price-m3")?.value) || 1350;
  const polRate = parseFloat(document.getElementById("saw-polish-price")?.value) || 0;
  const tip = 0;

  let totPolArea = 0;
  let totPolAmt = 0;
  let totSawArea = 0;
  let totSawM3 = 0;
  let totSawAmt = 0;

  document.querySelectorAll("#saw-calc-tbody tr").forEach((tr) => {
    const qty = parseFloat(tr.querySelector(".saw-qty")?.value) || 0;
    const lM = _normalizeSawDimMeters(tr.querySelector(".saw-len")?.value);
    const wM = _normalizeSawDimMeters(tr.querySelector(".saw-wid")?.value);

    const polArea = (qty > 0 && lM > 0 && wM > 0) ? Number((qty * lM * wM).toFixed(4)) : 0;
    const polTot = Number((polArea * polRate).toFixed(2));
    const sawArea = (qty > 0 && lM > 0 && wM > 0) ? Number((qty * (lM + addL) * (wM + addW)).toFixed(4)) : 0;
    const sawM3 = Number((sawArea * factor).toFixed(4));
    const sawTot = Number((sawM3 * sawRate).toFixed(2));

    totPolArea += polArea;
    totPolAmt += polTot;
    totSawArea += sawArea;
    totSawM3 += sawM3;
    totSawAmt += sawTot;

    const setCell = (sel, txt) => {
      const el = tr.querySelector(sel);
      if (el) el.textContent = txt;
    };
    setCell(".saw-out-pol-area", polArea.toFixed(3));
    setCell(".saw-out-pol-tot", fmtMoney(polTot));
    setCell(".saw-out-saw-area", sawArea.toFixed(3));
    setCell(".saw-out-saw-m3", sawM3.toFixed(4));
    setCell(".saw-out-saw-tot", fmtMoney(sawTot));
  });

  const polWithTip = totPolAmt + tip;
  const grand = polWithTip + totSawAmt;
  const setKpi = (id, v) => {
    const el = document.getElementById(id);
    if (el) el.textContent = v;
  };
  setKpi("saw-kpi-pol-area", `${totPolArea.toFixed(3)} م²`);
  setKpi("saw-kpi-pol-total", `${fmtMoney(polWithTip)} ج.م`);
  setKpi("saw-kpi-saw-m3", `${totSawArea.toFixed(3)} م² • ${totSawM3.toFixed(4)} م³`);
  setKpi("saw-kpi-saw-total", `${fmtMoney(totSawAmt)} ج.م`);
  setKpi("saw-kpi-grand-total", `${fmtMoney(grand)} ج.م`);
}

async function saveSawingPolishingModal(mode = "both") {
  const payload = collectSawingPolishingPayload(mode);
  if (!payload.supplier_name) {
    showToast("يرجى تحديد اسم المورد أولاً", "warning");
    return;
  }
  if (!payload.invoice_no) {
    showToast("يرجى إدخال رقم البيان / الفاتورة (مثال: بيان 00389)", "warning");
    return;
  }
  if (!payload.items.length) {
    showToast("يرجى إدخال مقاسات بلوك واحد على الأقل", "warning");
    return;
  }

  const btn = document.getElementById("btn-save-saw-both");
  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/invoices/sawing-polishing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "تعذر حفظ فاتورة النشر واللمعة");

    closeModals();
    const names = (data.created || []).map((c) => `${c.invoice_no} (${fmtMoney(c.total)} ج)`).join(" + ");
    showToast(`تم الحفظ في حساب ${payload.supplier_name}: ${names}`, "success", 5000);
    await loadDashboard();
    await loadClients();
    await loadInvoicesArchive();
  } catch (err) {
    showToast(err.message || "حدث خطأ أثناء الحفظ", "error", 4500);
  } finally {
    if (btn) btn.disabled = false;
  }
}
