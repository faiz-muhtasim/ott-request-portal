import { getJSON, postJSON } from "../api.js";
import { ensureCsrfCookie, getCurrentUser, logoutAndRedirect } from "../auth.js";

const API_PENDING = "/api/accounts/admin/registrations/pending/";
const API_APPROVED = "/api/accounts/admin/registrations/approved/";
const API_USERS = "/api/accounts/admin/users/";
const API_CONTENT_REQUESTS = "/api/catalog/admin/requests/";

const adminContent = document.getElementById("admin-content");
const adminIdentity = document.getElementById("admin-identity");
const statusBanner = document.getElementById("status-banner");
const refreshBtn = document.getElementById("refresh-btn");
const logoutBtn = document.getElementById("logout-btn");

const pendingCount = document.getElementById("pending-count");
const approvedCount = document.getElementById("approved-count");
const usersCount = document.getElementById("users-count");
const contentCount = document.getElementById("content-count");

const statPending = document.getElementById("stat-pending");
const statApproved = document.getElementById("stat-approved");
const statUsers = document.getElementById("stat-users");
const statContent = document.getElementById("stat-content");

const pendingContainer = document.getElementById("pending-container");
const approvedContainer = document.getElementById("approved-container");
const usersContainer = document.getElementById("users-container");
const contentContainer = document.getElementById("content-container");

const contentFilterForm = document.getElementById("content-filter-form");
const contentSearchInput = document.getElementById("content-search-input");
const contentTypeFilter = document.getElementById("content-type-filter");
const contentAvailabilityFilter = document.getElementById("content-availability-filter");

const requestersDialog = document.getElementById("requesters-dialog");
const requestersDialogTitle = document.getElementById("requesters-dialog-title");
const requestersDialogBody = document.getElementById("requesters-dialog-body");
const requestersCloseBtn = document.getElementById("requesters-close-btn");

const rejectDialog = document.getElementById("reject-dialog");
const rejectForm = document.getElementById("reject-form");
const rejectTargetText = document.getElementById("reject-target-text");
const rejectionReasonInput = document.getElementById("rejection-reason");
const rejectCancelBtn = document.getElementById("reject-cancel-btn");

let currentAdmin = null;
let rejectTarget = null;

function setBanner(message, type = "info") {
  if (!message) {
    statusBanner.hidden = true;
    statusBanner.textContent = "";
    statusBanner.className = "alert";
    return;
  }
  statusBanner.textContent = message;
  statusBanner.className = `alert alert-${type}`;
  statusBanner.hidden = false;
}

function formatDate(isoString) {
  if (!isoString) return "Never";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleString();
}

function createBadge(text, variant) {
  const span = document.createElement("span");
  span.className = `badge badge-${variant}`;
  span.textContent = text;
  return span;
}

function createCell(content) {
  const td = document.createElement("td");
  if (content instanceof Node) {
    td.appendChild(content);
  } else {
    td.textContent = content ?? "";
  }
  return td;
}

function createTable(headers, rows) {
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const label of headers) {
    const th = document.createElement("th");
    th.textContent = label;
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (const cells of rows) {
    const tr = document.createElement("tr");
    for (const cell of cells) {
      tr.appendChild(createCell(cell));
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  return table;
}

function renderEmpty(container, message) {
  container.replaceChildren();
  const p = document.createElement("p");
  p.className = "empty-state";
  p.textContent = message;
  container.appendChild(p);
}

function renderPending(items) {
  pendingCount.textContent = String(items.length);
  if (statPending) statPending.textContent = String(items.length);
  if (items.length === 0) {
    renderEmpty(pendingContainer, "No registration requests are awaiting approval.");
    return;
  }

  const rows = items.map((item) => {
    const actions = document.createElement("div");
    actions.className = "row-actions";

    const approveBtn = document.createElement("button");
    approveBtn.type = "button";
    approveBtn.className = "btn btn-success";
    approveBtn.textContent = "Approve";
    approveBtn.addEventListener("click", () => handleApprove(item, approveBtn));

    const rejectBtn = document.createElement("button");
    rejectBtn.type = "button";
    rejectBtn.className = "btn btn-danger";
    rejectBtn.textContent = "Reject";
    rejectBtn.addEventListener("click", () => openRejectDialog(item));

    actions.append(approveBtn, rejectBtn);

    return [
      item.full_name,
      item.email,
      formatDate(item.submitted_at),
      createBadge(
        item.email_verified_at ? "Verified" : "Unverified",
        item.email_verified_at ? "success" : "danger"
      ),
      actions,
    ];
  });

  pendingContainer.replaceChildren(
    createTable(["Full Name", "Email", "Submitted", "Email Status", "Actions"], rows)
  );
}

function renderApproved(items) {
  approvedCount.textContent = String(items.length);
  if (statApproved) statApproved.textContent = String(items.length);
  if (items.length === 0) {
    renderEmpty(approvedContainer, "No approved registrations yet.");
    return;
  }

  const rows = items.map((item) => [
    item.full_name,
    item.email,
    formatDate(item.reviewed_at),
    item.reviewed_by_email || "—",
    createBadge(
      item.user_is_active ? "Active" : "Inactive",
      item.user_is_active ? "success" : "danger"
    ),
  ]);

  approvedContainer.replaceChildren(
    createTable(
      ["Full Name", "Email", "Approved At", "Approved By", "Account Status"],
      rows
    )
  );
}

function renderUsers(items) {
  usersCount.textContent = String(items.length);
  if (statUsers) statUsers.textContent = String(items.length);
  if (items.length === 0) {
    renderEmpty(usersContainer, "No registered users found.");
    return;
  }

  const rows = items.map((user) => {
    const statusWrap = document.createElement("div");
    statusWrap.className = "row-actions";
    statusWrap.appendChild(
      createBadge(user.is_active ? "Active" : "Deactivated", user.is_active ? "success" : "danger")
    );
    if (user.is_superuser) {
      statusWrap.appendChild(createBadge("Superuser", "info"));
    }

    const actions = document.createElement("div");
    actions.className = "row-actions";

    if (user.is_active) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-danger";
      btn.textContent = "Deactivate";
      if (currentAdmin && user.id === currentAdmin.id) {
        btn.disabled = true;
        btn.title = "You cannot deactivate your own account.";
      } else {
        btn.addEventListener("click", () => handleDeactivate(user, btn));
      }
      actions.appendChild(btn);
    } else if (!user.is_superuser) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-success";
      btn.textContent = "Reactivate";
      btn.addEventListener("click", () => handleReactivate(user, btn));
      actions.appendChild(btn);
    } else {
      actions.textContent = "—";
    }

    return [
      String(user.id),
      user.full_name,
      user.email,
      formatDate(user.date_joined),
      formatDate(user.last_login),
      statusWrap,
      actions,
    ];
  });

  usersContainer.replaceChildren(
    createTable(
      ["ID", "Full Name", "Email", "Date Joined", "Last Login", "Status", "Actions"],
      rows
    )
  );
}

async function handleApprove(item, button) {
  button.disabled = true;
  button.textContent = "Approving...";
  setBanner("");

  await ensureCsrfCookie();
  const result = await postJSON(
    `/api/accounts/admin/registrations/${encodeURIComponent(item.id)}/approve/`,
    {}
  );

  if (result.ok) {
    setBanner(result.data.detail || `Approved ${item.email}.`, "success");
    await loadAllData();
    return;
  }

  button.disabled = false;
  button.textContent = "Approve";
  setBanner(result.data.detail || "Could not approve registration.", "error");
}

function openRejectDialog(item) {
  rejectTarget = item;
  rejectTargetText.textContent = `Reject ${item.full_name} (${item.email})?`;
  rejectionReasonInput.value = "";
  rejectDialog.showModal();
}

async function handleDeactivate(user, button) {
  const confirmed = window.confirm(
    `Deactivate account for ${user.full_name} (${user.email})? They will no longer be able to log in.`
  );
  if (!confirmed) return;

  button.disabled = true;
  button.textContent = "Deactivating...";
  setBanner("");

  await ensureCsrfCookie();
  const result = await postJSON(
    `/api/accounts/admin/users/${encodeURIComponent(user.id)}/deactivate/`,
    {}
  );

  if (result.ok) {
    setBanner(result.data.detail || `Deactivated ${user.email}.`, "success");
    await loadAllData();
    return;
  }

  button.disabled = false;
  button.textContent = "Deactivate";
  setBanner(result.data.detail || "Could not deactivate user.", "error");
}

async function handleReactivate(user, button) {
  button.disabled = true;
  button.textContent = "Reactivating...";
  setBanner("");

  await ensureCsrfCookie();
  const result = await postJSON(
    `/api/accounts/admin/users/${encodeURIComponent(user.id)}/reactivate/`,
    {}
  );

  if (result.ok) {
    setBanner(result.data.detail || `Reactivated ${user.email}.`, "success");
    await loadAllData();
    return;
  }

  button.disabled = false;
  button.textContent = "Reactivate";
  setBanner(result.data.detail || "Could not reactivate user.", "error");
}

function openRequestersDialog(item) {
  requestersDialogTitle.textContent = `Requesters for "${item.title}"`;
  requestersDialogBody.replaceChildren();

  if (!Array.isArray(item.requesters) || item.requesters.length === 0) {
    renderEmpty(requestersDialogBody, "No active requesters for this title.");
  } else {
    const rows = item.requesters.map((req) => [
      req.full_name,
      req.email,
      req.status,
      formatDate(req.requested_at),
    ]);
    requestersDialogBody.appendChild(
      createTable(["Name", "Email", "Status", "Requested"], rows)
    );
  }
  requestersDialog.showModal();
}

function renderContentRequests(items) {
  contentCount.textContent = String(items.length);
  if (statContent) statContent.textContent = String(items.length);

  if (items.length === 0) {
    renderEmpty(contentContainer, "No matching content requests found.");
    return;
  }

  const rows = items.map((item) => {
    const isAvailable = item.availability_status === "AVAILABLE";
    const reqBtn = document.createElement("button");
    reqBtn.type = "button";
    reqBtn.className = "btn btn-secondary";
    reqBtn.textContent = `${item.request_count} user(s)`;
    reqBtn.addEventListener("click", () => openRequestersDialog(item));

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = isAvailable ? "btn btn-danger" : "btn btn-success";
    toggleBtn.textContent = isAvailable ? "Mark Unavailable" : "Mark Available";
    toggleBtn.addEventListener("click", () =>
      handleToggleAvailability(
        item,
        isAvailable ? "UNAVAILABLE" : "AVAILABLE",
        toggleBtn
      )
    );

    return [
      item.title + (item.release_year ? ` (${item.release_year})` : ""),
      item.media_type === "tv" ? "TV Series" : "Movie",
      reqBtn,
      createBadge(
        isAvailable ? "Available" : "Unavailable",
        isAvailable ? "success" : "danger"
      ),
      toggleBtn,
    ];
  });

  contentContainer.replaceChildren(
    createTable(
      ["Title", "Type", "Requests", "Availability", "Action"],
      rows
    )
  );
}

async function handleToggleAvailability(item, newStatus, button) {
  button.disabled = true;
  button.textContent = "Updating...";
  setBanner("");

  await ensureCsrfCookie();
  const result = await postJSON(
    `/api/catalog/admin/content/${encodeURIComponent(item.id)}/availability/`,
    { availability_status: newStatus }
  );

  if (result.ok) {
    setBanner(result.data.detail || `Updated "${item.title}".`, "success");
    await loadContentRequests();
    return;
  }

  button.disabled = false;
  button.textContent = newStatus === "AVAILABLE" ? "Mark Available" : "Mark Unavailable";
  setBanner(result.data.detail || "Could not update availability.", "error");
}

async function loadContentRequests() {
  const params = new URLSearchParams();
  const q = contentSearchInput.value.trim();
  if (q) params.set("q", q);
  if (contentTypeFilter.value) params.set("media_type", contentTypeFilter.value);
  if (contentAvailabilityFilter.value) {
    params.set("availability", contentAvailabilityFilter.value);
  }
  const qs = params.toString();
  const res = await getJSON(qs ? `${API_CONTENT_REQUESTS}?${qs}` : API_CONTENT_REQUESTS);
  if (res.ok) {
    renderContentRequests(res.data);
  }
}

async function loadAllData() {
  refreshBtn.disabled = true;
  const [pendingRes, approvedRes, usersRes] = await Promise.all([
    getJSON(API_PENDING),
    getJSON(API_APPROVED),
    getJSON(API_USERS),
  ]);
  await loadContentRequests();
  refreshBtn.disabled = false;

  if (pendingRes.status === 401 || approvedRes.status === 401 || usersRes.status === 401) {
    window.location.href = "login.html";
    return;
  }
  if (pendingRes.status === 403 || approvedRes.status === 403 || usersRes.status === 403) {
    window.location.href = "welcome.html";
    return;
  }

  if (pendingRes.ok) renderPending(pendingRes.data);
  if (approvedRes.ok) renderApproved(approvedRes.data);
  if (usersRes.ok) renderUsers(usersRes.data);

  if (!pendingRes.ok || !approvedRes.ok || !usersRes.ok) {
    setBanner("Some dashboard sections failed to load. Please refresh.", "error");
  }
}

rejectCancelBtn.addEventListener("click", () => {
  rejectTarget = null;
  rejectDialog.close();
});

rejectForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!rejectTarget) return;

  const target = rejectTarget;
  const reason = rejectionReasonInput.value.trim();
  rejectDialog.close();
  rejectTarget = null;

  await ensureCsrfCookie();
  const result = await postJSON(
    `/api/accounts/admin/registrations/${encodeURIComponent(target.id)}/reject/`,
    { rejection_reason: reason }
  );

  if (result.ok) {
    setBanner(result.data.detail || `Rejected ${target.email}.`, "success");
    await loadAllData();
  } else {
    setBanner(result.data.detail || "Could not reject registration.", "error");
  }
});

contentFilterForm.addEventListener("submit", (event) => {
  event.preventDefault();
  loadContentRequests();
});

requestersCloseBtn.addEventListener("click", () => {
  requestersDialog.close();
});

refreshBtn.addEventListener("click", () => {
  setBanner("");
  loadAllData();
});

logoutBtn.addEventListener("click", async () => {
  logoutBtn.disabled = true;
  logoutBtn.textContent = "Logging out...";
  await logoutAndRedirect("login.html");
});

async function init() {
  await ensureCsrfCookie();
  const user = await getCurrentUser();
  if (!user) {
    window.location.href = "login.html";
    return;
  }
  if (!user.is_superuser) {
    window.location.href = "welcome.html";
    return;
  }
  currentAdmin = user;
  adminIdentity.textContent = `${user.full_name} (${user.email})`;
  adminContent.hidden = false;
  await loadAllData();
}

init();
