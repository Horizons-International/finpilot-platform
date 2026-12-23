(function () {
  "use strict";

  const VARIANTS = {
    success: "text-bg-success",
    danger: "text-bg-danger",
    error: "text-bg-danger",
    warning: "text-bg-warning",
    info: "text-bg-info",
    muted: "text-bg-secondary",
  };

  function ensureContainer() {
    let container = document.getElementById("finpilot-toast-container");
    if (container) return container;
    container = document.createElement("div");
    container.id = "finpilot-toast-container";
    container.className = "toast-container position-fixed bottom-0 end-0 p-3";
    container.style.zIndex = "1100";
    container.setAttribute("aria-live", "polite");
    container.setAttribute("aria-atomic", "true");
    document.body.appendChild(container);
    return container;
  }

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function show(message, kind, timeoutMs) {
    if (!message) return;
    const container = ensureContainer();
    const variant = VARIANTS[kind] || VARIANTS.info;

    const toastEl = document.createElement("div");
    toastEl.className = `toast align-items-center ${variant} border-0`;
    toastEl.setAttribute("role", "alert");
    toastEl.setAttribute("aria-live", "assertive");
    toastEl.setAttribute("aria-atomic", "true");
    toastEl.innerHTML =
      '<div class="d-flex">' +
        '<div class="toast-body">' + escapeHtml(message) + "</div>" +
        '<button type="button" class="btn-close btn-close-white me-2 m-auto" ' +
          'data-bs-dismiss="toast" aria-label="Close"></button>' +
      "</div>";
    container.appendChild(toastEl);

    const delay = typeof timeoutMs === "number" ? timeoutMs : 4000;

    if (window.bootstrap && window.bootstrap.Toast) {
      const instance = new window.bootstrap.Toast(toastEl, {
        delay: delay,
        autohide: true,
      });
      toastEl.addEventListener("hidden.bs.toast", function () {
        toastEl.remove();
      });
      instance.show();
    } else {
      // Fallback if Bootstrap JS is unavailable.
      window.setTimeout(function () {
        toastEl.remove();
      }, delay);
    }
  }

  window.FinPilotToast = { show: show };
})();