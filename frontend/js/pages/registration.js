import { postJSON } from "../api.js";
import { ensureCsrfCookie } from "../auth.js";

const API_REQUEST_OTP = "/api/accounts/registration/request-otp/";
const API_VERIFY_OTP = "/api/accounts/registration/verify-otp/";
const DEFAULT_RESEND_COOLDOWN_SECONDS = 60;

const requestForm = document.getElementById("request-otp-form");
const verifyForm = document.getElementById("verify-otp-form");
const completeView = document.getElementById("registration-complete");
const completeMessage = document.getElementById("complete-message");

const fullNameInput = document.getElementById("full-name");
const emailInput = document.getElementById("email");
const passwordInput = document.getElementById("password");
const passwordConfirmInput = document.getElementById("password-confirm");
const otpInput = document.getElementById("otp");
const verifyEmailDisplay = document.getElementById("verify-email-display");

const fullNameError = document.getElementById("full-name-error");
const emailError = document.getElementById("email-error");
const passwordError = document.getElementById("password-error");
const passwordConfirmError = document.getElementById("password-confirm-error");
const otpError = document.getElementById("otp-error");
const statusBanner = document.getElementById("status-banner");

const sendOtpBtn = document.getElementById("send-otp-btn");
const verifyOtpBtn = document.getElementById("verify-otp-btn");
const resendOtpBtn = document.getElementById("resend-otp-btn");
const editDetailsBtn = document.getElementById("edit-details-btn");

const stepDot1 = document.getElementById("step-dot-1");
const stepDot2 = document.getElementById("step-dot-2");

let currentFullName = "";
let currentEmail = "";
let cooldownTimerId = null;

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

function clearAllErrors() {
  setFieldError(fullNameInput, fullNameError, "");
  setFieldError(emailInput, emailError, "");
  setFieldError(passwordInput, passwordError, "");
  setFieldError(passwordConfirmInput, passwordConfirmError, "");
  setFieldError(otpInput, otpError, "");
  setBanner("");
}

function setButtonLoading(button, isLoading, loadingLabel, idleLabel) {
  button.disabled = isLoading;
  const label = button.querySelector(".btn-label");
  const spinner = button.querySelector(".spinner");
  if (label) {
    label.textContent = isLoading ? loadingLabel : idleLabel;
  }
  if (spinner) {
    spinner.hidden = !isLoading;
  }
}

function stopResendCooldown() {
  if (cooldownTimerId !== null) {
    clearInterval(cooldownTimerId);
    cooldownTimerId = null;
  }
  resendOtpBtn.disabled = false;
  resendOtpBtn.textContent = "Resend OTP";
}

function startResendCooldown(seconds) {
  stopResendCooldown();
  let remaining = seconds;
  resendOtpBtn.disabled = true;
  resendOtpBtn.textContent = `Resend OTP (${remaining}s)`;

  cooldownTimerId = setInterval(() => {
    remaining -= 1;
    if (remaining <= 0) {
      stopResendCooldown();
    } else {
      resendOtpBtn.textContent = `Resend OTP (${remaining}s)`;
    }
  }, 1000);
}

function showStage(stage) {
  requestForm.hidden = stage !== "request";
  verifyForm.hidden = stage !== "verify";
  completeView.hidden = stage !== "complete";

  stepDot1.classList.remove("active", "done");
  stepDot2.classList.remove("active", "done");
  stepDot1.removeAttribute("aria-current");
  stepDot2.removeAttribute("aria-current");

  if (stage === "request") {
    stepDot1.classList.add("active");
    stepDot1.setAttribute("aria-current", "step");
  } else if (stage === "verify") {
    stepDot1.classList.add("done");
    stepDot2.classList.add("active");
    stepDot2.setAttribute("aria-current", "step");
    verifyEmailDisplay.textContent = currentEmail;
    otpInput.focus();
  } else if (stage === "complete") {
    stepDot1.classList.add("done");
    stepDot2.classList.add("done");
  }
}

function firstErrorText(value) {
  if (Array.isArray(value) && value.length > 0) {
    return String(value[0]);
  }
  if (typeof value === "string") {
    return value;
  }
  return "";
}

async function submitOtpRequest({ isResend = false } = {}) {
  const fullName = isResend ? currentFullName : fullNameInput.value.trim();
  const email = isResend ? currentEmail : emailInput.value.trim().toLowerCase();
  const password = isResend ? "" : passwordInput.value;
  const passwordConfirm = isResend ? "" : passwordConfirmInput.value;

  clearAllErrors();

  let hasClientError = false;
  if (!fullName) {
    setFieldError(fullNameInput, fullNameError, "Please enter your full name.");
    hasClientError = true;
  }
  if (!email) {
    setFieldError(emailInput, emailError, "Please enter your email address.");
    hasClientError = true;
  }
  if (!isResend) {
    if (!password) {
      setFieldError(passwordInput, passwordError, "Please choose a password.");
      hasClientError = true;
    }
    if (!passwordConfirm) {
      setFieldError(
        passwordConfirmInput,
        passwordConfirmError,
        "Please confirm your password."
      );
      hasClientError = true;
    } else if (password && password !== passwordConfirm) {
      setFieldError(
        passwordConfirmInput,
        passwordConfirmError,
        "Passwords do not match."
      );
      hasClientError = true;
    }
  }
  if (hasClientError) {
    return;
  }

  if (isResend) {
    resendOtpBtn.disabled = true;
    resendOtpBtn.textContent = "Sending...";
  } else {
    setButtonLoading(sendOtpBtn, true, "Sending...", "Send OTP");
  }

  const payload = isResend
    ? { full_name: fullName, email, is_resend: true }
    : {
        full_name: fullName,
        email,
        password,
        password_confirm: passwordConfirm,
        is_resend: false,
      };

  const result = await postJSON(API_REQUEST_OTP, payload);

  if (!isResend) {
    setButtonLoading(sendOtpBtn, false, "Sending...", "Send OTP");
  }

  if (result.ok) {
    currentFullName = fullName;
    currentEmail = email;
    // Clear password fields from the DOM immediately; do not keep plaintext in memory.
    passwordInput.value = "";
    passwordConfirmInput.value = "";
    showStage("verify");
    setBanner(
      result.data.detail ||
        "If your email is eligible for registration, a 6-digit verification code has been sent.",
      "success"
    );
    startResendCooldown(DEFAULT_RESEND_COOLDOWN_SECONDS);
    return;
  }

  if (result.status === 400 && result.data) {
    const nameMsg = firstErrorText(result.data.full_name);
    const emailMsg = firstErrorText(result.data.email);
    const pwMsg = firstErrorText(result.data.password);
    const pwConfirmMsg = firstErrorText(result.data.password_confirm);
    if (nameMsg) setFieldError(fullNameInput, fullNameError, nameMsg);
    if (emailMsg) setFieldError(emailInput, emailError, emailMsg);
    if (pwMsg) setFieldError(passwordInput, passwordError, pwMsg);
    if (pwConfirmMsg) setFieldError(passwordConfirmInput, passwordConfirmError, pwConfirmMsg);
    if (!nameMsg && !emailMsg && !pwMsg && !pwConfirmMsg) {
      setBanner(result.data.detail || "Please check your details.", "error");
    }
    if (isResend) stopResendCooldown();
    return;
  }

  if (result.status === 429) {
    const retryAfter = Number(result.data.retry_after) || 0;
    setBanner(
      result.data.detail ||
        "Too many requests. Please wait before trying again.",
      "error"
    );
    if (retryAfter > 0) {
      startResendCooldown(retryAfter);
    } else if (isResend) {
      stopResendCooldown();
    }
    return;
  }

  if (isResend) {
    stopResendCooldown();
  }
  setBanner(
    result.data.detail || "Something went wrong. Please try again later.",
    "error"
  );
}

requestForm.addEventListener("submit", (event) => {
  event.preventDefault();
  submitOtpRequest({ isResend: false });
});

resendOtpBtn.addEventListener("click", () => {
  submitOtpRequest({ isResend: true });
});

editDetailsBtn.addEventListener("click", () => {
  stopResendCooldown();
  clearAllErrors();
  otpInput.value = "";
  showStage("request");
  emailInput.focus();
});

verifyForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearAllErrors();

  const otp = otpInput.value.trim();
  if (!/^\d{6}$/.test(otp)) {
    setFieldError(otpInput, otpError, "Please enter the 6-digit verification code.");
    return;
  }

  setButtonLoading(verifyOtpBtn, true, "Verifying...", "Verify");
  const result = await postJSON(API_VERIFY_OTP, {
    email: currentEmail,
    otp,
  });
  setButtonLoading(verifyOtpBtn, false, "Verifying...", "Verify");

  if (result.ok) {
    stopResendCooldown();
    completeMessage.textContent =
      result.data.detail ||
      "Your email has been verified. Your registration is awaiting administrator approval.";
    showStage("complete");
    return;
  }

  const otpMsg = firstErrorText(result.data && result.data.otp);
  if (otpMsg) {
    setFieldError(otpInput, otpError, otpMsg);
    return;
  }

  setBanner(
    (result.data && result.data.detail) || "Invalid or expired verification code.",
    "error"
  );
});

ensureCsrfCookie();
