(function () {
  "use strict";

  const state = {
    api: null,
    container: null,
    customerId: null,
    caseIds: [],
    caseStatuses: {},
    policy: null,
    riskAssessment: null,
    busy: false,
  };

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function toast(message, kind) {
    if (window.FinPilotToast) {
      window.FinPilotToast.show(message, kind || "info");
    } else {
      console.log("[toast]", message);
    }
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

  function formatExpected(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (Array.isArray(value)) {
      return value
        .map(function (v) {
          return typeof v === "object" && v !== null ? JSON.stringify(v) : String(v);
        })
        .join(", ");
    }
    if (typeof value === "boolean") return value ? "true" : "false";
    return String(value);
  }

  function isEligible(assessment) {
    if (!assessment) return false;
    if (assessment.risk_level !== "LOW") return false;
    if (!Number.isInteger(assessment.risk_score)) return false;
    const max = state.policy && state.policy.max_risk_score;
    if (typeof max === "number" && assessment.risk_score > max) return false;
    return true;
  }

  function allCasesApproved() {
    if (!state.caseIds.length) return false;
    return state.caseIds.every(function (id) {
      return state.caseStatuses[id] === "APPROVED";
    });
  }

  function pendingCaseIds() {
    return state.caseIds.filter(function (id) {
      return state.caseStatuses[id] !== "APPROVED";
    });
  }

  function render() {
    if (!state.container) return;
    const policy = state.policy;
    const assessment = state.riskAssessment;
    const approved = allCasesApproved();

    let html = `
      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body">
          <div class="mb-3">
            <p class="eyebrow mb-1">VERIFICATION DECISION</p>
            <h3 class="h5 mb-1">Risk-scored verification approval</h3>
            <p class="text-secondary small mb-0">
              Calculate the customer's risk score. Low-risk customers can be
              approved here for both identity and address verification. Others
              must be sent to a Compliance Officer.
            </p>
          </div>
    `;

    if (!policy) {
      html += `
        <div class="alert alert-warning mb-0">
          Branch verification policy could not be loaded. Contact an Administrator.
        </div>
      `;
    } else if (
      !policy.enabled ||
      !policy.risk_factor_keys ||
      !policy.risk_factor_keys.length
    ) {
      html += `
        <div class="alert alert-warning mb-0">
          Branch verification approval is not enabled for this tenant. Send the
          case to a Reviewer through the normal workflow instead.
        </div>
      `;
    } else if (
      policy.unsupported_factor_keys &&
      policy.unsupported_factor_keys.length
    ) {
      html += `
        <div class="alert alert-warning mb-0">
          Branch verification approval is blocked by unsupported risk factors:
          <code>${escapeHtml(policy.unsupported_factor_keys.join(", "))}</code>.
          Send the case to Compliance instead.
        </div>
      `;
    } else if (!assessment) {
      if (approved) {
        html += `
          <div class="alert alert-success">
            <strong>Verification is already approved.</strong>
            Tick the acknowledgement checkbox and click the Advance button to continue.
          </div>
        `;
      } else {
        html += `
          <div class="alert alert-info">
            <strong>Not yet assessed.</strong> Click below to calculate the risk
            score using the customer's records. The score applies to both identity
            and address verification.
          </div>
          <button class="btn btn-primary" type="button"
                  data-action="calculate" ${state.busy ? "disabled" : ""}>
            Calculate risk score
          </button>
        `;
      }
    } else {
      const eligible = isEligible(assessment);
      const rules = Array.isArray(assessment.applied_rules)
        ? assessment.applied_rules
        : [];
      const maxText =
        state.policy && typeof state.policy.max_risk_score === "number"
          ? ` <span class="text-secondary">(max for branch approval: ${escapeHtml(state.policy.max_risk_score)})</span>`
          : "";

      html += `
        <div class="alert alert-${eligible ? "success" : "warning"}">
          <div>
            <strong>Risk level: ${escapeHtml(assessment.risk_level)}</strong>
            <span class="ms-2">Score: ${escapeHtml(assessment.risk_score)}/100</span>${maxText}
          </div>
      `;

      if (rules.length) {
        html += `<ul class="small mb-0 mt-2">`;
        rules.forEach(function (rule) {
          const label = rule.label || rule.factor_key || "Rule";
          const parts = [];
          if (rule.operator) parts.push(operatorLabel(rule.operator));
          if (rule.expected_value !== null && rule.expected_value !== undefined) {
            parts.push(formatExpected(rule.expected_value));
          }
          const condition = parts.length ? " — " + parts.join(" ") : "";
          html += `<li><strong>${escapeHtml(label)}</strong>${escapeHtml(condition)} — +${escapeHtml(rule.score_points)} points</li>`;
        });
        html += `</ul>`;
      } else {
        html += `<div class="small mt-1">No configured rule matched this customer.</div>`;
      }
      html += `</div>`;

      if (eligible && approved) {
        html += `
          <div class="alert alert-success mb-2">
            <strong>Verification approved.</strong>
            Tick the acknowledgement checkbox and click the Advance button to continue.
          </div>
          <button class="btn btn-outline-primary" type="button"
                  data-action="recalculate" ${state.busy ? "disabled" : ""}>
            Recalculate
          </button>
        `;
      } else if (eligible) {
        html += `
          <div class="d-flex gap-2 flex-wrap">
            <button class="btn btn-success" type="button"
                    data-action="approve" ${state.busy ? "disabled" : ""}>
              Approve verification
            </button>
            <button class="btn btn-outline-primary" type="button"
                    data-action="recalculate" ${state.busy ? "disabled" : ""}>
              Recalculate
            </button>
          </div>
        `;
      } else {
        html += `
          <div class="alert alert-warning">
            <strong>Not eligible for branch approval.</strong>
            This customer must be sent to a Compliance Officer.
          </div>
          <div class="mb-2">
            <label class="form-label small" for="onboarding-risk-escalate-reason">
              Reason for sending to Compliance
            </label>
            <textarea id="onboarding-risk-escalate-reason" class="form-control"
                      rows="2" maxlength="2000"
                      placeholder="Explain why this case needs Compliance review (min 10 characters)."></textarea>
          </div>
          <div class="d-flex gap-2 flex-wrap">
            <button class="btn btn-warning" type="button"
                    data-action="escalate" ${state.busy ? "disabled" : ""}>
              Send to Compliance
            </button>
            <button class="btn btn-outline-primary" type="button"
                    data-action="recalculate" ${state.busy ? "disabled" : ""}>
              Recalculate
            </button>
          </div>
        `;
      }
    }

    html += `</div></div>`;
    state.container.innerHTML = html;
    bind();
  }

  function bind() {
    state.container
      .querySelectorAll("button[data-action]")
      .forEach(function (button) {
        button.addEventListener("click", function () {
          const action = button.getAttribute("data-action");
          if (action === "calculate" || action === "recalculate") {
            calculateRisk();
          } else if (action === "approve") {
            approveVerification();
          } else if (action === "escalate") {
            escalateToCompliance();
          }
        });
      });
  }

  async function loadCaseStatuses() {
    try {
      const cases = await state.api.request(
        `/api/v1/customers/${encodeURIComponent(state.customerId)}/onboarding/verification-cases`
      );
      if (Array.isArray(cases)) {
        cases.forEach(function (item) {
          if (item && item.id && item.status) {
            state.caseStatuses[item.id] = item.status;
          }
        });
      }
    } catch (_error) {
      // Non-fatal: fall back to the statuses passed at mount.
    }
  }

  async function calculateRisk() {
    if (state.busy) return;
    if (!state.policy || !state.policy.risk_factor_keys) {
      toast("Risk-factor policy is not available.", "warning");
      return;
    }

    state.busy = true;
    render();

    try {
      const factors = {};
      state.policy.risk_factor_keys.forEach(function (key) {
        factors[key] = null;
      });

      const result = await state.api.request(
        `/api/v1/customers/${encodeURIComponent(state.customerId)}/risk-score`,
        {
          method: "POST",
          body: {
            factors: factors,
            risk_category: "CUSTOMER_ONBOARDING",
            assessment_source: "BRANCH_FAST_TRACK",
          },
        }
      );
      state.riskAssessment = result;
      toast("Risk score calculated for this customer.", "success");
    } catch (error) {
      toast(error.message || "Could not calculate risk score.", "danger");
    } finally {
      state.busy = false;
      render();
    }
  }

  async function approveVerification() {
    if (state.busy || !isEligible(state.riskAssessment)) return;
    if (!state.caseIds.length) {
      toast("No verification cases found to approve.", "warning");
      return;
    }

    state.busy = true;
    render();

    let approvedCount = 0;
    let lastError = null;

    for (const caseId of state.caseIds) {
      if (state.caseStatuses[caseId] === "APPROVED") {
        approvedCount += 1;
        continue;
      }
      try {
        await state.api.request(
          `/api/v1/customers/${encodeURIComponent(state.customerId)}/onboarding/verification-cases/${encodeURIComponent(caseId)}/approve`,
          {
            method: "POST",
            body: { notes: "Approved via branch low-risk verification flow." },
          }
        );
        state.caseStatuses[caseId] = "APPROVED";
        approvedCount += 1;
      } catch (error) {
        const message = error && error.message ? error.message : "";
        if (/already.*APPROVED|in status 'APPROVED'/i.test(message)) {
          state.caseStatuses[caseId] = "APPROVED";
          approvedCount += 1;
        } else {
          lastError = error;
        }
      }
    }

    state.busy = false;

    if (approvedCount === 0) {
      toast(
        lastError
          ? lastError.message || "Could not approve verification."
          : "Could not approve verification.",
        "danger"
      );
      render();
      return;
    }

    const allDone = allCasesApproved();
    toast(
      allDone
        ? "Identity and address verification approved. Tick the acknowledgement and click Advance."
        : `${approvedCount} of ${state.caseIds.length} verification cases approved.`,
      allDone ? "success" : "warning"
    );

    // Let the step page recompute stepDataReady and enable the Advance button.
    window.dispatchEvent(
      new CustomEvent("finpilot:verification-approved", {
        detail: { caseIds: state.caseIds.slice(), caseStatuses: { ...state.caseStatuses } },
      })
    );

    render();
  }

  async function escalateToCompliance() {
    if (state.busy) return;
    if (!state.caseIds.length) {
      toast("No verification case found to escalate.", "warning");
      return;
    }

    const field = state.container.querySelector(
      "#onboarding-risk-escalate-reason"
    );
    const reason = field ? field.value.trim() : "";
    if (reason.length < 10) {
      toast(
        "Enter at least 10 characters describing the compliance escalation.",
        "warning"
      );
      return;
    }

    state.busy = true;
    render();

    const targetId = pendingCaseIds()[0] || state.caseIds[0];

    try {
      await state.api.request(
        `/api/v1/customers/${encodeURIComponent(state.customerId)}/onboarding/branch-fast-track/escalate`,
        {
          method: "POST",
          body: {
            verification_case_id: targetId,
            exception_type: "HIGH_RISK_CUSTOMER",
            reason: reason,
          },
        }
      );
      toast("Verification case sent to Compliance.", "success");
      window.setTimeout(function () { window.location.reload(); }, 800);
    } catch (error) {
      toast(error.message || "Could not send case to Compliance.", "danger");
      state.busy = false;
      render();
    }
  }

  function findCaseIdsFromDom() {
    const ids = [];
    document
      .querySelectorAll("[data-verification-case-id]")
      .forEach(function (node) {
        const id = node.getAttribute("data-verification-case-id");
        if (id && !ids.includes(id)) ids.push(id);
      });
    return ids;
  }

  async function mount(container, options) {
    if (!window.FinPilotApi) {
      console.warn("FinPilotApi not available; risk-approval UI not mounted.");
      return;
    }
    if (!container || !options || !options.customerId) {
      console.warn("FinPilotOnboardingVerification.mount: container or customerId missing.");
      return;
    }

    state.api = window.FinPilotApi;
    state.container = container;
    state.customerId = options.customerId;
    state.caseIds = Array.isArray(options.caseIds)
      ? options.caseIds.filter(function (id) {
          return typeof id === "string" && id.length > 0;
        })
      : findCaseIdsFromDom();
    state.caseStatuses = Object.assign({}, options.caseStatuses || {});
    state.riskAssessment = null;
    state.busy = false;

    try {
      state.policy = await state.api.request(
        "/api/v1/onboarding/branch-fast-track/policy"
      );
    } catch (error) {
      state.policy = null;
      toast(error.message || "Could not load branch policy.", "danger");
    }

    await loadCaseStatuses();
    render();
  }

  window.FinPilotOnboardingVerification = { mount: mount };
})();