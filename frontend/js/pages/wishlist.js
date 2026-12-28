import { getJSON, postJSON } from "../api.js";
import { ensureCsrfCookie, getCurrentUser, logoutAndRedirect } from "../auth.js";

const API_WISHLIST = "/api/catalog/wishlist/";

const wishlistContent = document.getElementById("wishlist-content");
const userIdentity = document.getElementById("user-identity");
const adminNavLink = document.getElementById("admin-nav-link");
const logoutBtn = document.getElementById("logout-btn");

const statusBanner = document.getElementById("status-banner");
const wishlistGrid = document.getElementById("wishlist-grid");
const emptyState = document.getElementById("empty-state");
const emptyTitle = document.getElementById("empty-title");
const emptySubtitle = document.getElementById("empty-subtitle");
const filterTabs = Array.from(document.querySelectorAll(".filter-tab"));

let currentStatusFilter = "";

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
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleDateString();
}

function buildPoster(content) {
  const frame = document.createElement("div");
  frame.className = "poster-frame";

  if (content.poster_url) {
    const img = document.createElement("img");
    img.src = content.poster_url;
    img.alt = `${content.title} poster`;
    img.loading = "lazy";
    img.addEventListener("error", () => {
      const fallback = document.createElement("div");
      fallback.className = "poster-placeholder";
      fallback.textContent = "No Poster Available";
      img.replaceWith(fallback);
    });
    frame.appendChild(img);
  } else {
    const fallback = document.createElement("div");
    fallback.className = "poster-placeholder";
    fallback.textContent = "No Poster Available";
    frame.appendChild(fallback);
  }

  return frame;
}

function buildWishlistCard(entry) {
  const content = entry.content;
  const card = document.createElement("article");
  card.className = "media-card";

  card.appendChild(buildPoster(content));

  const body = document.createElement("div");
  body.className = "media-body";

  const badges = document.createElement("div");
  badges.className = "media-badges";

  const typePill = document.createElement("span");
  typePill.className = "type-pill";
  typePill.textContent = content.media_type === "tv" ? "TV Series" : "Movie";
  badges.appendChild(typePill);

  if (content.release_year) {
    const year = document.createElement("span");
    year.textContent = content.release_year;
    badges.appendChild(year);
  }
  body.appendChild(badges);

  const title = document.createElement("h2");
  title.className = "media-title";
  title.textContent = content.title;
  body.appendChild(title);

  const reqDate = document.createElement("p");
  reqDate.className = "request-date";
  reqDate.textContent = `Requested: ${formatDate(entry.requested_at)}`;
  body.appendChild(reqDate);

  const actions = document.createElement("div");
  actions.className = "media-actions";

  const isAvailable = content.availability_status === "AVAILABLE";
  const statusPill = document.createElement("span");
  if (entry.status === "CANCELLED") {
    statusPill.className = "avail-pill avail-pill-cancelled";
    statusPill.textContent = "Request Cancelled";
  } else if (isAvailable) {
    statusPill.className = "avail-pill avail-pill-available";
    statusPill.textContent = "Available on Faiz Flix";
  } else {
    statusPill.className = "avail-pill avail-pill-pending";
    statusPill.textContent = "Pending Upload";
  }
  actions.appendChild(statusPill);

  if (entry.status === "PENDING") {
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-secondary card-btn";
    cancelBtn.textContent = "Cancel Request";
    cancelBtn.addEventListener("click", () => handleCancel(entry, cancelBtn));
    actions.appendChild(cancelBtn);
  }

  body.appendChild(actions);
  card.appendChild(body);
  return card;
}

async function handleCancel(entry, button) {
  const confirmed = window.confirm(
    `Cancel your request for "${entry.content.title}"?`
  );
  if (!confirmed) return;

  button.disabled = true;
  button.textContent = "Cancelling...";
  setBanner("");

  await ensureCsrfCookie();
  const result = await postJSON(
    `/api/catalog/wishlist/${encodeURIComponent(entry.id)}/cancel/`,
    {}
  );

  if (result.status === 401 || result.status === 403) {
    window.location.href = "login.html";
    return;
  }

  if (result.ok) {
    setBanner(`Cancelled request for "${entry.content.title}".`, "success");
    await loadWishlist();
    return;
  }

  button.disabled = false;
  button.textContent = "Cancel Request";
  setBanner(
    (result.data && result.data.detail) || "Could not cancel this request.",
    "error"
  );
}

async function loadWishlist() {
  const url = currentStatusFilter
    ? `${API_WISHLIST}?status=${encodeURIComponent(currentStatusFilter)}`
    : API_WISHLIST;

  const result = await getJSON(url);
  if (result.status === 401 || result.status === 403) {
    window.location.href = "login.html";
    return;
  }

  if (!result.ok) {
    setBanner("Unable to load your wishlist right now.", "error");
    return;
  }

  const items = Array.isArray(result.data) ? result.data : [];
  wishlistGrid.replaceChildren();

  if (items.length === 0) {
    emptyTitle.textContent = currentStatusFilter
      ? `No ${currentStatusFilter.toLowerCase()} requests`
      : "Your wishlist is empty";
    emptySubtitle.textContent =
      "Search the catalog to add unavailable movies, TV series, or anime.";
    emptyState.hidden = false;
    return;
  }

  emptyState.hidden = true;
  const fragment = document.createDocumentFragment();
  for (const entry of items) {
    fragment.appendChild(buildWishlistCard(entry));
  }
  wishlistGrid.appendChild(fragment);
}

for (const tab of filterTabs) {
  tab.addEventListener("click", () => {
    for (const t of filterTabs) t.classList.remove("active");
    tab.classList.add("active");
    currentStatusFilter = tab.dataset.status || "";
    setBanner("");
    loadWishlist();
  });
}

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
  userIdentity.textContent = `${user.full_name} (${user.email})`;
  if (user.is_superuser) {
    adminNavLink.hidden = false;
  }
  wishlistContent.hidden = false;
  await loadWishlist();
}

init();
