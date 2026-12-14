const bodyData = document.body.dataset;
const CURRENCY = bodyData.currency || "$";

const themeToggleBtn = document.getElementById("theme-toggle-btn");

function applyTheme(theme) {
  const isDark = theme === "dark";
  document.documentElement.setAttribute("data-theme", isDark ? "dark" : "light");
  if (themeToggleBtn) {
    themeToggleBtn.textContent = isDark ? "☀️ 亮色" : "🌙 深色";
  }
}

applyTheme(localStorage.getItem("ft_theme") || "light");
if (themeToggleBtn) {
  themeToggleBtn.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    localStorage.setItem("ft_theme", next);
    applyTheme(next);
  });
}

const landingView = document.getElementById("landing-view");
const appView = document.getElementById("app-view");
const loginModal = document.getElementById("login-modal");
const openLoginBtn = document.getElementById("open-login-btn");
const heroLoginBtn = document.getElementById("hero-login-btn");
const closeLoginBtn = document.getElementById("close-login-btn");
const logoutBtn = document.getElementById("logout-btn");
const userGreeting = document.getElementById("user-greeting");

const loginForm = document.getElementById("login-form");
const loginError = document.getElementById("login-error");

const quotaPeriodLabel = document.getElementById("quota-period-label");
const quotaRemainingEl = document.getElementById("quota-remaining");
const quotaUsedEl = document.getElementById("quota-used");
const quotaLimitEl = document.getElementById("quota-limit");
const quotaTypeBadge = document.getElementById("quota-type-badge");
const quotaBarFill = document.getElementById("quota-bar-fill");

const dropZone = document.getElementById("drop-zone");
const fileInput = document.getElementById("file-input");
const dropZoneTitle = document.getElementById("drop-zone-title");
const dropZoneSub = document.getElementById("drop-zone-sub");
const imageCheckbox = document.getElementById("translate_images");
const imageCheckboxHint = document.getElementById("image-checkbox-hint");

const translateForm = document.getElementById("translate-form");
const submitBtn = document.getElementById("submit-btn");
const submitSpinner = document.getElementById("submit-spinner");
const submitLabel = document.getElementById("submit-label");
const statusChip = document.getElementById("status-chip");
const statusLog = document.getElementById("status-log");
const resultBox = document.getElementById("result-box");
const resultUsageText = document.getElementById("result-usage-text");
const downloadLink = document.getElementById("download-link");
const errorBox = document.getElementById("error-box");

const historyTbody = document.getElementById("history-tbody");
const refreshHistoryBtn = document.getElementById("refresh-history-btn");

let pollingTimer = null;

function fmtMoney(val) {
  const num = Number(val || 0);
  return `${CURRENCY}${num.toFixed(4)}`;
}

function fmtTime(isoStr) {
  if (!isoStr) return "-";
  return new Date(isoStr).toLocaleString("zh-TW", { hour12: false });
}

function updateQuotaUI(quota) {
  if (!quota) return;
  const isTotal = quota.quota_type === "total";
  quotaTypeBadge.textContent = isTotal ? "總額度制" : "每月額度制";
  quotaPeriodLabel.textContent = isTotal
    ? "當前總剩餘額度"
    : `當月剩餘額度 (${quota.period_key})`;

  quotaRemainingEl.textContent = fmtMoney(quota.remaining_amount);
  quotaUsedEl.textContent = fmtMoney(quota.used_amount);
  quotaLimitEl.textContent = fmtMoney(quota.quota_limit);

  const limit = Number(quota.quota_limit || 0);
  const used = Number(quota.used_amount || 0);
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 100;
  quotaBarFill.style.width = `${pct.toFixed(1)}%`;
}

function setLoggedInState(data) {
  landingView.classList.add("hidden");
  appView.classList.remove("hidden");
  loginModal.classList.add("hidden");
  openLoginBtn.classList.add("hidden");
  logoutBtn.classList.remove("hidden");
  userGreeting.textContent = `已登入：${data.user.display_name} (${data.user.username})`;
  userGreeting.classList.remove("hidden");
  updateQuotaUI(data.quota);
  loadHistory();
}

function setLoggedOutState() {
  landingView.classList.remove("hidden");
  appView.classList.add("hidden");
  openLoginBtn.classList.remove("hidden");
  logoutBtn.classList.add("hidden");
  userGreeting.classList.add("hidden");
}

async function checkSession() {
  const res = await fetch("/api/me");
  const data = await res.json();
  if (data.authenticated) {
    setLoggedInState(data);
  } else {
    setLoggedOutState();
  }
}

async function loadHistory() {
  try {
    const res = await fetch("/api/my-history");
    if (!res.ok) return;
    const data = await res.json();
    const items = data.items || [];
    if (!items.length) {
      historyTbody.innerHTML = '<tr><td colspan="6" class="muted">尚無翻譯紀錄</td></tr>';
      return;
    }
    historyTbody.innerHTML = items
      .map((item) => {
        const ok = item.status === "Succeeded";
        const badge = ok
          ? '<span class="badge badge-ok">成功</span>'
          : '<span class="badge badge-err">失敗</span>';
        return `
          <tr>
            <td class="mono">${fmtTime(item.created_at)}</td>
            <td>${escapeHtml(item.filename)}</td>
            <td class="mono">${escapeHtml(item.source_language)} → ${escapeHtml(item.target_language)}</td>
            <td class="mono">${Number(item.characters_charged || 0).toLocaleString()}</td>
            <td class="mono">${fmtMoney(item.estimated_cost)}</td>
            <td>${badge}</td>
          </tr>
        `;
      })
      .join("");
  } catch (err) {
    console.error(err);
  }
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function updateSelectedFileUI() {
  const file = fileInput.files[0];
  if (!file) {
    dropZoneTitle.textContent = "點擊選擇檔案，或將文件拖曳到此處";
    dropZoneSub.textContent = "支援 .docx, .xlsx, .pptx, .pdf, .html, .txt 等格式";
    imageCheckbox.disabled = true;
    imageCheckbox.checked = false;
    imageCheckboxHint.textContent = "僅支援 .docx 文件；啟用時將呼叫多服務預覽版 API。";
    return;
  }

  const sizeMb = (file.size / (1024 * 1024)).toFixed(2);
  dropZoneTitle.textContent = `已選擇：${file.name}`;
  dropZoneSub.textContent = `檔案大小：${sizeMb} MB`;

  const isDocx = file.name.toLowerCase().endsWith(".docx");
  imageCheckbox.disabled = !isDocx;
  if (!isDocx) imageCheckbox.checked = false;
  imageCheckboxHint.textContent = isDocx
    ? "可啟用 Word 圖片文字翻譯（需多服務 Azure AI 資源）。"
    : "僅支援 .docx 文件；目前檔案類型無法啟用。";
}

function setWorking(working) {
  submitBtn.disabled = working;
  submitSpinner.classList.toggle("hidden", !working);
  submitLabel.textContent = working ? "翻譯處理中..." : "開始非同步翻譯";
  if (working) {
    statusChip.textContent = "執行中";
    statusChip.className = "badge badge-warn";
  }
}

async function pollTask(taskId) {
  try {
    const res = await fetch(`/status/${taskId}`);
    const data = await res.json();
    if (!res.ok || data.error) {
      clearInterval(pollingTimer);
      setWorking(false);
      statusChip.textContent = "錯誤";
      statusChip.className = "badge badge-err";
      errorBox.textContent = data.error || "查詢任務失敗";
      errorBox.classList.remove("hidden");
      return;
    }

    statusLog.textContent = (data.status_log || []).join("\n") || "等待背景執行...";
    statusLog.scrollTop = statusLog.scrollHeight;

    if (data.status === "Succeeded") {
      clearInterval(pollingTimer);
      setWorking(false);
      statusChip.textContent = "完成";
      statusChip.className = "badge badge-ok";
      const chars = Number(data.characters_charged || 0).toLocaleString();
      const cost = fmtMoney(data.estimated_cost);
      resultUsageText.textContent = `計費字元：${chars} 字元 · 本次扣款：${cost}`;
      downloadLink.href = `/download/${taskId}`;
      resultBox.classList.remove("hidden");
      if (data.quota) updateQuotaUI(data.quota);
      loadHistory();
    } else if (data.status === "Failed") {
      clearInterval(pollingTimer);
      setWorking(false);
      statusChip.textContent = "失敗";
      statusChip.className = "badge badge-err";
      errorBox.textContent = "翻譯任務失敗，請查看下方處理日誌。";
      errorBox.classList.remove("hidden");
      loadHistory();
    }
  } catch (err) {
    clearInterval(pollingTimer);
    setWorking(false);
    errorBox.textContent = `查詢狀態失敗：${err.message}`;
    errorBox.classList.remove("hidden");
  }
}

// Event Listeners
openLoginBtn.addEventListener("click", () => loginModal.classList.remove("hidden"));
heroLoginBtn.addEventListener("click", () => loginModal.classList.remove("hidden"));
closeLoginBtn.addEventListener("click", () => loginModal.classList.add("hidden"));

loginForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  loginError.classList.add("hidden");
  const username = document.getElementById("login-username").value.trim();
  const password = document.getElementById("login-password").value;

  const res = await fetch("/api/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const data = await res.json();
  if (!res.ok) {
    loginError.textContent = data.error || "登入失敗";
    loginError.classList.remove("hidden");
    return;
  }
  setLoggedInState(data);
});

logoutBtn.addEventListener("click", async () => {
  await fetch("/api/logout", { method: "POST" });
  setLoggedOutState();
});

dropZone.addEventListener("click", () => fileInput.click());
dropZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropZone.classList.add("dragover");
});
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("dragover");
  if (e.dataTransfer.files.length) {
    fileInput.files = e.dataTransfer.files;
    updateSelectedFileUI();
  }
});
fileInput.addEventListener("change", updateSelectedFileUI);
refreshHistoryBtn.addEventListener("click", loadHistory);

translateForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  clearInterval(pollingTimer);
  resultBox.classList.add("hidden");
  errorBox.classList.add("hidden");
  statusLog.textContent = "正在上傳檔案並建立隔離任務...";
  setWorking(true);

  const formData = new FormData(translateForm);
  try {
    const res = await fetch("/translate", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "建立任務失敗");
    }
    pollingTimer = setInterval(() => pollTask(data.task_id), 3000);
    pollTask(data.task_id);
  } catch (err) {
    setWorking(false);
    statusChip.textContent = "失敗";
    statusChip.className = "badge badge-err";
    errorBox.textContent = err.message;
    errorBox.classList.remove("hidden");
  }
});

checkSession();
