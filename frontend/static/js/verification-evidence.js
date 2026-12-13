(() => {
  "use strict";

  const API_ROOT = "/api/v1";
  const FIELD_LABELS = [
    ["first_name", "First name"],
    ["middle_name", "Middle name"],
    ["last_name", "Last name"],
    ["date_of_birth", "Date of birth"],
    ["nationality", "Nationality"],
    ["document_number", "Document number"],
    ["expiry_date", "Expiry date"],
    ["address", "Address"],
  ];

  let activeCustomerId = new URLSearchParams(window.location.search).get("customer_id");
  let activeCaseId = null;
  let activeLoadKey = "";
  let loadSequence = 0;
  let scheduleHandle = null;

  const $ = (selector) => document.querySelector(selector);
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);

  function isToken(value) {
    return typeof value === "string" && value.trim().length >= 24;
  }

  function collectTokens(value, path, results, depth = 0) {
    if (depth > 5 || value == null) return;
    if (typeof value === "string") {
      const candidate = value.trim();
      try {
        const parsed = JSON.parse(candidate);
        if (parsed && typeof parsed === "object") {
          collectTokens(parsed, path, results, depth + 1);
          return;
        }
      } catch (_) { /* Normal token string. */ }
      const lowerPath = path.toLowerCase();
      if (isToken(candidate) && !lowerPath.includes("refresh") && !lowerPath.includes("id_token")) {
        const score = (lowerPath.includes("access") ? 20 : 0)
          + (lowerPath.includes("token") ? 5 : 0)
          + (candidate.split(".").length === 3 ? 2 : 0);
        results.push({ token: candidate, score });
      }
      return;
    }
    if (Array.isArray(value)) {
      value.forEach((item, index) => collectTokens(item, `${path}[${index}]`, results, depth + 1));
      return;
    }
    if (typeof value === "object") {
      Object.entries(value).forEach(([key, nested]) => {
        if (!/refresh/i.test(key)) collectTokens(nested, `${path}.${key}`, results, depth + 1);
      });
    }
  }

  function accessToken() {
    const candidates = [];
    for (let index = 0; index < sessionStorage.length; index += 1) {
      const key = sessionStorage.key(index) || "";
      if (/refresh/i.test(key)) continue;
      const raw = sessionStorage.getItem(key);
      if (raw) collectTokens(raw, key, candidates);
    }
    candidates.sort((left, right) => right.score - left.score);
    return candidates[0]?.token ?? null;
  }

  async function apiRequest(path) {
    const token = accessToken();
    if (!token) throw new Error("Your login session was not found. Sign in again and reopen Verification.");
    let response;
    try {
      response = await fetch(path.startsWith("/") ? path : `${API_ROOT}${path}`, {
        method: "GET",
        headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
        credentials: "same-origin",
      });
    } catch (_) {
      throw new Error("FinPilot could not reach the API. Check that the backend is running.");
    }
    const payload = await response.json().catch(() => null);
    if (!response.ok || payload?.success === false) {
      const detail = payload?.message || payload?.detail || `Request failed (${response.status}).`;
      throw new Error(typeof detail === "string" ? detail : "The API could not load this document.");
    }
    return payload?.data ?? null;
  }

  function selectedCaseStatus() {
    const statusItem = Array.from(document.querySelectorAll("#detail-case-summary .vfy-detail-item"))
      .find((item) => item.querySelector("span")?.textContent?.trim().toLowerCase() === "status");
    return statusItem?.querySelector("strong")?.textContent?.trim().toUpperCase() || "";
  }

  function setActionAvailability(ready) {
    const caseStatus = selectedCaseStatus();
    const message = ready
      ? (caseStatus === "PENDING"
        ? "All attached documents have completed, human-approved extraction reviews. This case can be assigned to a reviewer. The assigned reviewer makes the separate final case decision."
        : "All attached documents are approved. Move this draft to PENDING before assigning a reviewer.")
      : "The case cannot enter the reviewer queue until at least one document is attached and every attached document has a completed, approved extraction review.";
    const gate = $("#case-evidence-gate");
    if (gate) {
      gate.textContent = message;
      gate.classList.toggle("is-ready", ready);
      gate.classList.toggle("is-blocked", !ready);
    }

    const buttons = [$("#move-to-pending"), $("#start-review"), $("#submit-review-form button[type='submit']")];
    buttons.forEach((button) => {
      if (!button) return;
      button.disabled = !ready;
      button.title = ready ? "" : "Approve all attached document extractions before continuing.";
    });

    const assignButton = $("#assign-case");
    if (assignButton) {
      assignButton.disabled = !ready || caseStatus !== "PENDING";
      assignButton.title = assignButton.disabled
        ? "Approve all attached document extractions and move the case to PENDING before assignment."
        : "Assign this case to an active reviewer.";
    }
  }

  function renderFieldSummary(extraction) {
    if (!extraction) return "<p class=\"vfy-evidence-muted\">No structured extraction is available yet.</p>";
    const entries = FIELD_LABELS
      .filter(([key]) => extraction[key] !== null && extraction[key] !== undefined && String(extraction[key]).trim() !== "")
      .map(([key, label]) => `<div class="vfy-evidence-field"><span>${escapeHtml(label)}</span><strong>${escapeHtml(extraction[key])}</strong></div>`);
    if (!entries.length) return "<p class=\"vfy-evidence-muted\">The extraction did not return any populated identity fields.</p>";
    return `<div class="vfy-evidence-fields">${entries.join("")}</div>`;
  }

  function reviewStatusBadge(status) {
    const value = String(status || "NOT_AVAILABLE").toUpperCase();
    const ready = value === "APPROVED";
    const rejected = value === "REJECTED";
    const label = value.replaceAll("_", " ");
    return `<span class="vfy-evidence-badge ${ready ? "is-approved" : rejected ? "is-rejected" : "is-pending"}">${escapeHtml(label)}</span>`;
  }

  function renderEvidenceItem(item) {
    const { document, review, error } = item;
    const extraction = review?.extraction ?? null;
    const status = extraction?.review_status ?? "NOT_READY";
    const extractionStatus = extraction?.extraction_status ?? "NOT_AVAILABLE";
    const errorHtml = error ? `<p class="vfy-evidence-error">${escapeHtml(error)}</p>` : "";
    const reasonHtml = extraction?.rejection_reason
      ? `<p class="vfy-evidence-error">Rejection reason: ${escapeHtml(extraction.rejection_reason)}</p>`
      : "";
    const ocrText = review?.ocr_result?.extracted_text;
    const ocrHtml = ocrText
      ? `<details class="vfy-evidence-ocr"><summary>View recognized OCR text</summary><pre>${escapeHtml(String(ocrText).slice(0, 12000))}</pre></details>`
      : "";
    return `
      <article class="vfy-evidence-card">
        <div class="vfy-evidence-card-head">
          <div><strong>${escapeHtml(document.file_name || "Uploaded document")}</strong><small>${escapeHtml(document.file_type || "Unknown file type")} · ${Number(document.file_size || 0).toLocaleString()} bytes</small></div>
          ${reviewStatusBadge(status)}
        </div>
        <div class="vfy-evidence-meta">
          <span>Document ID <code>${escapeHtml(document.id)}</code></span>
          <span>Document type <code>${escapeHtml(document.document_type_id)}</code></span>
          <span>Extraction <strong>${escapeHtml(String(extractionStatus).replaceAll("_", " "))}</strong></span>
          <span>Uploaded ${escapeHtml(document.created_at ? new Date(document.created_at).toLocaleString() : "—")}</span>
        </div>
        ${errorHtml}
        ${reasonHtml}
        ${renderFieldSummary(extraction)}
        ${ocrHtml}
      </article>`;
  }

  async function loadEvidence(customerId, caseId) {
    if (!customerId || !caseId) return;
    const root = $("#case-evidence-panel");
    const list = $("#case-evidence-list");
    if (!root || !list) return;

    const requestKey = `${customerId}:${caseId}`;
    const sequence = ++loadSequence;
    activeLoadKey = requestKey;
    list.innerHTML = '<div class="vfy-evidence-empty">Loading documents and extraction reviews…</div>';
    setActionAvailability(false);

    try {
      const result = await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(customerId)}/verification-cases/${encodeURIComponent(caseId)}/documents`);
      if (sequence !== loadSequence || activeLoadKey !== requestKey) return;
      const documents = Array.isArray(result?.documents) ? result.documents : [];
      if (!documents.length) {
        list.innerHTML = '<div class="vfy-evidence-empty">No documents are attached to this verification case yet.</div>';
        setActionAvailability(false);
        return;
      }

      const evidence = await Promise.all(documents.map(async (document) => {
        try {
          const review = await apiRequest(`${API_ROOT}/documents/${encodeURIComponent(document.id)}/review`);
          return { document, review, error: null };
        } catch (error) {
          return { document, review: null, error: error.message || "OCR or extraction is not ready for review." };
        }
      }));
      if (sequence !== loadSequence || activeLoadKey !== requestKey) return;

      const allApproved = evidence.length > 0 && evidence.every(({ review }) => {
        const extraction = review?.extraction;
        return extraction?.review_status === "APPROVED"
          && String(extraction?.extraction_status || "").toLowerCase() === "completed";
      });
      list.innerHTML = evidence.map(renderEvidenceItem).join("");
      setActionAvailability(allApproved);
    } catch (error) {
      if (sequence !== loadSequence || activeLoadKey !== requestKey) return;
      list.innerHTML = `<div class="vfy-evidence-error">${escapeHtml(error.message || "Could not load verification evidence.")}</div>`;
      setActionAvailability(false);
    }
  }

  function scheduleEvidenceRefresh() {
    if (!activeCustomerId || !activeCaseId) return;
    if (scheduleHandle !== null) window.clearTimeout(scheduleHandle);
    scheduleHandle = window.setTimeout(() => {
      scheduleHandle = null;
      loadEvidence(activeCustomerId, activeCaseId);
    }, 120);
  }

  function initialize() {
    const detail = $("#case-detail");
    const subtitle = $("#detail-case-subtitle");
    if (!detail || !subtitle) return;

    // Capture customer/case IDs from the existing verification workspace's delegated row buttons.
    document.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;

      const selectCustomer = target.closest("[data-select-customer]");
      if (selectCustomer) activeCustomerId = selectCustomer.dataset.selectCustomer || activeCustomerId;

      const queueCase = target.closest("[data-open-queue-case]");
      if (queueCase) {
        activeCustomerId = queueCase.dataset.openQueueCase || activeCustomerId;
        activeCaseId = queueCase.dataset.caseId || activeCaseId;
        setActionAvailability(false);
      }

      const customerCase = target.closest("[data-open-case]");
      if (customerCase) {
        activeCaseId = customerCase.dataset.openCase || activeCaseId;
        setActionAvailability(false);
      }

      if (target.closest("#clear-customer")) {
        activeCustomerId = null;
        activeCaseId = null;
        activeLoadKey = "";
        loadSequence += 1;
        $("#case-evidence-list").innerHTML = '<div class="vfy-evidence-empty">Select a case to load its documents.</div>';
        setActionAvailability(false);
      }

      if (target.closest("#refresh-case-evidence")) scheduleEvidenceRefresh();
    }, true);

    const refreshFromCurrentDetails = () => {
      const currentText = subtitle.textContent || "";
      const match = currentText.match(/Case\s+([0-9a-f-]{36})/i);
      if (match) activeCaseId = match[1];
      if (activeCustomerId && activeCaseId && !detail.classList.contains("d-none")) scheduleEvidenceRefresh();
    };
    const subtitleObserver = new MutationObserver(refreshFromCurrentDetails);
    subtitleObserver.observe(subtitle, { childList: true, subtree: true, characterData: true });
    const visibilityObserver = new MutationObserver(refreshFromCurrentDetails);
    visibilityObserver.observe(detail, { attributes: true, attributeFilter: ["class"] });
    const summary = $("#detail-case-summary");
    if (summary) {
      const summaryObserver = new MutationObserver(() => {
        if (activeCustomerId && activeCaseId && !detail.classList.contains("d-none")) {
          scheduleEvidenceRefresh();
        }
      });
      summaryObserver.observe(summary, { childList: true, subtree: true, characterData: true });
    }

    if (activeCustomerId) {
      const queryCustomerId = activeCustomerId;
      // The existing page loads query-selected customers asynchronously. The observer will
      // load evidence once a case is opened from that customer's case list.
      activeCustomerId = queryCustomerId;
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initialize, { once: true });
  else initialize();
})();
