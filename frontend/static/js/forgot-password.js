(function () {
  "use strict";

  const form = document.getElementById("forgot-password-form");
  const emailInput = document.getElementById("email");
  const alertBox = document.getElementById("forgot-password-alert");
  const submitButton = document.getElementById("forgot-password-submit");
  const buttonLabel = submitButton ? submitButton.querySelector(".button-label") : null;
  const spinner = submitButton ? submitButton.querySelector(".spinner-border") : null;
  let isSubmitting = false;

  function showMessage(message, type) {
    if (!alertBox) return;
    alertBox.className = "alert alert-" + type;
    alertBox.textContent = message;
    alertBox.classList.remove("d-none");
    alertBox.focus();
  }

  function clearMessage() {
    if (!alertBox) return;
    alertBox.classList.add("d-none");
    alertBox.textContent = "";
  }

  function setLoading(loading) {
    if (!submitButton) return;
    submitButton.disabled = loading;
    submitButton.setAttribute("aria-busy", loading ? "true" : "false");
    if (spinner) spinner.classList.toggle("d-none", !loading);
    if (buttonLabel) buttonLabel.textContent = loading ? "Sending…" : "Send reset link";
  }

  function friendlyError(error) {
    if (error && error.status === 429) {
      return "Too many password-reset requests have been made. Please wait a little before trying again.";
    }
    if (error instanceof TypeError) {
      return "FinPilot could not be reached. Check that the backend is running and try again.";
    }
    return error && error.message
      ? error.message
      : "We could not process your request right now. Please try again later.";
  }

  async function submitRequest(event) {
    event.preventDefault();
    if (isSubmitting || !form || !submitButton || !emailInput) return;

    clearMessage();
    if (!form.reportValidity()) return;

    const email = emailInput.value.trim();
    if (!email) {
      showMessage("Enter the email address associated with your account.", "warning");
      emailInput.focus();
      return;
    }

    if (!window.FinPilotApi || typeof window.FinPilotApi.request !== "function") {
      showMessage("The recovery page could not load its API helper. Refresh the page and try again.", "danger");
      return;
    }

    isSubmitting = true;
    setLoading(true);
    try {
      await window.FinPilotApi.request("/api/v1/auth/password-reset/request", {
        method: "POST",
        auth: false,
        retryAuth: false,
        body: { email: email },
      });

      showMessage(
        "If an account exists for that email address, a password-reset link will be sent. Check your inbox and spam folder.",
        "success"
      );
      form.reset();
    } catch (error) {
      showMessage(friendlyError(error), "danger");
    } finally {
      isSubmitting = false;
      setLoading(false);
    }
  }

  const year = document.getElementById("year");
  if (year) year.textContent = String(new Date().getFullYear());

  if (form) form.addEventListener("submit", submitRequest);
  if (emailInput) emailInput.addEventListener("input", clearMessage);
})();
