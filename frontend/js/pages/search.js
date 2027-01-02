import { getJSON, postJSON } from "../api.js";
import { ensureCsrfCookie, getCurrentUser, logoutAndRedirect } from "../auth.js";

const API_SEARCH = "/api/catalog/search/";
const API_WISHLIST = "/api/catalog/wishlist/";
const API_ADMIN_AVAILABILITY = "/api/catalog/admin/content/availability/";

const searchContent = document.getElementById("search-content");
const searchSubtitle = document.getElementById("search-subtitle");
const userIdentity = document.getElementById("user-identity");
const homeNavLink = document.getElementById("home-nav-link");
const wishlistNavLink = document.getElementById("wishlist-nav-link");
const adminNavLink = document.getElementById("admin-nav-link");
const logoutBtn = document.getElementById("logout-btn");

const searchForm = document.getElementById("search-form");
const queryInput = document.getElementById("search-query");
const typeSelect = document.getElementById("search-type");
const searchBtn = document.getElementById("search-btn");

const statusBanner = document.getElementById("status-banner");
const resultsMeta = document.getElementById("results-meta");
const resultsSummary = document.getElementById("results-summary");
const resultsNote = document.getElementById("results-note");
const resultsGrid = document.getElementById("results-grid");
const emptyState = document.getElementById("empty-state");
const emptyTitle = document.getElementById("empty-title");
const emptySubtitle = document.getElementById("empty-subtitle");

const pagination = document.getElementById("pagination");
const prevPageBtn = document.getElementById("prev-page-btn");
const nextPageBtn = document.getElementById("next-page-btn");
const pageIndicator = document.getElementById("page-indicator");

let state = {
  query: "",
  type: "movie",
  page: 1,
  totalPages: 0,
};
let activeRequestId = 0;
let currentUser = null;

function setBanner(message, type = "error") {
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

function setLoading(isLoading) {
  searchBtn.disabled = isLoading;
  prevPageBtn.disabled = isLoading || state.page <= 1;
  nextPageBtn.disabled = isLoading || state.page >= state.totalPages;
  searchBtn.querySelector(".btn-label").textContent = isLoading
    ? "Searching..."
    : "Search";
  searchBtn.querySelector(".spinner").hidden = !isLoading;
}

function buildPoster(item) {
  const frame = document.createElement("div");
  frame.className = "poster-frame";

  if (item.poster_url) {
    const img = document.createElement("img");
    img.src = item.poster_url;
    img.alt = `${item.title} poster`;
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

  if (typeof item.rating === "number" && item.rating > 0) {
    const ratingChip = document.createElement("span");
    ratingChip.className = "rating-chip";
    ratingChip.textContent = `★ ${item.rating.toFixed(1)}`;
    frame.appendChild(ratingChip);
  }

  return frame;
}

function buildItemPayload(item) {
  return {
    provider: item.source || "tmdb",
    external_id: item.external_id,
    media_type: item.media_type,
    title: item.title,
    overview: item.overview || "",
    release_date: item.release_date || "",
    release_year: item.release_year || "",
    original_language: item.original_language || "",
    poster_path: item.poster_path || null,
    poster_url: item.poster_url || null,
    backdrop_path: item.backdrop_path || null,
    rating: item.rating ?? null,
    genres: Array.isArray(item.genres) ? item.genres : [],
  };
}

function renderCardActions(item, actionsContainer) {
  actionsContainer.replaceChildren();
  const isAdmin = Boolean(currentUser && currentUser.is_superuser);
  const isAvailable = item.availability_status === "AVAILABLE";

  if (isAdmin) {
    if (isAvailable) {
      const pill = document.createElement("span");
      pill.className = "avail-pill avail-pill-available";
      pill.textContent = "Available on Faiz Flix";
      actionsContainer.appendChild(pill);
    }

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = isAvailable ? "btn btn-secondary card-btn" : "btn btn-success card-btn";
    toggleBtn.textContent = isAvailable ? "Mark Unavailable" : "Mark Available";
    toggleBtn.addEventListener("click", () =>
      handleAdminToggleAvailability(
        item,
        isAvailable ? "UNAVAILABLE" : "AVAILABLE",
        toggleBtn,
        actionsContainer
      )
    );
    actionsContainer.appendChild(toggleBtn);
    return;
  }

  if (isAvailable) {
    const pill = document.createElement("span");
    pill.className = "avail-pill avail-pill-available";
    pill.textContent = "Available on Faiz Flix";
    actionsContainer.appendChild(pill);
  } else if (item.user_request_status === "PENDING") {
    const pill = document.createElement("span");
    pill.className = "avail-pill avail-pill-pending";
    pill.textContent = "In Your Wishlist (Pending)";
    actionsContainer.appendChild(pill);
  } else {
    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn btn-primary card-btn";
    addBtn.textContent = "Add to Wishlist";
    addBtn.addEventListener("click", () => handleAddToWishlist(item, addBtn, actionsContainer));
    actionsContainer.appendChild(addBtn);
  }
}

function buildMediaCard(item) {
  const card = document.createElement("article");
  card.className = "media-card";

  card.appendChild(buildPoster(item));

  const body = document.createElement("div");
  body.className = "media-body";

  const badges = document.createElement("div");
  badges.className = "media-badges";

  const typePill = document.createElement("span");
  typePill.className = "type-pill";
  typePill.textContent = item.media_type === "tv" ? "TV Series" : "Movie";
  badges.appendChild(typePill);

  if (item.release_year) {
    const year = document.createElement("span");
    year.textContent = item.release_year;
    badges.appendChild(year);
  }
  body.appendChild(badges);

  const title = document.createElement("h2");
  title.className = "media-title";
  title.textContent = item.title || "Untitled";
  body.appendChild(title);

  const overview = document.createElement("p");
  overview.className = "media-overview";
  overview.textContent = item.overview || "No description available.";
  body.appendChild(overview);

  const actions = document.createElement("div");
  actions.className = "media-actions";
  renderCardActions(item, actions);

  body.appendChild(actions);
  card.appendChild(body);
  return card;
}

async function handleAdminToggleAvailability(item, newStatus, button, actionsContainer) {
  button.disabled = true;
  button.textContent = "Updating...";
  setBanner("");

  await ensureCsrfCookie();
  const payload = {
    ...buildItemPayload(item),
    availability_status: newStatus,
  };
  const result = await postJSON(API_ADMIN_AVAILABILITY, payload);

  if (result.status === 401 || result.status === 403) {
    setBanner("Only superusers can update library availability.", "error");
    button.disabled = false;
    button.textContent = newStatus === "AVAILABLE" ? "Mark Available" : "Mark Unavailable";
    return;
  }

  if (result.ok) {
    item.availability_status = result.data.availability_status;
    if (newStatus === "AVAILABLE" && item.user_request_status === "PENDING") {
      item.user_request_status = "AVAILABLE";
    } else if (newStatus === "UNAVAILABLE" && item.user_request_status === "AVAILABLE") {
      item.user_request_status = "PENDING";
    }
    renderCardActions(item, actionsContainer);
    setBanner(
      result.data.detail || `Marked "${item.title}" as ${newStatus}.`,
      "success"
    );
    return;
  }

  button.disabled = false;
  button.textContent = newStatus === "AVAILABLE" ? "Mark Available" : "Mark Unavailable";
  setBanner(
    (result.data && result.data.detail) || "Could not update availability.",
    "error"
  );
}

async function handleAddToWishlist(item, button, actionsContainer) {
  button.disabled = true;
  button.textContent = "Adding...";
  setBanner("");

  await ensureCsrfCookie();
  const result = await postJSON(API_WISHLIST, buildItemPayload(item));

  if (result.status === 401 || result.status === 403) {
    window.location.href = "login.html";
    return;
  }

  if (result.ok || result.status === 409) {
    item.user_request_status = "PENDING";
    renderCardActions(item, actionsContainer);
    setBanner(
      result.ok
        ? `Added "${item.title}" to your wishlist.`
        : result.data.detail || "You have already requested this title.",
      result.ok ? "success" : "info"
    );
    return;
  }

  button.disabled = false;
  button.textContent = "Add to Wishlist";
  setBanner(
    (result.data && result.data.detail) || "Could not add this title to your wishlist.",
    "error"
  );
}

function renderResults(data) {
  const items = Array.isArray(data.results) ? data.results : [];
  state.page = data.page || 1;
  state.totalPages = data.total_pages || 0;

  resultsGrid.replaceChildren();
  resultsMeta.hidden = false;

  const categoryLabel =
    data.type === "tv" ? "TV series" : data.type === "anime" ? "anime" : "movies";
  resultsSummary.textContent = `Showing ${items.length} result(s) for "${data.query}" in ${categoryLabel}.`;

  if (data.note) {
    resultsNote.textContent = data.note;
    resultsNote.hidden = false;
  } else {
    resultsNote.textContent = "";
    resultsNote.hidden = true;
  }

  if (items.length === 0) {
    emptyTitle.textContent = "No matching titles found";
    emptySubtitle.textContent = `Try a different query or switch away from ${categoryLabel}.`;
    emptyState.hidden = false;
    pagination.hidden = true;
    return;
  }

  emptyState.hidden = true;
  const fragment = document.createDocumentFragment();
  for (const item of items) {
    fragment.appendChild(buildMediaCard(item));
  }
  resultsGrid.appendChild(fragment);

  if (state.totalPages > 1) {
    pageIndicator.textContent = `Page ${state.page} of ${state.totalPages}`;
    prevPageBtn.disabled = state.page <= 1;
    nextPageBtn.disabled = state.page >= state.totalPages;
    pagination.hidden = false;
  } else {
    pagination.hidden = true;
  }
}

async function runSearch(page = 1) {
  const query = state.query.trim();
  if (!query) {
    setBanner("Please enter a movie, TV series, or anime title to search.", "error");
    return;
  }

  const requestId = ++activeRequestId;
  setBanner("");
  emptyState.hidden = true;
  setLoading(true);

  const params = new URLSearchParams({
    q: query,
    type: state.type,
    page: String(page),
  });
  const result = await getJSON(`${API_SEARCH}?${params.toString()}`);

  // Discard stale responses if the user switched category or submitted a newer search.
  if (requestId !== activeRequestId) {
    return;
  }

  setLoading(false);

  if (result.status === 401 || result.status === 403) {
    window.location.href = "login.html";
    return;
  }

  if (!result.ok) {
    resultsGrid.replaceChildren();
    resultsMeta.hidden = true;
    pagination.hidden = true;
    const message =
      (result.data && result.data.detail) ||
      (Array.isArray(result.data?.q) && result.data.q[0]) ||
      (Array.isArray(result.data?.type) && result.data.type[0]) ||
      "Unable to complete your search right now.";
    setBanner(String(message), "error");
    return;
  }

  renderResults(result.data);
}

searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  state.query = queryInput.value.trim();
  state.type = typeSelect.value;
  state.page = 1;
  runSearch(1);
});

typeSelect.addEventListener("change", () => {
  state.type = typeSelect.value;
  const pendingQuery = queryInput.value.trim();
  if (pendingQuery) {
    state.query = pendingQuery;
    state.page = 1;
    runSearch(1);
  }
});

prevPageBtn.addEventListener("click", () => {
  if (state.page > 1) {
    runSearch(state.page - 1);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
});

nextPageBtn.addEventListener("click", () => {
  if (state.page < state.totalPages) {
    runSearch(state.page + 1);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
});

logoutBtn.addEventListener("click", async () => {
  logoutBtn.disabled = true;
  logoutBtn.textContent = "Logging out...";
  await logoutAndRedirect("login.html");
});

async function init() {
  const user = await getCurrentUser();
  if (!user) {
    window.location.href = "login.html";
    return;
  }
  currentUser = user;
  userIdentity.textContent = `${user.full_name} (${user.email})`;
  if (user.is_superuser) {
    adminNavLink.hidden = false;
    if (homeNavLink) homeNavLink.hidden = true;
    if (wishlistNavLink) wishlistNavLink.hidden = true;
    if (searchSubtitle) {
      searchSubtitle.textContent =
        "Search movies, TV series, and anime to mark titles already available on Faiz Flix.";
    }
  }
  searchContent.hidden = false;
  queryInput.focus();
}

init();
