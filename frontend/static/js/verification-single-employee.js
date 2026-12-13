(() => {
  "use strict";

  const API_ROOT = "/api/v1";
  const MANAGER_ROLES = new Set(["ADMINISTRATOR", "COMPLIANCE_OFFICER"]);
  const state = {
    token: null,
    user: null,
    enabled: false,
    customerId: new URLSearchParams(window.location.search).get("customer_id"),
    caseId: null,
    caseRecord: null,
    requestSequence: 0,
  };

  const $ = (selector) => document.querySelector(selector);
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);

  function normalizeRole(role) {
    return String(role || "").trim().toUpperCase().replace(/[ -]+/g, "_");
  }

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
      } catch (_) { /* A normal token string is not JSON. */ }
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

  function findAccessToken() {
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

  async function apiRequest(path, options = {}) {
    const token = state.token || findAccessToken();
    if (!token) throw new Error("Your login session was not found. Sign in again and reopen Verification.");

    const headers = new Headers(options.headers || {});
    headers.set("Accept", "application/json");
    headers.set("Authorization", `Bearer ${token}`);
    if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }

    let response;
    try {
      response = await fetch(path.startsWith("/") ? path : `${API_ROOT}${path}`, {
        ...options,
        headers,
        credentials: "same-origin",
      });
    } catch (_) {
      throw new Error("FinPilot could not reach the API. Check that the backend is running.");
    }

    const payload = await response.json().catch(() => null);
    if (!response.ok || payload?.success === false) {
      const detail = payload?.message || payload?.detail || `Request failed (${response.status}).`;
      throw new Error(typeof detail === "string" ? detail : "The verification request failed.");
    }
    return payload?.data ?? null;
  }

  function setMessage(message, kind = "muted") {
    const target = $("#single-employee-message");
    if (!target) return;
    target.className = `small mt-3 text-${kind}`;
    target.textContent = message;
  }

  function showGlobalError(message) {
    const alert = $("#page-alert");
    if (!alert) return;
    alert.className = "alert alert-danger";
    alert.textContent = message;
    alert.classList.remove("d-none");
  }

  function evidenceIsReady() {
    return $("#case-evidence-gate")?.classList.contains("is-ready") === true;
  }

  function readCaseIdFromHeading() {
    const text = $("#detail-case-subtitle")?.textContent || "";
    return text.match(/Case\s+([0-9a-f-]{36})/i)?.[1] || null;
  }

  function insertControls() {
    const assignButton = $("#assign-case");
    if (assignButton && !$("#assign-to-self")) {
      const button = document.createElement("button");
      button.type = "button";
      button.id = "assign-to-self";
      button.className = "btn btn-outline-primary";
      button.textContent = "Assign to me";
      button.hidden = true;
      button.disabled = true;
      assignButton.insertAdjacentElement("afterend", button);
      button.addEventListener("click", assignToSelf);
    }

    const detail = $("#case-detail");
    if (!detail || $("#single-employee-review-panel")) return;
    const panel = document.createElement("section");
    panel.id = "single-employee-review-panel";
    panel.className = "vfy-action-section d-none";
    panel.innerHTML = `
      <h4>Single-employee verification</h4>
      <p class="vfy-help-text">You are both the onboarding operator and the assigned case decision-maker. Your assignment and final decision are recorded under your account.</p>
      <div id="single-employee-controls"></div>
      <div id="single-employee-message" class="small mt-3" aria-live="polite"></div>`;
    const managerActions = $("#manager-actions");
    if (managerActions) managerActions.insertAdjacentElement("afterend", panel);
    else detail.appendChild(panel);
  }

  function updateCaseSummary(record) {
    const summary = $("#detail-case-summary");
    if (!summary || !record) return;
    for (const item of summary.querySelectorAll(".vfy-detail-item")) {
      const label = item.querySelector("span")?.textContent?.trim().toLowerCase();
      const value = item.querySelector("strong");
      if (!value) continue;
      if (label === "status" && value.textContent !== record.status) {
        value.textContent = record.status;
      }
      if (label === "assigned reviewer") {
        const assigned = record.assigned_to || "Unassigned";
        if (value.textContent !== assigned) value.textContent = assigned;
      }
    }
  }

  function renderControls() {
    insertControls();
    const role = normalizeRole(state.user?.role);
    const isManager = MANAGER_ROLES.has(role);
    const record = state.caseRecord;
    const assignedToSelf = Boolean(record && record.assigned_to === state.user?.id);
    const ready = evidenceIsReady();
    const selfAssignButton = $("#assign-to-self");
    const panel = $("#single-employee-review-panel");
    const target = $("#single-employee-controls");

    if (selfAssignButton) {
      const canAssign = state.enabled && isManager && record?.status === "PENDING" && !assignedToSelf;
      selfAssignButton.hidden = !canAssign;
      selfAssignButton.disabled = !ready;
      selfAssignButton.title = ready
        ? "Assign this pending verification case to your own account."
        : "Approve all attached document extractions before assigning this case.";
    }

    const canSelfReview = state.enabled && isManager && assignedToSelf;
    if (!panel || !target) return;
    panel.classList.toggle("d-none", !canSelfReview);
    if (!canSelfReview) {
      target.innerHTML = "";
      return;
    }

    if (record.status === "PENDING") {
      target.innerHTML = `
        <p class="vfy-help-text">All attached document extractions must remain approved before you start the case-level assessment.</p>
        <button class="btn btn-primary" id="single-employee-start" type="button" ${ready ? "" : "disabled"}>Start verification review</button>`;
      $("#single-employee-start").addEventListener("click", startReview);
      if (!ready) setMessage("The document evidence is not ready. Refresh evidence after approving every document extraction.", "warning");
      else setMessage("This case is assigned to you and is ready for your review.", "muted");
      return;
    }

    if (record.status === "UNDER_REVIEW") {
      target.innerHTML = `
        <form id="single-employee-decision-form">
          <div class="row g-3">
            <div class="col-md-5">
              <label class="form-label" for="single-employee-decision">Verification decision</label>
              <select id="single-employee-decision" class="form-select" required>
                <option value="APPROVE">Approve</option>
                <option value="REJECT">Reject</option>
                <option value="REQUEST_MORE_INFORMATION">Request more information</option>
              </select>
            </div>
            <div class="col-12">
              <label class="form-label" for="single-employee-notes">Review notes <span class="text-muted">(optional)</span></label>
              <textarea id="single-employee-notes" class="form-control" rows="3" maxlength="2000" placeholder="Record the evidence assessed and the reason for your decision."></textarea>
            </div>
          </div>
          <button class="btn btn-primary mt-3" type="submit" ${ready ? "" : "disabled"}>Submit final decision</button>
        </form>`;
      $("#single-employee-decision-form").addEventListener("submit", submitDecision);
      if (!ready) setMessage("The current document evidence is no longer ready. A new extraction must be reviewed before deciding.", "warning");
      else setMessage("Review the attached evidence, then submit one case-level decision.", "muted");
      return;
    }

    target.innerHTML = `<p class="vfy-help-text">This case has reached status <strong>${escapeHtml(record.status)}</strong>. No further review action is available.</p>`;
    setMessage("Your decision is recorded in the verification review history.", "success");
  }

  async function refreshCaseContext() {
    const sequence = ++state.requestSequence;
    const detail = $("#case-detail");
    if (!detail || detail.classList.contains("d-none")) return;
    state.caseId = readCaseIdFromHeading() || state.caseId;
    if (!state.customerId || !state.caseId || !state.user) return;

    try {
      const cases = await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customerId)}/verification-cases`);
      if (sequence !== state.requestSequence) return;
      state.caseRecord = (Array.isArray(cases) ? cases : []).find((item) => item.id === state.caseId) || null;
      updateCaseSummary(state.caseRecord);
      renderControls();
    } catch (error) {
      if (sequence !== state.requestSequence) return;
      const target = $("#single-employee-controls");
      if (target) target.textContent = error.message;
    }
  }

  async function assignToSelf() {
    const button = $("#assign-to-self");
    const record = state.caseRecord;
    if (!record || !state.customerId || !state.enabled) return;
    button.disabled = true;
    const oldText = button.textContent;
    button.textContent = "Assigning…";
    try {
      await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customerId)}/verification-cases/${encodeURIComponent(record.id)}/assignment`, {
        method: "PATCH",
        body: JSON.stringify({ assigned_to: state.user.id }),
      });
      setMessage("The case is now assigned to you. You can start its verification review.", "success");
      await refreshCaseContext();
      $("#refresh-queue")?.click();
    } catch (error) {
      showGlobalError(error.message);
      button.disabled = false;
    } finally {
      button.textContent = oldText;
    }
  }

  async function startReview() {
    const button = $("#single-employee-start");
    if (!state.caseRecord || !state.customerId || !button) return;
    button.disabled = true;
    button.textContent = "Starting…";
    try {
      await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customerId)}/verification-cases/${encodeURIComponent(state.caseRecord.id)}/reviews/start`, {
        method: "POST",
      });
      setMessage("Verification review started. Record your final decision when ready.", "success");
      await refreshCaseContext();
    } catch (error) {
      setMessage(error.message, "danger");
      button.disabled = false;
      button.textContent = "Start verification review";
    }
  }

  async function submitDecision(event) {
    event.preventDefault();
    const form = $("#single-employee-decision-form");
    const button = form?.querySelector("button[type='submit']");
    if (!button || !state.caseRecord || !state.customerId) return;
    const decision = $("#single-employee-decision").value;
    const notes = $("#single-employee-notes").value.trim();
    button.disabled = true;
    button.textContent = "Submitting…";
    try {
      await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customerId)}/verification-cases/${encodeURIComponent(state.caseRecord.id)}/reviews`, {
        method: "POST",
        body: JSON.stringify({ decision, notes: notes || null }),
      });
      setMessage(`Decision recorded: ${decision.replaceAll("_", " ")}.`, "success");
      await refreshCaseContext();
      $("#refresh-queue")?.click();
      $("#refresh-cases")?.click();
    } catch (error) {
      setMessage(error.message, "danger");
      button.disabled = false;
      button.textContent = "Submit final decision";
    }
  }

  function initializeObservers() {
    insertControls();
    const subtitle = $("#detail-case-subtitle");
    const summary = $("#detail-case-summary");
    const detail = $("#case-detail");
    const evidenceGate = $("#case-evidence-gate");

    const observer = new MutationObserver(() => {
      const caseId = readCaseIdFromHeading();
      if (caseId && caseId !== state.caseId) state.caseId = caseId;
      if (caseId && state.user && state.customerId && !detail.classList.contains("d-none")) {
        refreshCaseContext();
      }
    });
    if (subtitle) observer.observe(subtitle, { childList: true, subtree: true, characterData: true });
    if (summary) observer.observe(summary, { childList: true, subtree: true, characterData: true });
    if (detail) observer.observe(detail, { attributes: true, attributeFilter: ["class"] });
    if (evidenceGate) observer.observe(evidenceGate, { attributes: true, childList: true, subtree: true, characterData: true });

    document.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      const selected = target.closest("[data-select-customer]");
      const queueCase = target.closest("[data-open-queue-case]");
      const customerCase = target.closest("[data-open-case]");
      if (selected) {
        state.customerId = selected.dataset.selectCustomer || state.customerId;
        state.caseId = null;
        state.caseRecord = null;
      }
      if (queueCase) {
        state.customerId = queueCase.dataset.openQueueCase || state.customerId;
        state.caseId = queueCase.dataset.caseId || state.caseId;
      }
      if (customerCase) state.caseId = customerCase.dataset.openCase || state.caseId;
      if (target.closest("#clear-customer")) {
        state.customerId = null;
        state.caseId = null;
        state.caseRecord = null;
      }
      if (selected || queueCase || customerCase) {
        window.setTimeout(refreshCaseContext, 120);
      }
    }, true);
  }

  async function initialize() {
    state.token = findAccessToken();
    if (!state.token) return;
    try {
      const [user, policy] = await Promise.all([
        apiRequest(`${API_ROOT}/me`),
        apiRequest(`${API_ROOT}/verification-cases/workflow-policy`),
      ]);
      state.user = user;
      state.enabled = policy?.single_employee_mode_enabled === true;
      initializeObservers();
      if (state.enabled && MANAGER_ROLES.has(normalizeRole(user.role))) {
        const notice = document.createElement("div");
        notice.className = "alert alert-info";
        notice.setAttribute("role", "status");
        notice.textContent = "Single-employee mode is enabled. You can assign a pending case to yourself and complete the case-level verification decision. Document evidence checks and audit logging remain active.";
        const pageAlert = $("#page-alert");
        if (pageAlert) pageAlert.insertAdjacentElement("afterend", notice);
      }
      if (state.customerId) {
        const currentCase = readCaseIdFromHeading();
        if (currentCase) state.caseId = currentCase;
      }
      renderControls();
    } catch (error) {
      // Keep the existing two-person verification UI working if the optional policy
      // endpoint is not available during a partially applied deployment.
      console.warn("Single-employee verification controls were not initialized:", error);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialize, { once: true });
  } else {
    initialize();
  }
})();
