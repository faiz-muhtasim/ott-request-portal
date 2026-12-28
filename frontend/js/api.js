/**
 * Shared API helper using the browser-native fetch API.
 * Sends same-origin cookies and Django's X-CSRFToken header on mutating requests.
 * Returns a consistent shape: { ok, status, data, networkError }.
 */
function getCookie(name) {
  const cookies = document.cookie ? document.cookie.split("; ") : [];
  for (const cookie of cookies) {
    const separatorIdx = cookie.indexOf("=");
    if (separatorIdx === -1) continue;
    const key = cookie.slice(0, separatorIdx);
    if (key === name) {
      return decodeURIComponent(cookie.slice(separatorIdx + 1));
    }
  }
  return "";
}

async function requestJSON(url, { method = "GET", payload = null } = {}) {
  const headers = {
    Accept: "application/json",
  };
  const upperMethod = method.toUpperCase();
  if (payload !== null) {
    headers["Content-Type"] = "application/json";
  }
  if (!["GET", "HEAD", "OPTIONS", "TRACE"].includes(upperMethod)) {
    const csrfToken = getCookie("csrftoken");
    if (csrfToken) {
      headers["X-CSRFToken"] = csrfToken;
    }
  }

  let response;
  try {
    response = await fetch(url, {
      method: upperMethod,
      headers,
      credentials: "same-origin",
      body: payload !== null ? JSON.stringify(payload) : undefined,
    });
  } catch (_err) {
    return {
      ok: false,
      status: 0,
      data: {
        detail:
          "Unable to reach the server. Please check your connection and try again.",
      },
      networkError: true,
    };
  }

  let data = {};
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      data = await response.json();
    } catch (_err) {
      data = {};
    }
  }

  return {
    ok: response.ok,
    status: response.status,
    data,
    networkError: false,
  };
}

export function getJSON(url) {
  return requestJSON(url, { method: "GET" });
}

export function postJSON(url, payload = {}) {
  return requestJSON(url, { method: "POST", payload });
}
