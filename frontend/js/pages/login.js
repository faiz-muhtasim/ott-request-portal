import { postJSON } from "../api.js";
import { ensureCsrfCookie, getCurrentUser } from "../auth.js";

const API_LOGIN = "/api/accounts/auth/login/";

const form = document.getElementById("login-form");
const emailInput = document.getElementById("email");
const passwordInput = document.getElementById("password");
const emailError = document.getElementById("email-error");
const passwordError = document.getElementById("password-error");
const statusBanner = document.getElementById("status-banner");
const loginBtn = document.getElementById("login-btn");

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

function setFieldError(inputEl, errorEl, message) {
  if (!message) {
    errorEl.textContent = "";
    errorEl.hidden = true;
    inputEl.removeAttribute("aria-invalid");
    return;
  }
  errorEl.textContent = message;
  errorEl.hidden = false;
  inputEl.setAttribute("aria-invalid", "true");
}

function setLoading(isLoading) {
  loginBtn.disabled = isLoading;
  loginBtn.querySelector(".btn-label").textContent = isLoading
    ? "Signing in..."
    : "Sign In";
  loginBtn.querySelector(".spinner").hidden = !isLoading;
}

function redirectForUser(user) {
  window.location.href = user.is_superuser ? "admin.html" : "welcome.html";
}

async function init() {
  await ensureCsrfCookie();
  const existingUser = await getCurrentUser();
  if (existingUser) {
    redirectForUser(existingUser);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  setBanner("");
  setFieldError(emailInput, emailError, "");
  setFieldError(passwordInput, passwordError, "");

  const email = emailInput.value.trim().toLowerCase();
  const password = passwordInput.value;

  let invalid = false;
  if (!email) {
    setFieldError(emailInput, emailError, "Please enter your email address.");
    invalid = true;
  }
  if (!password) {
    setFieldError(passwordInput, passwordError, "Please enter your password.");
    invalid = true;
  }
  if (invalid) return;

  setLoading(true);
  await ensureCsrfCookie();
  const result = await postJSON(API_LOGIN, { email, password });
  setLoading(false);

  if (result.ok && result.data.user) {
    redirectForUser(result.data.user);
    return;
  }

  if (result.status === 400) {
    if (Array.isArray(result.data.email)) {
      setFieldError(emailInput, emailError, String(result.data.email[0]));
    }
    if (Array.isArray(result.data.password)) {
      setFieldError(passwordInput, passwordError, String(result.data.password[0]));
    }
    if (result.data.detail) {
      setBanner(result.data.detail, "error");
    }
    return;
  }

  setBanner(
    result.data.detail || "Invalid email or password.",
    "error"
  );
});

init();
