import { getCurrentUser, logoutAndRedirect } from "../auth.js";

const heading = document.getElementById("welcome-heading");
const emailEl = document.getElementById("welcome-email");
const actions = document.getElementById("welcome-actions");
const logoutBtn = document.getElementById("logout-btn");

async function init() {
  const user = await getCurrentUser();
  if (!user) {
    window.location.href = "login.html";
    return;
  }

  heading.textContent = `Welcome, ${user.full_name}!`;
  emailEl.textContent = user.email;
  actions.hidden = false;
}

logoutBtn.addEventListener("click", async () => {
  logoutBtn.disabled = true;
  logoutBtn.textContent = "Logging out...";
  await logoutAndRedirect("login.html");
});

init();
