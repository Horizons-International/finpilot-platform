(function () {
  "use strict";

  const api = window.FinPilotApi;
  const auth = window.FinPilotAuth;
  const state = {
    customerId: "",
    user: null,
    role: "",
    execution: null,
    cases: [],
    policy: null,
    fraudResults: [],
    fraudPassed: false,
    riskAssessment: null,
    busy: false,
    panel: null,
    initialized: false,
    readOnly: false,
    previewUrls: [],
  };

  const normalize = (value) => String(value || "").replace(/[^a-z0-9]/gi, "").toUpperCase();
  const customerPath = (suffix) => `/api/v1/customers/${encodeURIComponent(state.customerId)}${suffix || ""}`;
  const request = (path, options = {}) => api.request(path, options);

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined && value !== null) node.textContent = String(value);
    return node;
  }

  function button(text, className, onClick) {
    const node = element("button", className || "btn btn-outline-primary", text);
    node.type = "button";
    node.addEventListener("click", onClick);
    return node;
  }

  function alertBox(text, kind) {
    return element("div", `alert alert-${kind || "info"} mb-3`, text);
  }

  function showMessage(target, message, kind) {
    if (!target) return;
    target.className = `small mt-2 text-${kind || "secondary"}`;
    target.textContent = message || "";
  }

  function caseLabel(value) {
    return String(value || "Unknown").replaceAll("_", " ").toLowerCase()
      .replace(/\b\w/g, (character) => character.toUpperCase());
  }

  function canActOnCurrentStep() {
    const access = document.getElementById("step-access-message");
    const message = access && !access.classList.contains("d-none") ? access.textContent : "";
    if (/already been completed|locked until/i.test(message)) return false;
    if (/assigned to/i.test(message)) {
      return state.role === "CUSTOMERONBOARDINGOFFICER" && state.policy?.enabled === true;
    }
    return true;
  }

  function isFastTrackOfficer() {
    return state.role === "CUSTOMERONBOARDINGOFFICER" && state.policy?.enabled === true;
  }

  function isReviewer() {
    return state.role === "REVIEWER";
  }

  function isCaseManager() {
    return state.role === "ADMINISTRATOR" || state.role === "COMPLIANCEOFFICER";
  }

  function canManageCurrentStep() {
    const access = document.getElementById("step-access-message");
    const message = access && !access.classList.contains("d-none") ? access.textContent : "";
    return !/already been completed|locked until/i.test(message);
  }

  function isOwner() {
    return Boolean(state.execution && state.user
      && String(state.execution.started_by || "") === String(state.user.id || ""));
  }

  async function loadData() {
    const tasks = [
      request(customerPath("/onboarding")),
      request(customerPath("/onboarding/verification-cases")),
    ];
    if (state.role === "CUSTOMERONBOARDINGOFFICER") {
      tasks.push(request("/api/v1/onboarding/branch-fast-track/policy"));
    }
    const results = await Promise.all(tasks);
    state.execution = results[0];
    state.cases = Array.isArray(results[1]) ? results[1] : [];
    state.policy = state.role === "CUSTOMERONBOARDINGOFFICER"
      ? (results[2] || { enabled: false, risk_factor_keys: [] })
      : { enabled: false, risk_factor_keys: [] };
  }

  function revokePreviewUrls() {
    state.previewUrls.forEach((url) => URL.revokeObjectURL(url));
    state.previewUrls = [];
  }

  function renderExtractionFields(container, extraction) {
    const fields = [
      ["First name", extraction.first_name],
      ["Middle name", extraction.middle_name],
      ["Last name", extraction.last_name],
      ["Date of birth", extraction.date_of_birth],
      ["Nationality", extraction.nationality],
      ["Document number", extraction.document_number],
      ["Expiry date", extraction.expiry_date],
      ["Address", extraction.address],
    ].filter(([, value]) => value !== null && value !== undefined && String(value).trim() !== "");

    if (!fields.length) {
      container.appendChild(element("p", "small text-secondary mb-0", "No populated identity fields were extracted."));
      return;
    }
    const grid = element("div", "step-info-grid");
    fields.forEach(([name, value]) => {
      const item = element("div", "step-info-item");
      item.append(element("span", "", name), element("strong", "", value));
      grid.appendChild(item);
    });
    container.appendChild(grid);
  }

  async function previewEvidenceDocument(documentRecord, target, previewButton) {
    previewButton.disabled = true;
    previewButton.textContent = "Loading preview…";
    try {
      const response = await api.requestBlob(`/api/v1/documents/${encodeURIComponent(documentRecord.id)}/preview`);
      const url = URL.createObjectURL(response.blob);
      state.previewUrls.push(url);
      const preview = element("div", "mt-2");
      if (String(documentRecord.file_type || "").toLowerCase().startsWith("image/")) {
        const image = element("img", "img-fluid rounded border");
        image.src = url;
        image.alt = `Original ${documentRecord.file_name || "verification document"}`;
        image.style.maxHeight = "420px";
        preview.appendChild(image);
      } else {
        const frame = element("iframe", "w-100 border rounded");
        frame.src = url;
        frame.title = `Original ${documentRecord.file_name || "verification document"}`;
        frame.style.height = "420px";
        preview.appendChild(frame);
      }
      target.replaceChildren(preview);
      previewButton.textContent = "Original document loaded";
    } catch (error) {
      previewButton.disabled = false;
      previewButton.textContent = "View original document";
      showMessage(target, error.message || "Could not load the original document preview.", "danger");
    }
  }

  async function loadCaseEvidence(caseRecord, target) {
    target.replaceChildren(element("p", "small text-secondary mb-0", "Loading attached documents and extraction reviews…"));
    let evidenceReady = false;
    try {
      const result = await request(customerPath(`/verification-cases/${encodeURIComponent(caseRecord.id)}/documents`));
      const documents = Array.isArray(result?.documents) ? result.documents : [];
      if (!documents.length) {
        target.replaceChildren(alertBox("No documents are attached to this verification case. The case cannot enter review or branch fast-track until evidence is attached.", "warning"));
        return false;
      }

      const evidence = await Promise.all(documents.map(async (documentRecord) => {
        try {
          const review = await request(`/api/v1/documents/${encodeURIComponent(documentRecord.id)}/review`);
          return { documentRecord, review, error: null };
        } catch (error) {
          return { documentRecord, review: null, error: error.message || "OCR or extraction is not ready for review." };
        }
      }));
      if (!target.isConnected) return false;

      evidenceReady = evidence.length > 0 && evidence.every(({ review }) => {
        const extraction = review?.extraction;
        return extraction?.review_status === "APPROVED"
          && String(extraction?.extraction_status || "").toUpperCase() === "COMPLETED";
      });

      const list = element("div", "step-evidence-list");
      evidence.forEach(({ documentRecord, review, error }) => {
        const article = element("article", "step-action-card mb-2");
        const extraction = review?.extraction;
        const status = extraction?.review_status || "NOT_READY";
        const header = element("div", "d-flex flex-wrap justify-content-between align-items-center gap-2");
        header.append(
          element("strong", "", documentRecord.file_name || "Uploaded document"),
          element("span", "step-owner-badge", caseLabel(status))
        );
        article.appendChild(header);
        article.appendChild(element("p", "small text-secondary mb-2", `${documentRecord.file_type || "File"} · ${Number(documentRecord.file_size || 0).toLocaleString()} bytes · ${documentRecord.created_at ? new Date(documentRecord.created_at).toLocaleString() : "Upload date unavailable"}`));

        if (error) {
          article.appendChild(alertBox(error, "warning"));
        } else if (extraction) {
          article.appendChild(element("p", "small text-secondary mb-2", `Extraction: ${caseLabel(extraction.extraction_status)} · Review: ${caseLabel(extraction.review_status)}`));
          const fields = element("div", "mt-2");
          renderExtractionFields(fields, extraction);
          article.appendChild(fields);
          const warnings = Array.isArray(extraction.validation_warnings) ? extraction.validation_warnings : [];
          if (extraction.additional_fields?.is_synthetic_sample === true) {
            warnings.unshift("Synthetic test fixture: not valid real customer evidence.");
          }
          if (warnings.length) {
            const warningList = element("ul", "small text-warning mt-2 mb-2");
            warnings.forEach((warning) => warningList.appendChild(element("li", "", warning)));
            article.appendChild(warningList);
          }
          const ocrText = review?.ocr_result?.extracted_text;
          if (ocrText) {
            const disclosure = document.createElement("details");
            disclosure.className = "mt-2";
            disclosure.appendChild(element("summary", "small", "View recognized OCR text"));
            const pre = element("pre", "small p-2 mt-2 border rounded bg-light");
            pre.textContent = String(ocrText).slice(0, 12000);
            pre.style.whiteSpace = "pre-wrap";
            pre.style.maxHeight = "260px";
            pre.style.overflow = "auto";
            disclosure.appendChild(pre);
            article.appendChild(disclosure);
          }
        }

        const previewTarget = element("div", "mt-2");
        const previewButton = button("View original document", "btn btn-sm btn-outline-secondary mt-2", () => {
          previewEvidenceDocument(documentRecord, previewTarget, previewButton);
        });
        article.append(previewButton, previewTarget);
        list.appendChild(article);
      });

      target.replaceChildren(list);
      const gate = element("p", evidenceReady ? "small text-success mt-2 mb-0" : "small text-warning mt-2 mb-0",
        evidenceReady
          ? "All attached documents have completed, approved extraction reviews."
          : "All attached documents must have completed, approved extraction reviews before reviewer decisions or branch fast-track can proceed.");
      target.appendChild(gate);
      const card = target.closest(".step-action-card");
      if (card) {
        card.querySelectorAll("[data-requires-evidence]").forEach((control) => {
          control.disabled = !evidenceReady;
          control.title = evidenceReady ? "" : "Approve all attached document extractions before continuing.";
        });
      }
      return evidenceReady;
    } catch (error) {
      if (target.isConnected) target.replaceChildren(alertBox(error.message || "Could not load case evidence.", "danger"));
      return false;
    }
  }

  function createCaseCard(item) {
    const card = element("article", "step-action-card mb-2");
    const row = element("div", "d-flex flex-wrap justify-content-between align-items-center gap-2");
    const name = element("strong", "", `${caseLabel(item.verification_type)} verification`);
    const status = element("span", "step-owner-badge", caseLabel(item.status));
    row.append(name, status);
    card.appendChild(row);
    card.appendChild(element("div", "small text-secondary mt-2", `Case ID: ${item.id}`));
    card.appendChild(element("div", "small text-secondary", `Assigned reviewer: ${item.assigned_to || "Not assigned"}`));

    const statusKey = normalize(item.status);
    if (isFastTrackOfficer() && state.readOnly === false && isOwner()) {
      if (statusKey === "NOTSTARTED") {
        const send = button("Send to verification queue", "btn btn-sm btn-outline-primary mt-2", async () => {
          send.disabled = true;
          send.textContent = "Checking documents…";
          try {
            await request(customerPath(`/verification-cases/${encodeURIComponent(item.id)}/status`), {
              method: "PATCH",
              body: { status: "PENDING" },
            });
            await refreshPanel("Draft case moved to PENDING. The branch fast-track process can now evaluate it.");
          } catch (error) {
            send.disabled = false;
            send.textContent = "Send to verification queue";
            showMessage(card, error.message || "The case could not be sent to the verification queue.", "danger");
          }
        });
        send.setAttribute("data-requires-evidence", "true");
        send.disabled = true;
        card.appendChild(send);
      } else if (statusKey === "PENDING") {
        card.appendChild(element("p", "small text-success mt-2 mb-0", "Pending: this case can be considered by branch fast-track after all evidence, fraud and risk checks pass."));
      } else if (statusKey === "APPROVED") {
        card.appendChild(element("p", "small text-success mt-2 mb-0", "This verification case is already approved."));
      } else {
        card.appendChild(element("p", "small text-warning mt-2 mb-0", "This case is not eligible for branch fast-track in its current status. Route it for independent review."));
      }
    } else if (isReviewer() && state.readOnly === false) {
      const assignedToCurrentReviewer = String(item.assigned_to || "") === String(state.user?.id || "");
      if (statusKey === "PENDING" && assignedToCurrentReviewer) {
        const start = button("Start review", "btn btn-sm btn-primary mt-2", async () => {
          start.disabled = true;
          start.textContent = "Starting…";
          try {
            await request(customerPath(`/verification-cases/${encodeURIComponent(item.id)}/reviews/start`), { method: "POST" });
            await refreshPanel("Review started. Record your decision below.");
          } catch (error) {
            start.disabled = false;
            start.textContent = "Start review";
            showMessage(card, error.message || "The review could not be started.", "danger");
          }
        });
        start.setAttribute("data-requires-evidence", "true");
        start.disabled = true;
        card.appendChild(start);
      } else if (statusKey === "UNDERREVIEW" && assignedToCurrentReviewer) {
        const form = element("form", "mt-3");
        const decisionLabel = element("label", "form-label", "Decision");
        const decision = element("select", "form-select mb-2");
        decision.append(
          new Option("Approve", "APPROVE"),
          new Option("Reject", "REJECT"),
          new Option("Request more information", "REQUEST_MORE_INFORMATION")
        );
        const notesLabel = element("label", "form-label", "Review notes");
        const notes = element("textarea", "form-control mb-2");
        notes.rows = 3;
        notes.maxLength = 2000;
        notes.placeholder = "Record the evidence assessed and the reason for your decision.";
        const submit = element("button", "btn btn-sm btn-primary", "Submit decision");
        submit.type = "submit";
        submit.setAttribute("data-requires-evidence", "true");
        submit.disabled = true;
        decisionLabel.appendChild(decision);
        notesLabel.appendChild(notes);
        form.append(decisionLabel, notesLabel, submit);
        form.addEventListener("submit", async (event) => {
          event.preventDefault();
          submit.disabled = true;
          submit.textContent = "Submitting…";
          try {
            await request(customerPath(`/verification-cases/${encodeURIComponent(item.id)}/reviews`), {
              method: "POST",
              body: { decision: decision.value, notes: notes.value.trim() || null },
            });
            showMessage(card, "Verification decision recorded. Reloading the step status…", "success");
            window.setTimeout(() => window.location.reload(), 600);
          } catch (error) {
            submit.disabled = false;
            submit.textContent = "Submit decision";
            showMessage(card, error.message || "The review decision could not be saved.", "danger");
          }
        });
        card.appendChild(form);
      } else {
        const guidance = statusKey === "PENDING" && !assignedToCurrentReviewer
          ? "This case is assigned to another reviewer or is unassigned. Only its assigned reviewer can review it."
          : statusKey === "NOTSTARTED"
            ? "The onboarding officer must attach and approve the required document evidence, then send the draft to the review queue."
            : "No reviewer action is available for this case in its current status.";
        card.appendChild(element("p", "small text-secondary mt-2 mb-0", guidance));
      }
    }

    if ((state.role === "ADMINISTRATOR" || state.role === "COMPLIANCEOFFICER") && statusKey === "PENDING" && state.readOnly === false) {
      const assignment = element("form", "mt-3");
      const assignmentLabel = element("label", "form-label", "Assign to an active Reviewer (user ID)");
      const reviewerId = element("input", "form-control mb-2");
      reviewerId.type = "text";
      reviewerId.required = true;
      reviewerId.placeholder = "Paste the Reviewer's UUID";
      const assign = element("button", "btn btn-sm btn-outline-primary", "Assign reviewer");
      assign.type = "submit";
      assign.disabled = true;
      assign.setAttribute("data-requires-evidence", "true");
      assignmentLabel.appendChild(reviewerId);
      assignment.append(assignmentLabel, assign);
      assignment.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!reviewerId.value.trim()) return;
        assign.disabled = true;
        assign.textContent = "Assigning…";
        try {
          await request(`/api/v1/customers/${encodeURIComponent(state.customerId)}/verification-cases/${encodeURIComponent(item.id)}/assignment`, {
            method: "PATCH",
            body: { assigned_to: reviewerId.value.trim() },
          });
          await refreshPanel("The case was assigned to the selected Reviewer.");
        } catch (error) {
          assign.disabled = false;
          assign.textContent = "Assign reviewer";
          showMessage(card, error.message || "The Reviewer could not be assigned.", "danger");
        }
      });
      card.appendChild(assignment);
    }

    const evidence = element("div", "mt-3");
    evidence.appendChild(element("p", "small text-secondary mb-0", "Loading attached evidence…"));
    card.appendChild(evidence);
    loadCaseEvidence(item, evidence);
    return card;
  }

  function renderCases(target) {
    revokePreviewUrls();
    target.replaceChildren();
    target.replaceChildren();
    const title = element("h4", "step-section-title", "Verification cases");
    target.appendChild(title);
    if (!state.cases.length) {
      target.appendChild(alertBox("No verification cases are linked to this customer yet. Create the required identity and address cases, then attach their evidence in the Document Upload step.", "warning"));
    } else {
      state.cases.slice().sort((a, b) => String(a.created_at || "").localeCompare(String(b.created_at || "")))
        .forEach((item) => target.appendChild(createCaseCard(item)));
    }

    if (isFastTrackOfficer() && state.readOnly === false && isOwner()) {
      const existingTypes = new Set(state.cases.map((item) => normalize(item.verification_type)));
      const missingTypes = ["IDENTITY", "ADDRESS"].filter((type) => !existingTypes.has(type));
      if (missingTypes.length) {
        const create = element("div", "step-action-card mt-3");
        create.appendChild(element("h5", "", "Create a missing verification case"));
        create.appendChild(element("p", "small text-secondary", "Create only missing case types. Return to Document Upload to attach evidence and approve extraction before sending a draft case to the queue."));
        const type = element("select", "form-select mb-2");
        missingTypes.forEach((value) => type.appendChild(new Option(caseLabel(value), value)));
        create.append(type, button("Create draft case", "btn btn-sm btn-outline-primary", async (event) => {
          const action = event.currentTarget;
          action.disabled = true;
          action.textContent = "Creating…";
          try {
            await request(customerPath("/onboarding/verification-cases"), {
              method: "POST",
              body: { verification_type: type.value },
            });
            await refreshPanel("Draft verification case created. Attach its documents in the Document Upload step.");
          } catch (error) {
            action.disabled = false;
            action.textContent = "Create draft case";
            showMessage(create, error.message || "Could not create the verification case.", "danger");
          }
        }));
        target.appendChild(create);
      }
    }
  }

  function riskIsEligible() {
    return state.riskAssessment?.risk_level === "LOW"
      && Number.isInteger(state.riskAssessment?.risk_score)
      && Number.isInteger(state.policy?.max_risk_score)
      && state.riskAssessment.risk_score <= state.policy.max_risk_score;
  }

  async function refreshPanel(message) {
    if (!state.panel) return;
    try {
      const cases = await request(customerPath("/onboarding/verification-cases"));
      state.cases = Array.isArray(cases) ? cases : [];
      renderCases(state.panel.querySelector("[data-inline-cases]"));
      if (message) showMessage(state.panel.querySelector("[data-inline-message]"), message, "success");
    } catch (error) {
      showMessage(state.panel.querySelector("[data-inline-message]"), error.message || "Could not refresh verification cases.", "danger");
    }
  }

  function renderFastTrack(target) {
    const section = element("section", "step-action-card mt-3");
    section.appendChild(element("h4", "", "Branch fast-track verification"));
    section.appendChild(element("p", "text-secondary", "This tenant has enabled the branch fast-track option. The onboarding officer who started this workflow may complete Identity Verification here. FinPilot still requires approved document extractions, low-risk authenticity checks, a qualifying risk assessment and no unresolved compliance case."));

    const owner = isOwner();
    if (!owner) {
      section.appendChild(alertBox("Only the employee who started this onboarding can perform branch fast-track. This account can view the verification cases but cannot complete the process.", "warning"));
    }

    const fraudRow = element("div", "d-flex flex-wrap align-items-center gap-2 mt-3");
    const fraudButton = button("Run document authenticity checks", "btn btn-outline-primary", async () => {
      if (state.busy || !owner) return;
      state.busy = true;
      fraudButton.disabled = true;
      fraudButton.textContent = "Checking documents…";
      state.riskAssessment = null;
      showMessage(message, "Running document authenticity, consistency and duplicate checks…", "muted");
      try {
        const results = await request(customerPath("/onboarding/branch-fast-track/analyze-documents"), { method: "POST" });
        state.fraudResults = Array.isArray(results) ? results : [];
        state.fraudPassed = state.fraudResults.length > 0 && state.fraudResults.every((item) =>
          item.status === "COMPLETED" && item.risk_level === "LOW" && item.needs_manual_review === false);
        fraudSummary.textContent = `${state.fraudResults.length} document(s) checked; ${state.fraudResults.filter((item) => item.status !== "COMPLETED" || item.risk_level !== "LOW" || item.needs_manual_review).length} flagged.`;
        showMessage(message, state.fraudPassed
          ? "All uploaded documents passed the deterministic authenticity checks. Continue with the customer risk assessment."
          : "One or more documents require manual review. This application must go to Compliance.", state.fraudPassed ? "success" : "warning");
      } catch (error) {
        state.fraudPassed = false;
        state.fraudResults = [];
        showMessage(message, error.message || "Document authenticity checks failed.", "danger");
      } finally {
        state.busy = false;
        fraudButton.disabled = !owner;
        fraudButton.textContent = "Run document authenticity checks";
        assessButton.disabled = !state.fraudPassed || !owner || !state.policy.risk_factor_keys.length;
        completeButton.disabled = !state.fraudPassed || !riskIsEligible() || !owner;
      }
    });
    const fraudSummary = element("span", "small text-secondary", "Not run yet.");
    fraudRow.append(fraudButton, fraudSummary);
    section.appendChild(fraudRow);

    const factorHelp = alertBox(
      state.policy.risk_factor_keys?.length
        ? `Enter every configured factor key exactly: ${state.policy.risk_factor_keys.join(", ")}. Use values defined by your institution's active risk-scoring rules.`
        : "No active risk-scoring rules are available. An Administrator must configure the tenant's risk rules before fast-track can be completed.",
      "info"
    );
    section.appendChild(factorHelp);
    section.appendChild(element("label", "form-label", "Customer risk assessment factors (JSON)"));
    const factors = element("textarea", "form-control font-monospace");
    factors.rows = 5;
    factors.spellcheck = false;
    factors.value = JSON.stringify(Object.fromEntries((state.policy.risk_factor_keys || []).map((key) => [key, null])), null, 2);
    factors.disabled = !owner || !state.policy.risk_factor_keys?.length;
    section.appendChild(factors);
    const assessButton = button("Calculate risk assessment", "btn btn-outline-primary mt-2", async () => {
      if (!owner || !state.fraudPassed || state.busy) return;
      let values;
      try { values = JSON.parse(factors.value || "{}"); }
      catch (_error) { showMessage(message, "Risk factors must be valid JSON.", "warning"); return; }
      if (!values || typeof values !== "object" || Array.isArray(values)) {
        showMessage(message, "Risk factors must be a JSON object.", "warning");
        return;
      }
      const submitted = Object.keys(values).sort();
      const required = [...state.policy.risk_factor_keys].sort();
      if (JSON.stringify(submitted) !== JSON.stringify(required)) {
        showMessage(message, "Enter every configured risk factor key exactly once.", "warning");
        return;
      }
      state.busy = true;
      assessButton.disabled = true;
      assessButton.textContent = "Calculating…";
      try {
        state.riskAssessment = await request(customerPath("/risk-score"), {
          method: "POST",
          body: { factors: values, risk_category: "CUSTOMER_ONBOARDING", assessment_source: "BRANCH_FAST_TRACK" },
        });
        riskSummary.textContent = `Calculated risk: ${state.riskAssessment.risk_level} (${state.riskAssessment.risk_score}/100).`;
        showMessage(message, riskIsEligible()
          ? `Risk assessment qualifies for fast-track. Maximum permitted score: ${state.policy.max_risk_score}.`
          : "This customer does not meet the tenant's low-risk threshold. Route the application to Compliance.", riskIsEligible() ? "success" : "warning");
      } catch (error) {
        state.riskAssessment = null;
        showMessage(message, error.message || "The risk assessment could not be calculated.", "danger");
      } finally {
        state.busy = false;
        assessButton.disabled = !state.fraudPassed || !owner || !state.policy.risk_factor_keys.length;
        assessButton.textContent = "Calculate risk assessment";
        completeButton.disabled = !state.fraudPassed || !riskIsEligible() || !owner;
      }
    });
    assessButton.disabled = !owner || !state.fraudPassed || !state.policy.risk_factor_keys?.length;
    section.appendChild(assessButton);
    const riskSummary = element("div", "small mt-2 text-secondary", "Risk assessment not run.");
    section.appendChild(riskSummary);

    section.appendChild(element("hr", "my-3"));
    section.appendChild(element("label", "form-label", "Fast-track decision notes"));
    const notes = element("textarea", "form-control");
    notes.rows = 3;
    notes.maxLength = 2000;
    notes.minLength = 10;
    notes.placeholder = "Record the checks completed and why the application qualifies for branch fast-track.";
    notes.disabled = !owner;
    section.appendChild(notes);
    const completeButton = button("Complete branch onboarding", "btn btn-primary mt-3", async () => {
      if (!owner || state.busy) return;
      if (!state.fraudPassed) {
        showMessage(message, "Run and pass document authenticity checks first.", "warning");
        return;
      }
      if (!riskIsEligible()) {
        showMessage(message, "Calculate an eligible LOW risk assessment first.", "warning");
        return;
      }
      if (notes.value.trim().length < 10) {
        showMessage(message, "Enter at least 10 characters of decision notes.", "warning");
        notes.focus();
        return;
      }
      state.busy = true;
      completeButton.disabled = true;
      completeButton.textContent = "Completing onboarding…";
      showMessage(message, "The server is rechecking ownership, evidence, authenticity, risk and compliance eligibility…", "muted");
      try {
        await request(customerPath("/onboarding/branch-fast-track/complete"), {
          method: "POST",
          body: { notes: notes.value.trim() },
        });
        showMessage(message, "Branch fast-track completed. The customer onboarding workflow is now complete.", "success");
        window.setTimeout(() => window.location.reload(), 900);
      } catch (error) {
        state.busy = false;
        completeButton.disabled = false;
        completeButton.textContent = "Complete branch onboarding";
        showMessage(message, error.message || "Branch fast-track could not be completed.", "danger");
      }
    });
    completeButton.disabled = !owner || !state.fraudPassed || !riskIsEligible();
    section.appendChild(completeButton);
    const message = element("div", "small mt-3", "Run the required checks in order. The backend independently validates every requirement when you complete the process.");
    section.appendChild(message);
    target.appendChild(section);
  }

  function renderPanel() {
    const panel = state.panel;
    if (!panel) return;
    state.readOnly = isCaseManager()
      ? !canManageCurrentStep()
      : !canActOnCurrentStep();
    panel.replaceChildren();
    const heading = element("div", "d-flex flex-wrap justify-content-between align-items-start gap-2");
    const title = element("div", "");
    title.append(element("h3", "h5 mb-1", "Identity verification workspace"));
    title.append(element("p", "small text-secondary mb-0", "Complete verification work here without leaving the onboarding workflow."));
    const refresh = button("Refresh cases", "btn btn-sm btn-outline-secondary", () => refreshPanel());
    heading.append(title, refresh);
    panel.appendChild(heading);

    const cases = element("div", "mt-3");
    cases.setAttribute("data-inline-cases", "true");
    panel.appendChild(cases);
    renderCases(cases);
    const inlineMessage = element("div", "small mt-2");
    inlineMessage.setAttribute("data-inline-message", "true");
    panel.appendChild(inlineMessage);

    if (isFastTrackOfficer()) {
      if (!canActOnCurrentStep()) {
        panel.appendChild(alertBox("This onboarding step is not active, or it has already been completed. The verification workspace is read-only.", "warning"));
        state.readOnly = true;
        return;
      }
      if (!isOwner()) {
        panel.appendChild(alertBox("Fast-track is enabled, but only the employee who started this onboarding can run the checks and complete the branch process.", "warning"));
        state.readOnly = true;
        return;
      }
      state.readOnly = false;
      renderFastTrack(panel);
    } else if (isReviewer()) {
      state.readOnly = !canActOnCurrentStep();
      if (state.readOnly) {
        panel.appendChild(alertBox("This step is read-only because it is not the active Identity Verification step.", "secondary"));
      } else {
        panel.appendChild(element("p", "small text-secondary mt-3 mb-0", "Standard verification decisions remain restricted to the Reviewer assigned to each case. Start the review and record an evidence-based decision below."));
      }
    } else if (isCaseManager()) {
      if (state.readOnly) {
        panel.appendChild(alertBox("This step is completed or locked. Case management is read-only here.", "secondary"));
      } else {
        panel.appendChild(alertBox(
          "You can assign or reassign pending cases to an active Reviewer here. The Reviewer remains responsible for starting the review and recording the verification decision.",
          "info"
        ));
      }
    } else {
      state.readOnly = true;
      if (state.role === "CUSTOMERONBOARDINGOFFICER") {
        panel.appendChild(alertBox("Branch fast-track is not currently available. The tenant's branch fast-track setting must be active and at least one active customer risk-scoring rule must be configured. Identity Verification remains assigned to you as the Customer Onboarding Officer. You can still open the Verification workspace to send an exception to an independent Reviewer.", "warning"));
      } else {
        panel.appendChild(alertBox("This account can view verification outcomes but cannot make reviewer decisions. The assigned Reviewer or the authorized branch fast-track officer must complete this step.", "secondary"));
      }
    }
    if (state.readOnly) {
      panel.querySelectorAll("button, input, select, textarea").forEach((control) => { control.disabled = true; });
    }
  }

  async function mountInlinePanel() {
    const content = document.getElementById("step-content");
    if (!content) return;
    const link = Array.from(content.querySelectorAll("a")).find((node) => {
      try { return new URL(node.href, window.location.origin).pathname === "/verification"; }
      catch (_error) { return false; }
    });
    if (!link) return;
    const card = link.closest(".step-action-card") || link.parentElement;
    if (!card || content.querySelector("#fp-inline-verification-tools")) return;

    const panel = element("section", "step-action-card mt-3");
    panel.id = "fp-inline-verification-tools";
    card.after(panel);
    state.panel = panel;
    if (state.initialized) {
      renderPanel();
      return;
    }
    state.initialized = true;
    try {
      state.user = await auth.getCurrentUser();
      state.role = normalize(state.user?.role);
      await loadData();
      renderPanel();

      if (isFastTrackOfficer() && canActOnCurrentStep() && isOwner()) {
        const access = document.getElementById("step-access-message");
        if (access) {
          access.classList.add("d-none");
          access.textContent = "";
        }
        const ownerBadge = document.getElementById("step-owner-badge");
        if (ownerBadge) ownerBadge.textContent = "Customer Onboarding Officer · Fast-track";
        const advance = document.getElementById("advance-step-button");
        if (advance) advance.classList.add("d-none");
        const help = document.getElementById("advance-help");
        if (help) help.textContent = "Complete Identity Verification using the branch fast-track controls above. A successful fast-track action completes the remaining approved workflow transitions.";
      }
    } catch (error) {
      panel.replaceChildren(alertBox(error.message || "Could not load the inline verification workspace.", "danger"));
    }
  }

  async function initialize() {
    if (!/\/steps\/identity-verification\/?$/.test(window.location.pathname)) return;
    const pathParts = window.location.pathname.split("/").filter(Boolean);
    state.customerId = pathParts.length >= 2 ? decodeURIComponent(pathParts[1]) : "";
    if (!state.customerId) return;

    const content = document.getElementById("step-content");
    if (!content) return;
    const observer = new MutationObserver(() => { mountInlinePanel(); });
    observer.observe(content, { childList: true, subtree: true });
    mountInlinePanel();
  }

  window.addEventListener("beforeunload", revokePreviewUrls);
  document.addEventListener("DOMContentLoaded", initialize, { once: true });
})();
