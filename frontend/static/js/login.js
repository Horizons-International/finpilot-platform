(function () {
  "use strict";

  const form = document.getElementById("login-form");
  const alertBox = document.getElementById("login-alert");
  const submitButton = document.getElementById("login-submit");
  const buttonLabel = submitButton ? submitButton.querySelector(".button-label") : null;
  const spinner = submitButton ? submitButton.querySelector(".spinner-border") : null;
  let isSubmitting = false;

  function showError(message) {
    if (!alertBox) return;
    alertBox.textContent = message;
    alertBox.classList.remove("d-none");
    alertBox.focus();
  }

  function hideError() {
    if (alertBox) alertBox.classList.add("d-none");
  }

  function setLoading(loading) {
    if (!submitButton) return;
    submitButton.disabled = loading;
    if (spinner) spinner.classList.toggle("d-none", !loading);
    if (buttonLabel) buttonLabel.textContent = loading ? "Signing in…" : "Sign in";
    submitButton.setAttribute("aria-busy", loading ? "true" : "false");
  }

  function friendlyError(error) {
    if (error && error.status === 401) {
      return "The email address, password, or authenticator code is incorrect. " +
        "Check your details and try again.";
    }
    if (error && error.status === 403) {
      return "Your account is inactive or locked. " +
        "Please contact your FinPilot administrator.";
    }
    if (error && error.status === 429) {
      return "There have been too many failed sign-in attempts. " +
        "Please wait before trying again.";
    }
    if (error instanceof TypeError) {
      return "FinPilot could not be reached. " +
        "Check that the backend is running and try again.";
    }
    return error && error.message
      ? error.message
      : "Unable to sign in. Check your details and try again.";
  }

  async function submitLogin() {
    if (isSubmitting || !form || !submitButton) return;
    hideError();

    if (!form.reportValidity()) return;
    if (!window.FinPilotAuth || !window.FinPilotApi) {
      showError(
        "The sign-in scripts did not load correctly. Refresh the page and try again."
      );
      return;
    }

    const email = document.getElementById("email").value.trim();
    const password = document.getElementById("password").value;
    const mfaCode = document.getElementById("mfa-code").value.trim();
    const credentials = { email: email, password: password };
    if (mfaCode) credentials.mfa_code = mfaCode;

    isSubmitting = true;
    setLoading(true);
    try {
      await window.FinPilotAuth.login(credentials);
      // Tokens are stored in sessionStorage before the authenticated page loads.
      window.location.assign("/dashboard");
    } catch (error) {
      showError(friendlyError(error));
      isSubmitting = false;
      setLoading(false);
    }
  }

  if (document.getElementById("year")) {
    document.getElementById("year").textContent = String(new Date().getFullYear());
  }

  if (!form || !submitButton) return;

  if (!window.FinPilotAuth || !window.FinPilotApi) {
    showError(
      "The sign-in scripts did not load correctly. Refresh the page and try again."
    );
    submitButton.disabled = true;
    return;
  }

  if (window.FinPilotAuth.hasSession()) {
    window.location.replace("/dashboard");
    return;
  }

  // The button is type=button so a missing/blocked script can never silently
  // submit the form and reload the page. Enter still invokes the same handler.
  submitButton.addEventListener("click", submitLogin);
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    submitLogin();
  });
  form.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && event.target.tagName !== "BUTTON") {
      event.preventDefault();
      submitLogin();
    }
  });

  ["email", "password", "mfa-code"].forEach(function (id) {
    const input = document.getElementById(id);
    if (input) input.addEventListener("input", hideError);
  });
})();
