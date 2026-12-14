const ADMIN_PATH = document.body.dataset.adminPath;
const CURRENCY = document.body.dataset.currency || "$";

const loginView = document.getElementById("admin-login-view");
const appView = document.getElementById("admin-app-view");
const loginForm = document.getElementById("admin-login-form");
const loginError = document.getElementById("admin-login-error");
const adminInfo = document.getElementById("admin-info");
const adminLogoutBtn = document.getElementById("admin-logout-btn");

const createUserForm = document.getElementById("create-user-form");
const userMsg = document.getElementById("user-msg");
const usersTbody = document.getElementById("users-tbody");
const usageTbody = document.getElementById("usage-tbody");
const loginsTbody = document.getElementById("logins-tbody");
const diagList = document.getElementById("diag-list");
const cleanupMsg = document.getElementById("cleanup-msg");

const editModal = document.getElementById("edit-modal");
const editForm = document.getElementById("edit-user-form");

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtMoney(val) {
  return `${CURRENCY}${Number(val || 0).toFixed(4)}`;
}

function fmtTime(isoStr) {
  return isoStr ? new Date(isoStr).toLocaleString("zh-TW", { hour12: false }) : "-";
}

function showMsg(el, text, isErr = false) {
  el.textContent = text;
  el.className = `alert ${isErr ? "alert-err" : "alert-ok"}`;
}

async function checkAdminSession() {
  const res = await fetch(`/api/${ADMIN_PATH}/me`);
  const data = await res.json();
  if (data.authenticated) {
    loginView.classList.add("hidden");
    appView.classList.remove("hidden");
    adminInfo.textContent = `管理員：${data.username} · 路徑 /${ADMIN_PATH}`;
    loadUsers();
    loadUsageLogs();
    loadLoginLogs();
    loadDiagnostics();
  } else {
    loginView.classList.remove("hidden");
    appView.classList.add("hidden");
  }
}

async function loadUsers() {
  const res = await fetch(`/api/${ADMIN_PATH}/users`);
  if (!res.ok) return;
  const data = await res.json();
  const users = data.users || [];
  if (!users.length) {
    usersTbody.innerHTML = '<tr><td colspan="7" class="muted">尚未建立使用者</td></tr>';
    return;
  }
  usersTbody.innerHTML = users
    .map((u) => {
      const mode = u.quota_type === "total" ? "總額度" : "每月額度";
      const statusBadge = u.is_active
        ? '<span class="badge badge-ok">啟用</span>'
        : '<span class="badge badge-err">停用</span>';
      return `
        <tr>
          <td>
            <div style="font-weight: 600;">${escapeHtml(u.username)}</div>
            <div class="muted">${escapeHtml(u.display_name || "-")}</div>
          </td>
          <td><span class="badge">${mode}</span></td>
          <td class="mono">${fmtMoney(u.used_amount)} / ${fmtMoney(u.quota_limit)}</td>
          <td class="mono">${fmtMoney(u.remaining_amount)}</td>
          <td class="mono">${u.success_count} 次 · ${Number(u.total_characters || 0).toLocaleString()} 字元</td>
          <td>${statusBadge}</td>
          <td>
            <div style="display: flex; gap: 6px;">
              <button class="btn btn-secondary btn-sm" onclick='openEditModal(${JSON.stringify(u)})'>編輯</button>
              <button class="btn btn-danger btn-sm" onclick="deleteUser(${u.id}, '${escapeHtml(u.username)}')">刪除</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

window.openEditModal = function (u) {
  document.getElementById("edit-user-id").value = u.id;
  document.getElementById("edit-username-label").textContent = u.username;
  document.getElementById("edit-display").value = u.display_name || "";
  document.getElementById("edit-quota-type").value = u.quota_type || "monthly";
  document.getElementById("edit-quota-limit").value = u.quota_limit;
  document.getElementById("edit-password").value = "";
  document.getElementById("edit-active").value = u.is_active ? "1" : "0";
  editModal.classList.remove("hidden");
};

window.deleteUser = async function (userId, username) {
  if (!confirm(`確定要刪除使用者「${username}」嗎？`)) return;
  const res = await fetch(`/api/${ADMIN_PATH}/users/${userId}`, { method: "DELETE" });
  if (res.ok) {
    showMsg(userMsg, `已刪除使用者 ${username}`);
    loadUsers();
  }
};

async function loadUsageLogs() {
  const filterUser = document.getElementById("usage-filter-user").value.trim();
  const q = filterUser ? `?username=${encodeURIComponent(filterUser)}` : "";
  const res = await fetch(`/api/${ADMIN_PATH}/usage-logs${q}`);
  if (!res.ok) return;
  const data = await res.json();
  const logs = data.logs || [];
  if (!logs.length) {
    usageTbody.innerHTML = '<tr><td colspan="8" class="muted">尚無翻譯紀錄</td></tr>';
    return;
  }
  usageTbody.innerHTML = logs
    .map((l) => {
      const ok = l.status === "Succeeded";
      const badge = ok
        ? '<span class="badge badge-ok">成功</span>'
        : `<span class="badge badge-err" title="${escapeHtml(l.error_message)}">失敗</span>`;
      const imgTag = l.translate_images ? " · 含圖片" : "";
      return `
        <tr>
          <td class="mono">${fmtTime(l.created_at)}</td>
          <td>${escapeHtml(l.username)}</td>
          <td>${escapeHtml(l.filename)}</td>
          <td class="mono">${escapeHtml(l.source_language)} → ${escapeHtml(l.target_language)}${imgTag}</td>
          <td class="mono">${Number(l.characters_charged || 0).toLocaleString()}</td>
          <td class="mono">${fmtMoney(l.estimated_cost)}</td>
          <td class="mono">${escapeHtml(l.ip_address)}</td>
          <td>${badge}</td>
        </tr>
      `;
    })
    .join("");
}

async function loadLoginLogs() {
  const res = await fetch(`/api/${ADMIN_PATH}/login-logs`);
  if (!res.ok) return;
  const data = await res.json();
  const logs = data.logs || [];
  if (!logs.length) {
    loginsTbody.innerHTML = '<tr><td colspan="6" class="muted">尚無登入紀錄</td></tr>';
    return;
  }
  loginsTbody.innerHTML = logs
    .map((l) => {
      const badge = l.success
        ? '<span class="badge badge-ok">成功</span>'
        : '<span class="badge badge-err">失敗</span>';
      return `
        <tr>
          <td class="mono">${fmtTime(l.created_at)}</td>
          <td>${escapeHtml(l.username)}</td>
          <td class="mono">${escapeHtml(l.ip_address)}</td>
          <td>${badge}</td>
          <td>${escapeHtml(l.reason)}</td>
          <td class="muted" style="max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(l.user_agent)}</td>
        </tr>
      `;
    })
    .join("");
}

async function loadDiagnostics() {
  const res = await fetch(`/api/${ADMIN_PATH}/diagnostics`);
  if (!res.ok) return;
  const data = await res.json();
  diagList.innerHTML = (data.checks || [])
    .map((c) => {
      const cls = c.status === "ok" ? "badge-ok" : c.status === "warning" ? "badge-warn" : "badge-err";
      return `
        <div class="feature-tile">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
            <strong class="mono">${escapeHtml(c.name)}</strong>
            <span class="badge ${cls}">${escapeHtml(c.status.toUpperCase())}</span>
          </div>
          <p>${escapeHtml(c.detail)}</p>
        </div>
      `;
    })
    .join("");
}

// Tabs
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.remove("hidden");
  });
});

loginForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  loginError.classList.add("hidden");
  const username = document.getElementById("adm-username").value.trim();
  const password = document.getElementById("adm-password").value;
  const res = await fetch(`/api/${ADMIN_PATH}/login`, {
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
  checkAdminSession();
});

adminLogoutBtn.addEventListener("click", async () => {
  await fetch(`/api/${ADMIN_PATH}/logout`, { method: "POST" });
  checkAdminSession();
});

createUserForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    username: document.getElementById("new-username").value.trim(),
    display_name: document.getElementById("new-display").value.trim(),
    password: document.getElementById("new-password").value,
    quota_type: document.getElementById("new-quota-type").value,
    quota_limit: document.getElementById("new-quota-limit").value,
  };
  const res = await fetch(`/api/${ADMIN_PATH}/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) {
    showMsg(userMsg, data.error || "建立失敗", true);
    return;
  }
  showMsg(userMsg, `已建立使用者 ${data.user.username}`);
  createUserForm.reset();
  loadUsers();
});

document.getElementById("close-edit-btn").addEventListener("click", () => editModal.classList.add("hidden"));

editForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const userId = document.getElementById("edit-user-id").value;
  const payload = {
    display_name: document.getElementById("edit-display").value.trim(),
    quota_type: document.getElementById("edit-quota-type").value,
    quota_limit: document.getElementById("edit-quota-limit").value,
    is_active: document.getElementById("edit-active").value === "1",
  };
  const pw = document.getElementById("edit-password").value;
  if (pw) payload.password = pw;

  const res = await fetch(`/api/${ADMIN_PATH}/users/${userId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) {
    alert(data.error || "更新失敗");
    return;
  }
  editModal.classList.add("hidden");
  showMsg(userMsg, "已更新使用者設定");
  loadUsers();
});

document.getElementById("refresh-users-btn").addEventListener("click", loadUsers);
document.getElementById("refresh-usage-btn").addEventListener("click", loadUsageLogs);
document.getElementById("refresh-logins-btn").addEventListener("click", loadLoginLogs);
document.getElementById("run-diag-btn").addEventListener("click", loadDiagnostics);

document.getElementById("cleanup-btn").addEventListener("click", async () => {
  const res = await fetch(`/api/${ADMIN_PATH}/maintenance/cleanup`, { method: "POST" });
  const data = await res.json();
  showMsg(
    cleanupMsg,
    `清理完成：刪除翻譯紀錄 ${data.deleted_usage_logs} 筆、登入紀錄 ${data.deleted_login_logs} 筆、暫存檔 ${data.removed_download_files} 個。`
  );
});

checkAdminSession();
