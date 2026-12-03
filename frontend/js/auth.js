import { refreshAccessToken } from "./api.js";

const form = document.getElementById("login-form");
const errorBox = document.getElementById("error");

// Only OUR fixed codes become messages. Never print text taken from the URL.
const ERRORS = {
  google_failed: "Google sign-in didn't complete. Please try again.",
  google_unavailable: "Google sign-in isn't set up on this server.",
  unverified_email: "Your Google email address isn't verified, so we can't sign you in with it.",
  deactivated: "This account is deactivated.",
};

const code = new URLSearchParams(location.search).get("error");
if (code) {
  errorBox.textContent = Object.hasOwn(ERRORS, code) ? ERRORS[code] : "Sign-in failed. Please try again.";
  errorBox.hidden = false;
  history.replaceState(null, "", "/"); // clean the URL so a reload doesn't repeat the error
}

// Already have a valid session cookie? Skip the login page.
if (await refreshAccessToken()) location.replace("/app.html");

form.addEventListener("submit", async (event) => {
  event.preventDefault(); // stop the browser's own submit, which would reload the page
  errorBox.hidden = true;
  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      body: new URLSearchParams({ username: form.email.value, password: form.password.value }),
    });
    if (res.ok) return location.replace("/app.html"); // cookie is set; app.html gets its own token
    errorBox.textContent = res.status === 403 ? "This account is deactivated." : "Invalid email or password.";
  } catch {
    errorBox.textContent = "Cannot reach the server. Please try again.";
  }
  errorBox.hidden = false;
  form.password.value = "";
});
