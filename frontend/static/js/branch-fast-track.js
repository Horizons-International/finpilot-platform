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
    riskFactors: [],
    unsupportedFactorKeys: [],
    policyVersion: null,
    riskAssessment: null,
    fraudCheckComplete: false,
    fraudCheckResults: [],
    fraudCheckError: null,
    exceptionEscalationCreated: false,
    busy: false,
  };

  const $ = (selector) => document.querySelector(selector);

  function normalizeRole(value) {
    return String(value || "")
      .trim()
      .toUpperCase()
      .replace(/[ -]+/g, "");
  }

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function operatorLabel(value) {
    const labels = {
      EQUALS: "Equals",
      NOT_EQUALS: "Not equals",
      IN: "In",
      NOT_IN: "Not in",
      GREATER_THAN: "Greater than",
      GREATER_THAN_OR_EQUAL: "Greater than or equal",
      LESS_THAN: "Less than",
      LESS_THAN_OR_EQUAL: "Less than or equal",
      EXISTS: "Exists",
      NOT_EXISTS: "Does not exist",
    };
    return labels[value] || value || "";
  }

  function formatExpectedValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (Array.isArray(value)) {
      return value
        .map((item) =>
          typeof item === "object" && item !== null
            ? JSON.stringify(item)
            : String(item)
        )
        .join(", ");
    }
    if (typeof value === "object") return JSON.stringify(value);
    if (typeof value === "boolean") return value ? "true" : "false";
    return String(value);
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
      } catch (_) {
        /* A normal token string is not JSON. */
      }

      const lowerPath = path.toLowerCase();
      if (
        candidate.length >= 24 &&
        !lowerPath.includes("refresh") &&
        !lowerPath.includes("id_token")
      ) {
        const score =
          (lowerPath.includes("access") ? 20 : 0) +
          (lowerPath.includes("token") ? 5 : 0) +
          (candidate.split(".").length === 3 ? 2 : 0);
        output.push({ token: candidate, score });
      }
      return;
    }

    if (Array.isArray(value)) {
      value.forEach((item, index) =>
        collectTokens(item, `${path}[${index}]`, output, depth + 1)
      );
      return;
    }

    if (typeof value === "object") {
      Object.entries(value).forEach(([key, nested]) => {
        if (!/refresh/i.test(key)) {
          collectTokens(nested, `${path}.${key}`, output, depth + 1);
        }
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
    if (!state.token) {
      throw new Error("Your login session was not found. Sign in again.");
    }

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
      throw new Error(
        "FinPilot could not reach the API. Check that the backend is running."
      );
    }

    const body = await response.json().catch(() => null);

    if (!response.ok || body?.success === false) {
      const detail =
        body?.message || body?.detail || `Request failed (${response.status}).`;
      throw new Error(
        typeof detail === "string" ? detail : "The request failed."
      );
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
      <div class="section-heading">
        <div>
          <p class="eyebrow mb-1">BRANCH FAST-TRACK</p>
          <h3 class="mb-1">Independent onboarding completion and exception handling</h3>
          <p class="text-secondary mb-0">
            For eligible low-risk customers, the onboarding officer can complete
            the remaining steps here. The API rechecks approved evidence,
            authenticity results, risk and compliance status before finalizing.
          </p>
        </div>
      </div>

      <div id="branch-fast-track-controls">
        <div class="mb-3">
          <button id="branch-fast-track-fraud-check" class="btn btn-outline-primary" type="button">
            Run document authenticity checks
          </button>
          <div id="branch-fast-track-fraud-result" class="small mt-2"></div>
        </div>

        <div class="mb-3">
          <label class="form-label fw-semibold">Customer risk assessment</label>
          <div id="branch-fast-track-risk-factors" class="border rounded-3 p-3 bg-light small"></div>
          <div id="branch-fast-track-factor-help" class="form-text"></div>
          <button id="branch-fast-track-assess" class="btn btn-primary mt-2" type="button">
            Calculate risk assessment
          </button>
          <div id="branch-fast-track-risk-result" class="mt-2"></div>
        </div>

        <div class="mb-3">
          <label for="branch-fast-track-notes" class="form-label fw-semibold">
            Onboarding decision notes
          </label>
          <textarea
            id="branch-fast-track-notes"
            class="form-control"
            rows="3"
            maxlength="2000"
            placeholder="Explain the checks you performed."
          ></textarea>
          <button id="branch-fast-track-complete" class="btn btn-success mt-2" type="button">
            Complete independent onboarding
          </button>
        </div>
      </div>

      <div id="branch-fast-track-message" class="small mt-3 text-muted"></div>

      <hr>

      <h5>Send an exception for review</h5>
      <p class="text-secondary small">
        Use this when identity evidence needs independent assessment or a
        compliance concern is present. Identity exceptions are assigned to an
        active Reviewer. Fraud, possible sanctions, elevated-risk and
        source-of-funds exceptions also create a Compliance case and notify
        active Compliance Officers. The customer remains unverified while the
        case is awaiting review.
      </p>

      <div class="mb-2">
        <label for="branch-fast-track-escalation-type" class="form-label">
          Exception category
        </label>
        <select id="branch-fast-track-escalation-type" class="form-select">
          <option value="IDENTITY_DOCUMENT_MISMATCH">
            Identity document mismatch — Reviewer
          </option>
          <option value="UNCLEAR_IDENTITY_VERIFICATION">
            Unclear identity verification — Reviewer
          </option>
          <option value="SUSPECTED_DOCUMENT_FRAUD">
            Suspected document fraud — Reviewer and Compliance
          </option>
          <option value="POSSIBLE_SANCTIONS_MATCH">
            Possible sanctions match — Reviewer and Compliance
          </option>
          <option value="HIGH_RISK_CUSTOMER">
            High-risk customer — Reviewer and Compliance
          </option>
          <option value="UNUSUAL_SOURCE_OF_FUNDS">
            Unusual source of funds — Reviewer and Compliance
          </option>
        </select>
      </div>

      <div class="mb-2">
        <label for="branch-fast-track-escalation-reason" class="form-label">
          Reason for escalation
        </label>
        <textarea
          id="branch-fast-track-escalation-reason"
          class="form-control"
          rows="3"
          maxlength="2000"
          placeholder="Describe why this case needs review."
        ></textarea>
        <div class="form-text">
          Missing or incomplete information should be corrected by the
          onboarding officer before escalation.
        </div>
      </div>

      <button id="branch-fast-track-escalate" class="btn btn-warning" type="button">
        Send for Review
      </button>
      <div id="branch-fast-track-escalation-message" class="small mt-2 text-muted"></div>
    `;

    const evidencePanel = $("#case-evidence-panel");
    if (evidencePanel) {
      evidencePanel.insertAdjacentElement("afterend", panel);
    } else {
      detail.appendChild(panel);
    }

    $("#branch-fast-track-fraud-check").addEventListener(
      "click",
      runDocumentFraudChecks
    );
    $("#branch-fast-track-assess").addEventListener("click", assessRisk);
    $("#branch-fast-track-complete").addEventListener(
      "click",
      completeFastTrack
    );
    $("#branch-fast-track-escalate").addEventListener("click", sendForReview);
    $("#branch-fast-track-escalation-reason").addEventListener(
      "input",
      updateEscalationButton
    );
  }

  function setMessage(message, kind = "muted") {
    const target = $("#branch-fast-track-message");
    if (!target) return;
    target.className = `small mt-3 text-${kind}`;
    target.textContent = message;
  }

  function setEscalationMessage(message, kind = "muted") {
    const target = $("#branch-fast-track-escalation-message");
    if (!target) return;
    target.className = `small mt-2 text-${kind}`;
    target.textContent = message;
  }

  function updateEscalationButton() {
    const button = $("#branch-fast-track-escalate");
    const reason =
      $("#branch-fast-track-escalation-reason")?.value.trim() || "";

    if (button) {
      button.disabled =
        state.busy ||
        state.exceptionEscalationCreated ||
        reason.length < 10 ||
        !state.customerId ||
        !state.caseId;
    }
  }

  function assessmentIsEligible() {
    return (
      state.riskAssessment?.risk_level === "LOW" &&
      Number.isInteger(state.riskAssessment?.risk_score) &&
      state.maxRiskScore !== null &&
      state.riskAssessment.risk_score <= state.maxRiskScore
    );
  }

  function resetRiskAssessment() {
    state.riskAssessment = null;
    state.fraudCheckComplete = false;
    state.fraudCheckResults = [];
    state.fraudCheckError = null;

    const result = $("#branch-fast-track-risk-result");
    const fraudResult = $("#branch-fast-track-fraud-result");

    if (result) result.innerHTML = "";
    if (fraudResult) fraudResult.textContent = "";
  }

  function renderRiskResult() {
    const target = $("#branch-fast-track-risk-result");
    if (!target) return;

    if (!state.riskAssessment) {
      target.innerHTML = "";
      return;
    }

    const assessment = state.riskAssessment;
    const rules = Array.isArray(assessment.applied_rules)
      ? assessment.applied_rules
      : [];
    const level = String(assessment.risk_level || "");
    const alertClass = level === "LOW" ? "success" : "warning";

    let html = `
      <div class="alert alert-${alertClass} mb-0" role="status">
        <strong>Calculated risk: ${escapeHtml(level)}</strong>
        (${escapeHtml(assessment.risk_score)}/100)
    `;

    if (rules.length) {
      html += `<ul class="mb-0 mt-2 small">`;
      rules.forEach((rule) => {
        const label = rule.label || rule.factor_key || "Rule";
        const conditionParts = [];

        if (rule.operator) {
          conditionParts.push(operatorLabel(rule.operator));
        }
        if (rule.expected_value !== null && rule.expected_value !== undefined) {
          conditionParts.push(formatExpectedValue(rule.expected_value));
        }

        const condition = conditionParts.length
          ? ` — ${conditionParts.join(" ")}`
          : "";
        const description = rule.description
          ? `<div class="text-secondary">${escapeHtml(rule.description)}</div>`
          : "";

        html += `
          <li>
            <strong>${escapeHtml(label)}</strong>${escapeHtml(condition)}
            — +${escapeHtml(rule.score_points)} points
            ${description}
          </li>
        `;
      });
      html += `</ul>`;
    } else {
      html += `
        <div class="small mt-1">
          No configured rule matched this customer.
        </div>
      `;
    }

    html += `</div>`;
    target.innerHTML = html;
  }

  function renderRiskFactors() {
    const container = $("#branch-fast-track-risk-factors");
    const help = $("#branch-fast-track-factor-help");
    if (!container || !help) return;

    const factors = Array.isArray(state.riskFactors)
      ? state.riskFactors
      : [];

    if (!factors.length) {
      container.innerHTML = `
        <div class="text-secondary">
          No active risk factors are configured for this tenant.
        </div>
      `;
      help.textContent =
        "An Administrator must configure risk-scoring rules before independent completion can be used.";
      return;
    }

    container.innerHTML = factors
      .map((factor) => {
        const label = factor.label || factor.factor_key || "Risk factor";
        const key = factor.factor_key || "";
        const description = factor.description || "";
        const meta = [
          factor.data_type ? `Type: ${factor.data_type}` : "",
          factor.source ? `Source: ${factor.source}` : "",
        ]
          .filter(Boolean)
          .join(" · ");

        const legacy =
          factor.deprecated === true ||
          factor.selectable_for_new_rules === false;

        return `
          <div class="pb-2 mb-2 border-bottom last:border-0 last:pb-0 last:mb-0">
            <div class="d-flex flex-wrap align-items-center gap-2">
              <strong>${escapeHtml(label)}</strong>
              <code>${escapeHtml(key)}</code>
              ${
                legacy
                  ? '<span class="badge text-bg-danger">Legacy</span>'
                  : ""
              }
            </div>
            ${
              description
                ? `<div class="text-secondary mt-1">${escapeHtml(description)}</div>`
                : ""
            }
            ${
              meta
                ? `<div class="text-secondary mt-1">${escapeHtml(meta)}</div>`
                : ""
            }
          </div>
        `;
      })
      .join("");

    if (state.unsupportedFactorKeys.length) {
      help.textContent =
        "Branch fast-track is blocked by unsupported active factor(s): " +
        state.unsupportedFactorKeys.join(", ") +
        ". Deactivate them and replace them with supported catalogue factors.";
    } else {
      help.textContent =
        "FinPilot derives these values from customer records. Review the list, then run the assessment. You do not enter factor values manually.";
    }
  }

  async function refreshPanel() {
    ensurePanel();

    const panel = $("#branch-fast-track-panel");
    if (
      !panel ||
      !state.user ||
      normalizeRole(state.user.role) !== ROLE
    ) {
      return;
    }

    state.caseId = caseIdFromHeading() || state.caseId;
    if (!state.customerId || !state.caseId) {
      panel.classList.add("d-none");
      return;
    }

    panel.classList.remove("d-none");

    const fastTrackControls = $("#branch-fast-track-controls");
    updateEscalationButton();

    try {
      const policy = await apiRequest(
        `${API_ROOT}/onboarding/branch-fast-track/policy`
      );

      state.enabled = policy?.enabled === true;
      state.maxRiskScore = Number.isInteger(policy?.max_risk_score)
        ? policy.max_risk_score
        : null;
      state.riskFactorKeys = Array.isArray(policy?.risk_factor_keys)
        ? policy.risk_factor_keys.filter((key) => typeof key === "string")
        : [];
      state.riskFactors = Array.isArray(policy?.risk_factors)
        ? policy.risk_factors
        : [];
      state.unsupportedFactorKeys = Array.isArray(
        policy?.unsupported_factor_keys
      )
        ? policy.unsupported_factor_keys.filter(
            (key) => typeof key === "string"
          )
        : [];
      state.policyVersion =
        typeof policy?.policy_version === "string"
          ? policy.policy_version
          : null;

      renderRiskFactors();

      if (fastTrackControls) {
        fastTrackControls.classList.toggle("d-none", !state.enabled);
      }

      updateEscalationButton();

      if (!state.enabled) {
        if (state.unsupportedFactorKeys.length) {
          setMessage(
            "Independent onboarding completion is unavailable because active risk rules contain unsupported factors: " +
              state.unsupportedFactorKeys.join(", ") +
              ". Deactivate those rules and replace them with supported catalogue factors.",
            "warning"
          );
        } else {
          setMessage(
            "Independent onboarding completion is not enabled for this tenant. You can still send identity and compliance exceptions for review.",
            "warning"
          );
        }
        return;
      }

      const evidenceReady =
        $("#case-evidence-gate")?.classList.contains("is-ready") === true;
      const fraudButton = $("#branch-fast-track-fraud-check");
      const assessButton = $("#branch-fast-track-assess");
      const completeButton = $("#branch-fast-track-complete");

      if (fraudButton) {
        fraudButton.disabled = !evidenceReady || state.busy;
      }

      if (assessButton) {
        assessButton.disabled =
          !evidenceReady ||
          !state.fraudCheckComplete ||
          state.busy ||
          !state.riskFactorKeys.length ||
          state.unsupportedFactorKeys.length > 0;
      }

      if (completeButton) {
        completeButton.disabled =
          !evidenceReady ||
          !state.fraudCheckComplete ||
          !assessmentIsEligible() ||
          state.busy;
      }

      if (state.riskAssessment) {
        renderRiskResult();
      }

      if (!state.riskFactorKeys.length) {
        setMessage(
          "The tenant needs active risk-scoring rules before this path can be used.",
          "warning"
        );
      } else if (state.unsupportedFactorKeys.length) {
        setMessage(
          "Branch fast-track is blocked by unsupported active risk factor(s): " +
            state.unsupportedFactorKeys.join(", ") +
            ".",
          "warning"
        );
      } else if (!evidenceReady) {
        setMessage(
          "Complete and approve the document extraction reviews before independent completion.",
          "warning"
        );
      } else if (state.fraudCheckError) {
        setMessage(state.fraudCheckError, "danger");
      } else if (
        state.fraudCheckResults.length &&
        !state.fraudCheckComplete
      ) {
        setMessage(
          "A document check requires manual review. Send the case to a Reviewer or raise a Compliance case below.",
          "warning"
        );
      } else if (!state.fraudCheckComplete) {
        setMessage(
          "Run document authenticity checks before calculating risk or completing onboarding.",
          "muted"
        );
      } else if (!state.riskAssessment) {
        setMessage(
          "Run the customer risk assessment before completing onboarding.",
          "muted"
        );
      } else if (!assessmentIsEligible()) {
        setMessage(
          "This customer does not meet the configured low-risk threshold. Send this exception for review below.",
          "warning"
        );
      } else {
        setMessage(
          `Independent completion is enabled. Maximum permitted risk score: ${state.maxRiskScore}. The API will recheck eligibility before finalizing.`,
          "success"
        );
      }
    } catch (error) {
      state.enabled = false;
      if (fastTrackControls) {
        fastTrackControls.classList.add("d-none");
      }
      panel.classList.remove("d-none");
      setMessage(
        "Independent onboarding completion policy could not be loaded. You can still send the verification case to a Reviewer or raise a Compliance case below.",
        "warning"
      );
      console.warn(
        "Independent onboarding controls were not initialized:",
        error.message
      );
    }

    updateEscalationButton();
  }

  async function runDocumentFraudChecks() {
    if (state.busy || !state.enabled || !state.customerId) return;

    const button = $("#branch-fast-track-fraud-check");
    state.busy = true;
    state.fraudCheckError = null;
    state.riskAssessment = null;
    renderRiskResult();

    button.disabled = true;
    button.textContent = "Checking documents…";

    setMessage(
      "Running deterministic document authenticity, consistency and duplicate checks…",
      "muted"
    );

    try {
      const results = await apiRequest(
        `${API_ROOT}/customers/${encodeURIComponent(
          state.customerId
        )}/onboarding/branch-fast-track/analyze-documents`,
        { method: "POST" }
      );

      state.fraudCheckResults = Array.isArray(results) ? results : [];
      state.fraudCheckComplete =
        state.fraudCheckResults.length > 0 &&
        state.fraudCheckResults.every(
          (item) =>
            item.status === "COMPLETED" &&
            item.risk_level === "LOW" &&
            item.needs_manual_review === false
        );

      const summary = $("#branch-fast-track-fraud-result");
      const flagged = state.fraudCheckResults.filter(
        (item) =>
          item.needs_manual_review ||
          item.status !== "COMPLETED" ||
          item.risk_level !== "LOW"
      ).length;

      if (summary) {
        summary.textContent = `${state.fraudCheckResults.length} document(s) checked; ${flagged} flagged.`;
      }

      if (state.fraudCheckComplete) {
        setMessage(
          "Document checks passed. Continue with the customer risk assessment.",
          "success"
        );
      } else {
        setMessage(
          "One or more documents require manual review. Send the case to a Reviewer or raise a Compliance case using the exception actions below.",
          "warning"
        );
        state.riskAssessment = null;
        renderRiskResult();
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
      setMessage(
        "Run and pass document authenticity checks before customer risk scoring.",
        "warning"
      );
      return;
    }

    if (state.unsupportedFactorKeys.length) {
      setMessage(
        "Branch fast-track is blocked by unsupported active risk factor(s): " +
          state.unsupportedFactorKeys.join(", ") +
          ".",
        "warning"
      );
      return;
    }

    if (!state.riskFactorKeys.length) {
      setMessage(
        "The tenant has no active risk-scoring rules. An Administrator must configure them first.",
        "warning"
      );
      return;
    }

    const button = $("#branch-fast-track-assess");
    state.busy = true;
    button.disabled = true;
    button.textContent = "Calculating…";

    try {
      /*
       * For a Customer Onboarding Officer, FinPilot ignores submitted values
       * and rebuilds every factor from tenant-scoped records. Only the active
       * factor keys are required here.
       */
      const factors = Object.fromEntries(
        state.riskFactorKeys.map((key) => [key, null])
      );

      const result = await apiRequest(
        `${API_ROOT}/customers/${encodeURIComponent(
          state.customerId
        )}/risk-score`,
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
      renderRiskResult();
      await refreshPanel();
    } catch (error) {
      state.riskAssessment = null;
      renderRiskResult();

      const stalePolicy =
        /must exactly match|not configured:|missing:/i.test(
          error.message || ""
        );

      if (stalePolicy) {
        await refreshPanel();
        setMessage(
          "The tenant's risk rules changed while this form was open. Review the updated factor list and run the assessment again.",
          "warning"
        );
      } else {
        setMessage(error.message, "danger");
      }
    } finally {
      state.busy = false;
      if (button) {
        button.disabled = false;
        button.textContent = "Calculate risk assessment";
      }
    }
  }

  async function sendForReview() {
    if (state.busy || !state.customerId || !state.caseId) return;

    const reason =
      $("#branch-fast-track-escalation-reason")?.value.trim() || "";
    if (reason.length < 10) {
      setEscalationMessage(
        "Enter at least 10 characters describing the exception.",
        "warning"
      );
      return;
    }

    const button = $("#branch-fast-track-escalate");
    state.busy = true;
    button.disabled = true;
    button.textContent = "Sending for review…";

    setEscalationMessage(
      "Assigning the identity case to an active Reviewer and creating any required Compliance case…",
      "muted"
    );

    try {
      const result = await apiRequest(
        `${API_ROOT}/customers/${encodeURIComponent(
          state.customerId
        )}/onboarding/branch-fast-track/escalate`,
        {
          method: "POST",
          body: JSON.stringify({
            verification_case_id: state.caseId,
            exception_type: $("#branch-fast-track-escalation-type").value,
            reason,
          }),
        }
      );

      state.exceptionEscalationCreated = true;

      const complianceMessage = result?.compliance_case_id
        ? ` Compliance case ${result.compliance_case_id} was created; ${Number(
            result.notified_compliance_users || 0
          )} active Compliance Officer(s) notified.`
        : "";

      setEscalationMessage(
        `Verification case ${
          result?.verification_case_id || state.caseId
        } was assigned to Reviewer ${
          result?.assigned_reviewer_id || ""
        }.${complianceMessage} The customer remains unverified while review is pending.`,
        "success"
      );

      button.textContent = "Sent for Review";
      button.disabled = true;
      setMessage(
        "This onboarding remains open. The onboarding officer can resume after the review decision is recorded.",
        "warning"
      );
    } catch (error) {
      setEscalationMessage(error.message, "danger");
      button.disabled = false;
      button.textContent = "Send for Review";
    } finally {
      state.busy = false;
      updateEscalationButton();
    }
  }

  async function completeFastTrack() {
    if (state.busy || !state.enabled || !state.customerId || !state.caseId) {
      return;
    }

    if (!state.fraudCheckComplete) {
      setMessage(
        "Complete document authenticity checks before finishing onboarding.",
        "warning"
      );
      return;
    }

    if (!assessmentIsEligible()) {
      setMessage(
        "Calculate an eligible low-risk assessment before completing onboarding.",
        "warning"
      );
      return;
    }

    const notes = $("#branch-fast-track-notes")?.value.trim() || "";
    if (notes.length < 10) {
      setMessage(
        "Enter at least 10 characters explaining the checks you performed.",
        "warning"
      );
      return;
    }

    const button = $("#branch-fast-track-complete");
    state.busy = true;
    button.disabled = true;
    button.textContent = "Completing onboarding…";

    setMessage(
      "Rechecking risk, evidence and compliance eligibility…",
      "muted"
    );

    try {
      await apiRequest(
        `${API_ROOT}/customers/${encodeURIComponent(
          state.customerId
        )}/onboarding/branch-fast-track/complete`,
        { method: "POST", body: JSON.stringify({ notes }) }
      );

      setMessage(
        "Customer onboarding is complete. The customer status is now VERIFIED.",
        "success"
      );
      window.setTimeout(() => window.location.reload(), 900);
    } catch (error) {
      setMessage(error.message, "danger");
      state.busy = false;
      button.disabled = false;
      button.textContent = "Complete independent onboarding";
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
        const nextCaseId = caseIdFromHeading() || state.caseId;
        if (nextCaseId !== state.caseId) {
          state.exceptionEscalationCreated = false;
          const reasonField = $("#branch-fast-track-escalation-reason");
          if (reasonField) reasonField.value = "";
          setEscalationMessage("");
        }
        state.caseId = nextCaseId;
        resetRiskAssessment();
        updateEscalationButton();
        refreshPanel();
      });

      if (detailTarget) {
        detailObserver.observe(detailTarget, {
          attributes: true,
          attributeFilter: ["class"],
        });
      }

      if (subtitleTarget) {
        subtitleObserver.observe(subtitleTarget, {
          childList: true,
          subtree: true,
          characterData: true,
        });
      }

      const evidenceGate = $("#case-evidence-gate");
      if (evidenceGate) {
        new MutationObserver(refreshPanel).observe(evidenceGate, {
          attributes: true,
          childList: true,
          subtree: true,
          characterData: true,
        });
      }

      document.addEventListener(
        "click",
        (event) => {
          const target = event.target instanceof Element ? event.target : null;
          if (!target) return;

          const selected = target.closest("[data-select-customer]");
          const opened = target.closest("[data-open-case]");
          const queued = target.closest("[data-open-queue-case]");
          const previousCustomerId = state.customerId;
          const previousCaseId = state.caseId;

          if (selected) {
            state.customerId =
              selected.dataset.selectCustomer || state.customerId;
            state.caseId = null;
            resetRiskAssessment();
          }

          if (opened) {
            state.caseId = opened.dataset.openCase || state.caseId;
            resetRiskAssessment();
          }

          if (queued) {
            state.customerId =
              queued.dataset.openQueueCase || state.customerId;
            state.caseId = queued.dataset.caseId || state.caseId;
            resetRiskAssessment();
          }

          if (
            state.customerId !== previousCustomerId ||
            state.caseId !== previousCaseId
          ) {
            state.exceptionEscalationCreated = false;
            const reasonField = $("#branch-fast-track-escalation-reason");
            if (reasonField) reasonField.value = "";
            setEscalationMessage("");
          }

          if (selected || opened || queued) {
            window.setTimeout(refreshPanel, 150);
          }
        },
        true
      );

      state.caseId = caseIdFromHeading();
      await refreshPanel();
    } catch (error) {
      console.warn(
        "Independent onboarding controls were not initialized:",
        error.message
      );
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialize, { once: true });
  } else {
    initialize();
  }
})();