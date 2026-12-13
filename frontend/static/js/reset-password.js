(function () {
  "use strict";

  const form = document.getElementById("reset-password-form");
  const alertBox = document.getElementById("reset-alert");
  const successPanel = document.getElementById("reset-success");
  const submitButton = document.getElementById("reset-submit");
  const buttonLabel = submitButton ? submitButton.querySelector(".button-label") : null;
  const spinner = submitButton ? submitButton.querySelector(".spinner-border") : null;
  const passwordInput = document.getElementById("new-password");
  const confirmInput = document.getElementById("confirm-password");
  const confirmHelp = document.getElementById("confirm-help");
  let resetToken = null;
  let isSubmitting = false;

  function readResetToken() {
    // The fragment is not sent to the web server. Read it once, then immediately
    // remove it from the visible browser URL to reduce accidental token exposure.
    const fragment = window.location.hash.startsWith("#")
      ? window.location.hash.slice(1)
      : window.location.hash;
    const token = new URLSearchParams(fragment).get("token");
    window.history.replaceState(
      null,
      document.title,
      window.location.pathname + window.location.search
    );
    return typeof token === "string" ? token.trim() : "";
  }

  function showAlert(message, kind) {
    if (!alertBox) return;
    alertBox.className = "alert alert-" + (kind || "danger");
    alertBox.textContent = message;
    alertBox.classList.remove("d-none");
    alertBox.focus();
  }

  function hideAlert() {
    if (!alertBox) return;
    alertBox.classList.add("d-none");
    alertBox.textContent = "";
  }

  function setLoading(loading) {
    if (!submitButton) return;
    submitButton.disabled = loading;
    submitButton.setAttribute("aria-busy", loading ? "true" : "false");
    if (spinner) spinner.classList.toggle("d-none", !loading);
    if (buttonLabel) buttonLabel.textContent = loading ? "Updating password…" : "Reset password";
  }

  function passwordRules(password) {
    return {
      length: password.length >= 12,
      uppercase: /[A-Z]/.test(password),
      lowercase: /[a-z]/.test(password),
      number: /\d/.test(password),
      special: /[^A-Za-z0-9]/.test(password),
    };
  }

  function updatePasswordRules() {
    const password = passwordInput ? passwordInput.value : "";
    const rules = passwordRules(password);
    Object.keys(rules).forEach(function (name) {
      const item = document.querySelector('[data-rule="' + name + '"]');
      if (!item) return;
      item.classList.toggle("is-valid", rules[name]);
      const marker = item.querySelector("span");
      if (marker) marker.textContent = rules[name] ? "✓" : "○";
    });

    if (confirmInput && confirmHelp) {
      const hasConfirmation = confirmInput.value.length > 0;
      const matches = hasConfirmation && confirmInput.value === password;
      confirmHelp.textContent = !hasConfirmation
        ? "Both password fields must match."
        : (matches ? "Passwords match." : "The passwords do not match.");
      confirmHelp.classList.toggle("text-success", matches);
      confirmHelp.classList.toggle("text-danger", hasConfirmation && !matches);
    }
    return Object.values(rules).every(Boolean);
  }

  function validateForm() {
    const rulesPass = updatePasswordRules();
    if (!rulesPass) {
      showAlert(
        "Your new password must contain at least 12 characters, an uppercase letter, a lowercase letter, a number and a special character.",
        "warning"
      );
      passwordInput.focus();
      return false;
    }
    if (passwordInput.value !== confirmInput.value) {
      showAlert("The password confirmation does not match.", "warning");
      confirmInput.focus();
      return false;
    }
    return true;
  }

  function friendlyError(error) {
    if (error && error.status === 400) {
      return error.message || "This reset link is invalid, expired or has already been used. Request a new password reset link.";
    }
    if (error && error.status === 429) {
      return "Too many password-reset attempts. Please wait before trying again.";
    }
    if (error instanceof TypeError) {
      return "FinPilot could not be reached. Check your connection and try again.";
    }
    return error && error.message
      ? error.message
      : "Your password could not be updated. Request a new reset link and try again.";
  }

  async function submitReset(event) {
    event.preventDefault();
    if (isSubmitting || !form || !submitButton) return;
    hideAlert();

    if (!form.reportValidity()) return;
    if (!resetToken) {
      showAlert("This reset link is missing its security token. Request a new password reset link.", "warning");
      return;
    }
    if (!window.FinPilotApi || typeof window.FinPilotApi.request !== "function") {
      showAlert("The password-reset scripts did not load correctly. Refresh the page and try again.", "danger");
      return;
    }
    if (!validateForm()) return;

    isSubmitting = true;
    setLoading(true);
    try {
      await window.FinPilotApi.request("/api/v1/auth/password-reset/confirm", {
        method: "POST",
        auth: false,
        retryAuth: false,
        body: {
          token: resetToken,
          new_password: passwordInput.value,
        },
      });

      passwordInput.value = "";
      confirmInput.value = "";
      resetToken = null;
      form.classList.add("d-none");
      successPanel.classList.remove("d-none");
      if (alertBox) alertBox.classList.add("d-none");
    } catch (error) {
      showAlert(friendlyError(error), error && error.status === 429 ? "warning" : "danger");
      isSubmitting = false;
      setLoading(false);
    }
  }

  function initialize() {
    const year = document.getElementById("year");
    if (year) year.textContent = String(new Date().getFullYear());

    resetToken = readResetToken();
    if (!resetToken) {
      showAlert(
        "This password-reset link is missing its token. Request a new reset link from the sign-in page.",
        "warning"
      );
      if (form) form.classList.add("d-none");
      return;
    }

    if (!form || !passwordInput || !confirmInput || !submitButton) return;
    form.addEventListener("submit", submitReset);
    passwordInput.addEventListener("input", function () {
      hideAlert();
      updatePasswordRules();
    });
    confirmInput.addEventListener("input", function () {
      hideAlert();
      updatePasswordRules();
    });
    updatePasswordRules();
  }

  document.addEventListener("DOMContentLoaded", initialize);
})();
