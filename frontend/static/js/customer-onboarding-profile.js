(function () {
  "use strict";

  const api = window.FinPilotApi;
  const auth = window.FinPilotAuth;

  const STEP_SLUGS = Object.freeze({
    CREATEACCOUNT: "create-account",
    CUSTOMERINFORMATION: "customer-information",
    ADDRESSCOLLECTION: "address-collection",
    DOCUMENTUPLOAD: "document-upload",
    IDENTITYVERIFICATION: "identity-verification",
    COMPLIANCEReview: "compliance-review",
    APPROVED: "approved",
  });

  const ORDERED_STEP_SLUGS = Object.freeze([
    "create-account",
    "customer-information",
    "address-collection",
    "document-upload",
    "identity-verification",
    "compliance-review",
    "approved",
  ]);

  function normalizeRole(value) {
    return String(value || "").replace(/[^a-z0-9]/gi, "").toUpperCase();
  }

  function makeElement(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined && value !== null) node.textContent = String(value);
    return node;
  }

  function setSummary(node, message) {
    node.replaceChildren(makeElement("p", "mb-0 text-secondary", message));
  }

  function activeStepSlug(steps) {
    const active = steps.find(function (step) {
      return String(step.status || "").toUpperCase() === "IN_PROGRESS";
    });
    if (!active) return "";
    const nameSlug = STEP_SLUGS[normalizeRole(active.step_name)];
    if (nameSlug) return nameSlug;
    const orderNumber = Number(active.order_number);
    if (
      Number.isInteger(orderNumber) &&
      orderNumber >= 1 &&
      orderNumber <= ORDERED_STEP_SLUGS.length
    ) {
      return ORDERED_STEP_SLUGS[orderNumber - 1];
    }
    return "";
  }

  async function initialize() {
    const content = document.getElementById("customer-detail-content");
    if (!content || !api || !auth) return;

    const parts = window.location.pathname.split("/").filter(Boolean);
    const customerId = parts.length >= 2 ? decodeURIComponent(parts[parts.length - 1]) : "";
    if (!customerId) return;

    const panel = makeElement("section", "content-card mb-3");
    panel.id = "customer-onboarding-profile-card";

    const heading = makeElement(
      "div",
      "d-flex flex-wrap justify-content-between align-items-start gap-3 mb-3"
    );
    const headingCopy = document.createElement("div");
    headingCopy.appendChild(makeElement("p", "eyebrow mb-2", "CUSTOMER ONBOARDING"));
    headingCopy.appendChild(makeElement("h3", "mb-1", "Onboarding workflow"));
    headingCopy.appendChild(
      makeElement(
        "p",
        "text-secondary mb-0",
        "Track this customer's onboarding execution and verification outcome."
      )
    );
    const badge = makeElement(
      "span",
      "badge rounded-pill text-bg-secondary",
      "Checking status…"
    );
    badge.id = "customer-onboarding-status-badge";
    heading.append(headingCopy, badge);

    const summary = makeElement("div", "mb-3", "Loading onboarding progress…");
    summary.id = "customer-onboarding-profile-summary";

    const actions = makeElement("div", "d-flex flex-wrap gap-2");

    const continueButton = makeElement(
      "a",
      "btn btn-primary btn-sm",
      "Continue onboarding"
    );
    continueButton.id = "customer-continue-onboarding";
    const onboardingBasePath =
      "/customers/" + encodeURIComponent(customerId) + "/onboarding";
    continueButton.href = onboardingBasePath;
    continueButton.classList.add("d-none");
    actions.appendChild(continueButton);

    const verificationLink = makeElement(
      "a",
      "btn btn-outline-primary btn-sm",
      "Open verification"
    );
    // Deep-link to the new onboarding stepper's Identity Verification step
    // instead of the legacy /verification workspace.
    verificationLink.href =
      "/customers/" +
      encodeURIComponent(customerId) +
      "/onboarding/steps/identity-verification";
    verificationLink.classList.add("d-none");
    verificationLink.id = "customer-open-verification";
    actions.appendChild(verificationLink);

    panel.append(heading, summary, actions);

    const profileCard = content.querySelector(".content-card");
    if (profileCard && profileCard.parentNode === content) {
      profileCard.insertAdjacentElement("afterend", panel);
    } else {
      content.prepend(panel);
    }

    try {
      const [progress, user] = await Promise.all([
        api.request(
          "/api/v1/customers/" + encodeURIComponent(customerId) + "/onboarding/progress"
        ),
        auth.getCurrentUser(),
      ]);

      const customer = progress && progress.customer ? progress.customer : {};
      const execution = progress ? progress.execution : null;
      const executionStatus = String(
        (execution && execution.status) || "NOT_STARTED"
      ).toUpperCase();
      const customerStatus = String(customer.status || "").toUpperCase();
      const completedAndVerified =
        executionStatus === "COMPLETED" && customerStatus === "VERIFIED";

      const steps =
        execution && Array.isArray(execution.step_executions)
          ? execution.step_executions
          : [];
      const completedSteps = steps.filter(function (step) {
        return String(step.status || "").toUpperCase() === "COMPLETED";
      }).length;

      if (completedAndVerified) {
        badge.className = "badge rounded-pill text-bg-success";
        badge.textContent = "Completed & Verified";
        setSummary(
          summary,
          "All onboarding workflow steps are complete and the customer status is VERIFIED."
        );
      } else if (executionStatus === "IN_PROGRESS") {
        badge.className = "badge rounded-pill text-bg-primary";
        badge.textContent = "Onboarding in progress";
        const current = steps.find(function (step) {
          return String(step.status || "").toUpperCase() === "IN_PROGRESS";
        });
        const detail = steps.length
          ? completedSteps +
            " of " +
            steps.length +
            " steps completed" +
            (current ? ". Current step: " + (current.step_name || "Onboarding") : ".")
          : "The onboarding execution is active.";
        setSummary(summary, detail);
      } else if (executionStatus === "FAILED") {
        badge.className = "badge rounded-pill text-bg-danger";
        badge.textContent = "Requires attention";
        setSummary(
          summary,
          "The onboarding execution is in a failed state. Open the workflow to inspect it and retry the failed step where permitted."
        );
      } else if (executionStatus === "COMPLETED") {
        badge.className = "badge rounded-pill text-bg-warning";
        badge.textContent = "Workflow complete · verification pending";
        setSummary(
          summary,
          "The workflow execution is complete, but the customer record is not yet marked VERIFIED."
        );
      } else {
        badge.className = "badge rounded-pill text-bg-secondary";
        badge.textContent = "Not started";
        setSummary(
          summary,
          "The customer profile exists, but an onboarding execution has not been started."
        );
      }

      const role = normalizeRole(user && user.role);
      const canOperateOnboarding = [
        "ADMINISTRATOR",
        "CUSTOMERONBOARDINGOFFICER",
        "COMPLIANCEOFFICER",
        "REVIEWER",
      ].includes(role);
      const canOpenVerification = [
        "ADMINISTRATOR",
        "COMPLIANCEOFFICER",
        "REVIEWER",
      ].includes(role);

      if (
        !completedAndVerified &&
        executionStatus !== "COMPLETED" &&
        canOperateOnboarding
      ) {
        continueButton.textContent =
          executionStatus === "NOT_STARTED"
            ? "Start onboarding"
            : executionStatus === "FAILED"
            ? "Review onboarding"
            : "Continue onboarding";

        // Deep-link to the actual active workflow step.
        const currentSlug =
          executionStatus === "IN_PROGRESS" ? activeStepSlug(steps) : "";
        continueButton.href = currentSlug
          ? onboardingBasePath + "/steps/" + currentSlug
          : onboardingBasePath;
        continueButton.classList.remove("d-none");
      }

      if (
        executionStatus === "COMPLETED" &&
        !completedAndVerified &&
        canOpenVerification
      ) {
        verificationLink.classList.remove("d-none");
      }
    } catch (error) {
      badge.className = "badge rounded-pill text-bg-secondary";
      badge.textContent = "Status unavailable";
      setSummary(
        summary,
        (error && error.message) ||
          "Could not load onboarding progress for this customer."
      );
    }
  }

  document.addEventListener("DOMContentLoaded", initialize);
})();