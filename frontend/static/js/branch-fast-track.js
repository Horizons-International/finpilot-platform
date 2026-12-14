(() => {
  "use strict";

  const API_ROOT = "/api/v1";
  const ROLE = "CUSTOMERONBOARDINGOFFICER";
  const state = {
    token: null,
    user: null,
    customerId: new URLSearchParams(window.location.search).get("customer_id"),
    caseId: null,
    enabled: false,
    maxRiskScore: null,
    riskFactorKeys: [],
    riskAssessment: null,
    fraudCheckComplete: false,
    fraudCheckResults: [],
    fraudCheckError: null,
    busy: false,
  };

  const $ = (selector) => document.querySelector(selector);

  function normalizeRole(value) {
    return String(value || "").trim().toUpperCase().replace(/[ -]+/g, "");
  }

  function collectTokens(value, path, output, depth = 0) {
    if (depth > 5 || value == null) return;
    if (typeof value === "string") {
      const candidate = value.trim();
      try {
        const parsed = JSON.parse(candidate);
        if (parsed && typeof parsed === "object") {
          collectTokens(parsed, path, output, depth + 1);
          return;
        }
      } catch (_) { /* A normal token string is not JSON. */ }
      const lowerPath = path.toLowerCase();
      if (candidate.length >= 24 && !lowerPath.includes("refresh")
          && !lowerPath.includes("id_token")) {
        const score = (lowerPath.includes("access") ? 20 : 0)
          + (lowerPath.includes("token") ? 5 : 0)
          + (candidate.split(".").length === 3 ? 2 : 0);
        output.push({ token: candidate, score });
      }
      return;
    }
    if (Array.isArray(value)) {
      value.forEach((item, index) => collectTokens(item, `${path}[${index}]`, output, depth + 1));
      return;
    }
    if (typeof value === "object") {
      Object.entries(value).forEach(([key, nested]) => {
        if (!/refresh/i.test(key)) collectTokens(nested, `${path}.${key}`, output, depth + 1);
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
    return candidates[0]?.token || null;
  }

  async function apiRequest(path, options = {}) {
    if (!state.token) throw new Error("Your login session was not found. Sign in again.");
    const headers = new Headers(options.headers || {});
    headers.set("Accept", "application/json");
    headers.set("Authorization", `Bearer ${state.token}`);
    if (options.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    let response;
    try {
      response = await fetch(path, {
        ...options,
        headers,
        credentials: "same-origin",
      });
    } catch (_) {
      throw new Error("FinPilot could not reach the API. Check that the backend is running.");
    }
    const body = await response.json().catch(() => null);
    if (!response.ok || body?.success === false) {
      const detail = body?.message || body?.detail || `Request failed (${response.status}).`;
      throw new Error(typeof detail === "string" ? detail : "The request failed.");
    }
    return body?.data ?? null;
  }

  function caseIdFromHeading() {
    const subtitle = $("#detail-case-subtitle")?.textContent || "";
    return subtitle.match(/Case\s+([0-9a-f-]{36})/i)?.[1] || null;
  }

  function ensurePanel() {
    const detail = $("#case-detail");
    if (!detail || $("#branch-fast-track-panel")) return;
    const panel = document.createElement("section");
    panel.id = "branch-fast-track-panel";
    panel.className = "vfy-action-section d-none";
    panel.innerHTML = `
      <h4>Branch fast-track onboarding</h4>
      <p class="vfy-help-text">A branch officer can complete eligible low-risk onboarding without waiting for a separate Compliance step. The API checks the evidence, risk score, customer status and unresolved compliance cases again before finalizing.</p>
      <div class="d-flex flex-wrap gap-2 align-items-center mt-2">
        <button id="branch-fast-track-fraud-check" class="btn btn-outline-primary" type="button">Run document authenticity checks</button>
        <span id="branch-fast-track-fraud-result" class="small" aria-live="polite"></span>
      </div>
      <div class="alert alert-info py-2 small mt-3" id="branch-fast-track-factor-help" role="status"></div>
      <label class="form-label" for="branch-fast-track-risk-factors">Customer risk assessment factors (JSON)</label>
      <textarea id="branch-fast-track-risk-factors" class="form-control font-monospace" rows="5" spellcheck="false" aria-describedby="branch-fast-track-factor-help"></textarea>
      <button id="branch-fast-track-assess" class="btn btn-outline-primary mt-2" type="button">Calculate risk assessment</button>
      <div id="branch-fast-track-risk-result" class="small mt-2" aria-live="polite"></div>
      <hr>
      <label class="form-label" for="branch-fast-track-notes">Onboarding decision notes</label>
      <textarea id="branch-fast-track-notes" class="form-control" rows="3" maxlength="2000" minlength="10" placeholder="Record the checks you completed and why the application qualifies for fast-track processing."></textarea>
      <button id="branch-fast-track-complete" class="btn btn-primary mt-3" type="button" disabled>Complete branch onboarding</button>
      <div id="branch-fast-track-message" class="small mt-3" aria-live="polite"></div>`;
    const evidencePanel = $("#case-evidence-panel");
    if (evidencePanel) evidencePanel.insertAdjacentElement("afterend", panel);
    else detail.appendChild(panel);
    $("#branch-fast-track-fraud-check").addEventListener("click", runDocumentFraudChecks);
    $("#branch-fast-track-assess").addEventListener("click", assessRisk);
    $("#branch-fast-track-complete").addEventListener("click", completeFastTrack);
  }

  function setMessage(message, kind = "muted") {
    const target = $("#branch-fast-track-message");
    if (!target) return;
    target.className = `small mt-3 text-${kind}`;
    target.textContent = message;
  }

  function assessmentIsEligible() {
    return state.riskAssessment?.risk_level === "LOW"
      && Number.isInteger(state.riskAssessment?.risk_score)
      && state.maxRiskScore !== null
      && state.riskAssessment.risk_score <= state.maxRiskScore;
  }

  function resetRiskAssessment() {
    state.riskAssessment = null;
    state.fraudCheckComplete = false;
    state.fraudCheckResults = [];
    state.fraudCheckError = null;
    const factors = $("#branch-fast-track-risk-factors");
    const result = $("#branch-fast-track-risk-result");
    const fraudResult = $("#branch-fast-track-fraud-result");
    if (factors) factors.value = "";
    if (result) result.textContent = "";
    if (fraudResult) fraudResult.textContent = "";
  }

  function renderRiskTemplate() {
    const textarea = $("#branch-fast-track-risk-factors");
    const help = $("#branch-fast-track-factor-help");
    if (!textarea || !help) return;
    const keys = state.riskFactorKeys;
    help.textContent = keys.length
      ? `Enter a value for every configured factor key: ${keys.join(", ")}. Keys must match exactly. The server applies the tenant's active rules; you cannot change the scoring rules.`
      : "No active customer risk-scoring rules are configured. An Administrator must configure the rules and thresholds before this tenant can use fast-track.";
    if (!textarea.value.trim() && keys.length) {
      textarea.value = JSON.stringify(Object.fromEntries(keys.map((key) => [key, null])), null, 2);
    }
  }

  async function refreshPanel() {
    ensurePanel();
    const panel = $("#branch-fast-track-panel");
    if (!panel || !state.user || normalizeRole(state.user.role) !== ROLE) return;
    state.caseId = caseIdFromHeading() || state.caseId;
    if (!state.customerId || !state.caseId) {
      panel.classList.add("d-none");
      return;
    }
    try {
      const policy = await apiRequest(`${API_ROOT}/onboarding/branch-fast-track/policy`);
      state.enabled = policy?.enabled === true;
      state.maxRiskScore = Number.isInteger(policy?.max_risk_score) ? policy.max_risk_score : null;
      state.riskFactorKeys = Array.isArray(policy?.risk_factor_keys)
        ? policy.risk_factor_keys.filter((key) => typeof key === "string")
        : [];
      renderRiskTemplate();

      panel.classList.toggle("d-none", !state.enabled);
      if (!state.enabled) {
        setMessage("Branch fast-track is unavailable. Check the tenant setting and active risk-scoring rules.", "warning");
        return;
      }

      const evidenceReady = $("#case-evidence-gate")?.classList.contains("is-ready") === true;
      const fraudButton = $("#branch-fast-track-fraud-check");
      const assessButton = $("#branch-fast-track-assess");
      const completeButton = $("#branch-fast-track-complete");
      if (fraudButton) fraudButton.disabled = !evidenceReady || state.busy;
      if (assessButton) {
        assessButton.disabled = !evidenceReady || !state.fraudCheckComplete
          || state.busy || !state.riskFactorKeys.length;
      }
      if (completeButton) {
        completeButton.disabled = !evidenceReady || !state.fraudCheckComplete
          || !assessmentIsEligible() || state.busy;
      }

      const result = $("#branch-fast-track-risk-result");
      if (result && state.riskAssessment) {
        result.textContent = `Calculated risk: ${state.riskAssessment.risk_level} (${state.riskAssessment.risk_score}/100).`;
      }
      if (!state.riskFactorKeys.length) {
        setMessage("The tenant needs active risk-scoring rules before this path can be used.", "warning");
      } else if (!evidenceReady) {
        setMessage("Complete and approve the document extraction reviews before fast-track completion.", "warning");
      } else if (state.fraudCheckError) {
        setMessage(state.fraudCheckError, "danger");
      } else if (state.fraudCheckResults.length && !state.fraudCheckComplete) {
        setMessage("One or more documents are flagged for manual review. Route the application to Compliance.", "warning");
      } else if (!state.fraudCheckComplete) {
        setMessage("Run document authenticity checks before calculating risk or completing onboarding.", "muted");
      } else if (!state.riskAssessment) {
        setMessage("Run the customer risk assessment before completing onboarding.", "muted");
      } else if (!assessmentIsEligible()) {
        setMessage("This customer does not meet the configured low-risk threshold. Route the application to Compliance.", "warning");
      } else {
        setMessage(`Fast-track is enabled. Maximum permitted risk score: ${state.maxRiskScore}. The API will recheck all requirements before completion.`, "success");
      }
    } catch (error) {
      panel.classList.add("d-none");
      console.warn("Branch fast-track controls were not initialized:", error.message);
    }
  }

  async function runDocumentFraudChecks() {
    if (state.busy || !state.enabled || !state.customerId) return;
    const button = $("#branch-fast-track-fraud-check");
    state.busy = true;
    state.fraudCheckError = null;
    state.riskAssessment = null;
    const priorRiskResult = $("#branch-fast-track-risk-result");
    if (priorRiskResult) priorRiskResult.textContent = "";
    button.disabled = true;
    button.textContent = "Checking documents…";
    setMessage("Running deterministic document authenticity, consistency and duplicate checks…", "muted");
    try {
      const results = await apiRequest(
        `${API_ROOT}/customers/${encodeURIComponent(state.customerId)}/onboarding/branch-fast-track/analyze-documents`,
        { method: "POST" }
      );
      state.fraudCheckResults = Array.isArray(results) ? results : [];
      state.fraudCheckComplete = state.fraudCheckResults.length > 0
        && state.fraudCheckResults.every((item) => item.status === "COMPLETED"
          && item.risk_level === "LOW" && item.needs_manual_review === false);
      const summary = $("#branch-fast-track-fraud-result");
      const flagged = state.fraudCheckResults.filter((item) => item.needs_manual_review
        || item.status !== "COMPLETED" || item.risk_level !== "LOW").length;
      if (summary) {
        summary.textContent = `${state.fraudCheckResults.length} document(s) checked; ${flagged} flagged.`;
      }
      if (state.fraudCheckComplete) {
        setMessage("Document checks passed. Continue with the customer risk assessment.", "success");
      } else {
        setMessage("One or more documents require manual review. This application must be routed to Compliance.", "warning");
        state.riskAssessment = null;
      }
    } catch (error) {
      state.fraudCheckComplete = false;
      state.fraudCheckResults = [];
      state.fraudCheckError = error.message;
    }
    state.busy = false;
    button.disabled = false;
    button.textContent = "Run document authenticity checks";
    await refreshPanel();
  }

  async function assessRisk() {
    if (state.busy || !state.enabled || !state.customerId) return;
    if (!state.fraudCheckComplete) {
      setMessage("Run and pass document authenticity checks before customer risk scoring.", "warning");
      return;
    }
    let factors;
    try {
      factors = JSON.parse($("#branch-fast-track-risk-factors")?.value || "{}");
    } catch (_) {
      setMessage("Risk factors must be valid JSON.", "warning");
      return;
    }
    if (!factors || typeof factors !== "object" || Array.isArray(factors)) {
      setMessage("Risk factors must be a JSON object.", "warning");
      return;
    }
    const submittedKeys = Object.keys(factors).sort();
    const requiredKeys = [...state.riskFactorKeys].sort();
    if (JSON.stringify(submittedKeys) !== JSON.stringify(requiredKeys)) {
      setMessage("Enter every configured risk factor key exactly once. Review the factor list above.", "warning");
      return;
    }

    const button = $("#branch-fast-track-assess");
    state.busy = true;
    button.disabled = true;
    button.textContent = "Calculating…";
    try {
      const result = await apiRequest(
        `${API_ROOT}/customers/${encodeURIComponent(state.customerId)}/risk-score`,
        {
          method: "POST",
          body: JSON.stringify({
            factors,
            risk_category: "CUSTOMER_ONBOARDING",
            assessment_source: "BRANCH_FAST_TRACK",
          }),
        }
      );
      state.riskAssessment = result;
      $("#branch-fast-track-risk-result").textContent = `Calculated risk: ${result.risk_level} (${result.risk_score}/100).`;
      await refreshPanel();
    } catch (error) {
      state.riskAssessment = null;
      state.busy = false;
      button.disabled = false;
      button.textContent = "Calculate risk assessment";
      setMessage(error.message, "danger");
      return;
    }
    state.busy = false;
    button.disabled = false;
    button.textContent = "Calculate risk assessment";
    await refreshPanel();
  }

  async function completeFastTrack() {
    if (state.busy || !state.enabled || !state.customerId || !state.caseId) return;
    if (!state.fraudCheckComplete) {
      setMessage("Complete document authenticity checks before finishing onboarding.", "warning");
      return;
    }
    if (!assessmentIsEligible()) {
      setMessage("Calculate an eligible low-risk assessment before completing onboarding.", "warning");
      return;
    }
    const notes = $("#branch-fast-track-notes")?.value.trim() || "";
    if (notes.length < 10) {
      setMessage("Enter at least 10 characters explaining the checks you performed.", "warning");
      return;
    }
    const button = $("#branch-fast-track-complete");
    state.busy = true;
    button.disabled = true;
    button.textContent = "Completing onboarding…";
    setMessage("Rechecking risk, evidence and compliance eligibility…", "muted");
    try {
      await apiRequest(
        `${API_ROOT}/customers/${encodeURIComponent(state.customerId)}/onboarding/branch-fast-track/complete`,
        { method: "POST", body: JSON.stringify({ notes }) }
      );
      setMessage("Customer onboarding is complete. The customer status is now VERIFIED.", "success");
      window.setTimeout(() => window.location.reload(), 900);
    } catch (error) {
      setMessage(error.message, "danger");
      state.busy = false;
      button.disabled = false;
      button.textContent = "Complete branch onboarding";
    }
  }

  async function initialize() {
    state.token = findAccessToken();
    if (!state.token) return;
    try {
      state.user = await apiRequest(`${API_ROOT}/me`);
      if (normalizeRole(state.user?.role) !== ROLE) return;
      ensurePanel();
      const detailTarget = $("#case-detail");
      const subtitleTarget = $("#detail-case-subtitle");
      const detailObserver = new MutationObserver(refreshPanel);
      const subtitleObserver = new MutationObserver(() => {
        state.caseId = caseIdFromHeading() || state.caseId;
        resetRiskAssessment();
        refreshPanel();
      });
      if (detailTarget) detailObserver.observe(detailTarget, {
        attributes: true, attributeFilter: ["class"],
      });
      if (subtitleTarget) subtitleObserver.observe(subtitleTarget, {
        childList: true, subtree: true, characterData: true,
      });
      const evidenceGate = $("#case-evidence-gate");
      if (evidenceGate) {
        new MutationObserver(refreshPanel).observe(evidenceGate, {
          attributes: true, childList: true, subtree: true, characterData: true,
        });
      }
      document.addEventListener("click", (event) => {
        const target = event.target instanceof Element ? event.target : null;
        if (!target) return;
        const selected = target.closest("[data-select-customer]");
        const opened = target.closest("[data-open-case]");
        const queued = target.closest("[data-open-queue-case]");
        if (selected) {
          state.customerId = selected.dataset.selectCustomer || state.customerId;
          state.caseId = null;
          resetRiskAssessment();
        }
        if (opened) {
          state.caseId = opened.dataset.openCase || state.caseId;
          resetRiskAssessment();
        }
        if (queued) {
          state.customerId = queued.dataset.openQueueCase || state.customerId;
          state.caseId = queued.dataset.caseId || state.caseId;
          resetRiskAssessment();
        }
        if (selected || opened || queued) window.setTimeout(refreshPanel, 150);
      }, true);
      state.caseId = caseIdFromHeading();
      await refreshPanel();
    } catch (error) {
      console.warn("Branch fast-track controls were not initialized:", error.message);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialize, { once: true });
  } else {
    initialize();
  }
})();
