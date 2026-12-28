import { getJSON, postJSON } from "./api.js";

const API_CSRF = "/api/accounts/auth/csrf/";
const API_ME = "/api/accounts/auth/me/";
const API_LOGOUT = "/api/accounts/auth/logout/";

export async function ensureCsrfCookie() {
  return getJSON(API_CSRF);
}

export async function getCurrentUser() {
  const result = await getJSON(API_ME);
  if (!result.ok) {
    return null;
  }
  return result.data;
}

export async function logoutAndRedirect(redirectUrl = "login.html") {
  await ensureCsrfCookie();
  await postJSON(API_LOGOUT, {});
  window.location.href = redirectUrl;
}
