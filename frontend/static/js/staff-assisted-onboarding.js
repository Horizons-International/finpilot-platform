(function () {
  "use strict";

  const api = window.FinPilotApi;
  const auth = window.FinPilotAuth;
  const state = {
    user: null,
    customer: null,
    execution: null,
    documentTypes: [],
    cases: [],
    documents: [],
    processingByDocument: {},
    reviewBundle: null,
    reviewPreviewUrl: null,
  };

  const byId = function (id) { return document.getElementById(id); };
  const text = function (id, value) {
    const element = byId(id);
    if (element) element.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
  };

  function showAlert(id, message, type) {
    const element = byId(id);
    if (!element) return;
    element.className = "alert alert-" + (type || "danger");
    element.textContent = message;
    element.classList.remove("d-none");
  }

  function hideAlert(id) {
    const element = byId(id);
    if (element) element.classList.add("d-none");
  }

  function label(value) {
    return String(value || "unknown")
      .replace(/_/g, " ")
      .toLowerCase()
      .replace(/\b\w/g, function (character) { return character.toUpperCase(); });
  }

  // UserRole.ADMINISTRATOR is serialized by the API as "Administrator".
  // Normalize both enum values and legacy uppercase/underscore forms before
  // applying this presentation-layer guard. The API remains authoritative.
  function normalizeRole(value) {
    if (value && typeof value === "object") {
      value = typeof value.value === "string"
        ? value.value
        : (typeof value.name === "string" ? value.name : "");
    }
    return String(value || "").replace(/[^a-z0-9]/gi, "").toUpperCase();
  }

  function makeElement(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined && value !== null) element.textContent = String(value);
    return element;
  }

  function valueOrNull(value) {
    const trimmed = String(value || "").trim();
    return trimmed ? trimmed : null;
  }

  function showUser(user) {
    const fullName = [user.first_name, user.last_name].filter(Boolean).join(" ").trim();
    const displayName = fullName || user.email || "FinPilot user";
    text("user-name", displayName);
    text("user-role", label(user.role));
    text("user-avatar", displayName.charAt(0).toUpperCase());
  }

  async function signOut() {
    const button = byId("logout-button");
    if (button) button.disabled = true;
    try {
      await auth.logout();
    } finally {
      window.location.replace("/");
    }
  }

  async function requireOnboardingAccess() {
    if (!auth || !auth.hasSession()) {
      window.location.replace("/");
      return false;
    }
    try {
      state.user = await auth.getCurrentUser();
      showUser(state.user);
    } catch (_error) {
      api.session.clear();
      window.location.replace("/");
      return false;
    }

    const role = normalizeRole(state.user.role);
    if (role !== "ADMINISTRATOR" && role !== "CUSTOMERONBOARDINGOFFICER") {
      showAlert("page-alert", "Only Administrators and Customer Onboarding Officers can create customer profiles. Your session is valid, but your role does not permit customer onboarding.", "warning");
      const form = byId("customer-profile-form");
      if (form) Array.from(form.elements).forEach(function (control) { control.disabled = true; });
      return false;
    }
    return true;
  }

  function setStage(activeStage) {
    ["profile", "documents", "workflow"].forEach(function (stage) {
      const node = byId("stage-" + stage);
      if (!node) return;
      node.classList.toggle("active", stage === activeStage);
      node.classList.toggle("complete", stage === "profile" && Boolean(state.customer));
    });
  }

  function customerPayload() {
    const payload = {
      first_name: byId("first-name").value.trim(),
      middle_name: valueOrNull(byId("middle-name").value),
      last_name: byId("last-name").value.trim(),
      email: byId("email").value.trim(),
      phone_number: byId("phone-number").value.trim(),
      date_of_birth: valueOrNull(byId("date-of-birth").value),
      nationality: valueOrNull(byId("nationality").value),
      country_of_residence: valueOrNull(byId("country-of-residence").value),
    };
    Object.keys(payload).forEach(function (key) {
      if (payload[key] === null) delete payload[key];
    });
    return payload;
  }

  async function createCustomer(event) {
    event.preventDefault();
    hideAlert("page-alert");
    const form = byId("customer-profile-form");
    if (!form.reportValidity()) return;

    const button = byId("create-customer-submit");
    button.disabled = true;
    button.textContent = "Creating profile…";
    try {
      const customer = await api.request("/api/v1/customers", {
        method: "POST",
        body: customerPayload(),
      });
      if (!customer || !customer.id) {
        throw new Error("The API did not return the new customer ID. Check the customer directory before trying again.");
      }
      state.customer = customer;
      renderCustomerSummary();
      byId("profile-section").classList.add("d-none");
      byId("onboarding-workspace").classList.remove("d-none");
      setStage("documents");
      await Promise.allSettled([
        startOrLoadWorkflow(),
        loadDocumentTypes(),
        loadVerificationCases(),
      ]);
      await loadAllDocuments();
    } catch (error) {
      showAlert("page-alert", error.message || "Could not create the customer profile.", "danger");
      button.disabled = false;
      button.textContent = "Create profile & continue";
    }
  }

  function renderCustomerSummary() {
    const customer = state.customer;
    const fullName = [customer.first_name, customer.middle_name, customer.last_name].filter(Boolean).join(" ");
    text("created-customer-name", fullName);
    text("created-customer-contact", [customer.email, customer.phone_number].filter(Boolean).join(" · "));
    text("created-customer-id", "Customer ID: " + customer.id);
    text("customer-status-chip", label(customer.status).toUpperCase());
    byId("view-customer-link").href = "/customers/" + encodeURIComponent(customer.id);
  }

  function renderWorkflow() {
    const summary = byId("workflow-summary");
    const list = byId("workflow-steps");
    const retry = byId("retry-workflow-button");
    summary.replaceChildren();
    list.replaceChildren();

    if (!state.execution) {
      summary.appendChild(makeElement("div", "workflow-summary-copy", "The customer profile exists. The onboarding workflow has not started yet."));
      retry.classList.remove("d-none");
      setStage("workflow");
      return;
    }

    retry.classList.add("d-none");
    const status = String(state.execution.status || "UNKNOWN");
    const steps = Array.isArray(state.execution.step_executions) ? state.execution.step_executions : [];
    const completed = steps.filter(function (step) { return String(step.status).toUpperCase() === "COMPLETED"; }).length;
    const total = steps.length;
    const percentage = total ? Math.round((completed / total) * 100) : 0;

    const statusRow = makeElement("div", "workflow-summary-row");
    statusRow.appendChild(makeElement("strong", "", label(status)));
    statusRow.appendChild(makeElement("span", "text-secondary staff-help", total ? completed + " of " + total + " steps completed" : "No workflow steps returned"));
    summary.appendChild(statusRow);

    const progress = makeElement("div", "progress workflow-progress");
    const bar = makeElement("div", "progress-bar");
    bar.style.width = percentage + "%";
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuenow", String(percentage));
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    progress.appendChild(bar);
    summary.appendChild(progress);

    steps.slice().sort(function (a, b) { return Number(a.order_number || 0) - Number(b.order_number || 0); }).forEach(function (step) {
      const row = makeElement("div", "workflow-step-row");
      const stepStatus = String(step.status || "PENDING").toUpperCase();
      const marker = makeElement("span", "workflow-step-marker " + stepStatus.toLowerCase(), "");
      const content = makeElement("div", "workflow-step-content");
      content.appendChild(makeElement("strong", "", step.step_name || "Workflow step"));
      content.appendChild(makeElement("small", "", label(stepStatus) + " · Assigned role: " + label(step.assigned_role)));
      row.appendChild(marker);
      row.appendChild(content);
      list.appendChild(row);
    });

    const activeStep = steps.find(function (step) { return String(step.status).toUpperCase() === "IN_PROGRESS"; });
    if (activeStep) {
      summary.appendChild(makeElement("div", "workflow-current-step", "Current step: " + (activeStep.step_name || "Onboarding")));
    }
    setStage("workflow");
  }

  async function ensureActiveOnboardingWorkflow() {
    const workflow = await api.request("/api/v1/customers/onboarding/workflow/initialize", { method: "POST" });
    if (String(workflow && workflow.status || "").toUpperCase() !== "ACTIVE") {
      const workflowId = workflow && workflow.id ? " Workflow ID: " + workflow.id + "." : "";
      throw new Error("The Customer Onboarding workflow is not active. The default workflow has been initialized in DRAFT for administrator review. Review its steps, then activate it with PATCH /api/v1/workflows/{workflow_id}/status and body {\"status\":\"ACTIVE\"}." + workflowId);
    }
    return workflow;
  }

  async function startOrLoadWorkflow() {
    hideAlert("workflow-alert");
    const customerId = state.customer.id;
    const path = "/api/v1/customers/" + encodeURIComponent(customerId) + "/onboarding";
    try {
      state.execution = await api.request(path);
      renderWorkflow();
      return state.execution;
    } catch (getError) {
      if (getError && getError.status !== 404) {
        showAlert("workflow-alert", getError.message || "Could not retrieve the onboarding workflow.", "warning");
        renderWorkflow();
        return null;
      }
    }

    try {
      await ensureActiveOnboardingWorkflow();
      state.execution = await api.request(path, { method: "POST", body: { intake_channel: "STAFF_ASSISTED" } });
      renderWorkflow();
      return state.execution;
    } catch (startError) {
      // A previous request may have succeeded even when its response was lost.
      try {
        state.execution = await api.request(path);
        renderWorkflow();
        return state.execution;
      } catch (_recheckError) {
        showAlert(
          "workflow-alert",
          "The customer profile was created, but the onboarding workflow could not be started. " +
            (startError.message || "Activate the tenant's Customer Onboarding workflow and try again."),
          "warning"
        );
        renderWorkflow();
        return null;
      }
    }
  }

  async function retryWorkflow() {
    const button = byId("retry-workflow-button");
    button.disabled = true;
    button.textContent = "Starting…";
    try {
      await ensureActiveOnboardingWorkflow();
      state.execution = await api.request(
        "/api/v1/customers/" + encodeURIComponent(state.customer.id) + "/onboarding",
        { method: "POST", body: { intake_channel: "STAFF_ASSISTED" } }
      );
      hideAlert("workflow-alert");
      renderWorkflow();
    } catch (error) {
      // If the workflow is already in progress, GET will return the existing run.
      try {
        state.execution = await api.request("/api/v1/customers/" + encodeURIComponent(state.customer.id) + "/onboarding");
        hideAlert("workflow-alert");
        renderWorkflow();
      } catch (_getError) {
        showAlert("workflow-alert", error.message || "Could not start the onboarding workflow.", "warning");
      }
    } finally {
      button.disabled = false;
      button.textContent = "Start workflow";
    }
  }

  async function loadDocumentTypes() {
    const select = byId("document-type-select");
    select.replaceChildren();
    select.appendChild(new Option("Loading document types…", ""));
    try {
      const types = await api.request("/api/v1/verification-document-types/active");
      state.documentTypes = Array.isArray(types) ? types : [];
      select.replaceChildren();
      select.appendChild(new Option("Select a document type", ""));

      const categories = ["IDENTITY", "ADDRESS"];
      categories.forEach(function (category) {
        const categoryTypes = state.documentTypes.filter(function (item) {
          return String(item.category || "").toUpperCase() === category;
        });
        if (!categoryTypes.length) return;
        const group = document.createElement("optgroup");
        group.label = label(category);
        categoryTypes.forEach(function (item) {
          group.appendChild(new Option(item.name, item.id));
        });
        select.appendChild(group);
      });

      const unsupported = state.documentTypes.filter(function (item) {
        return !categories.includes(String(item.category || "").toUpperCase());
      });
      unsupported.forEach(function (item) {
        select.appendChild(new Option(item.name + " (not supported in this intake flow)", "", true, true));
        select.lastElementChild.disabled = true;
      });

      if (!state.documentTypes.length) {
        select.replaceChildren(new Option("No active document types configured", ""));
        showAlert("document-alert", "Your tenant has no active verification document types. Configure them before uploading customer documents.", "warning");
      } else {
        hideAlert("document-alert");
      }
    } catch (error) {
      select.replaceChildren(new Option("Could not load document types", ""));
      showAlert("document-alert", error.message || "Could not load active verification document types.", "danger");
    }
  }

  async function loadVerificationCases() {
    try {
      const cases = await api.request("/api/v1/customers/" + encodeURIComponent(state.customer.id) + "/verification-cases");
      state.cases = Array.isArray(cases) ? cases : [];
    } catch (error) {
      state.cases = [];
      showAlert("document-alert", "Could not retrieve verification cases: " + (error.message || "Unknown error"), "warning");
    }
  }

  function activeCaseFor(type) {
    return state.cases.find(function (item) {
      const matchingType = String(item.verification_type || "").toUpperCase() === type;
      const status = String(item.status || "").toUpperCase();
      return matchingType && ["NOT_STARTED", "PENDING", "UNDER_REVIEW"].includes(status);
    });
  }

  async function getOrCreateVerificationCase(type) {
    const existing = activeCaseFor(type);
    if (existing) return existing;

    const created = await api.request(
      "/api/v1/customers/" + encodeURIComponent(state.customer.id) + "/verification-cases",
      { method: "POST", body: { verification_type: type } }
    );
    if (!created || !created.id) throw new Error("The verification API did not return a case ID.");
    state.cases.push(created);
    return created;
  }

  function documentProcessingPath(documentId, resource) {
    return "/api/v1/documents/" + encodeURIComponent(documentId) + "/" + resource;
  }

  async function getOptionalProcessingResult(documentId, resource) {
    try {
      return await api.request(documentProcessingPath(documentId, resource));
    } catch (error) {
      if (error && error.status === 404) return null;
      throw error;
    }
  }

  function processingStatus(result, field) {
    if (!result) return "NOT_STARTED";
    return String(result[field] || result.status || "UNKNOWN").toUpperCase();
  }

  async function processDocument(documentId) {
    const progress = { stage: "OCR", error: null };
    state.processingByDocument[documentId] = progress;
    renderDocuments();

    let ocr;
    try {
      ocr = await getOptionalProcessingResult(documentId, "ocr");
    } catch (error) {
      progress.error = error.message || "Could not retrieve the OCR status.";
      state.processingByDocument[documentId] = progress;
      renderDocuments();
      throw new Error(progress.error);
    }
    if (processingStatus(ocr, "status") !== "COMPLETED") {
      try {
        ocr = await api.request(documentProcessingPath(documentId, "ocr"), { method: "POST" });
      } catch (error) {
        // A connection can fail after the server completed the request. Read
        // the latest result before reporting a failure or asking staff to retry.
        const latest = await getOptionalProcessingResult(documentId, "ocr").catch(function () { return null; });
        if (processingStatus(latest, "status") === "COMPLETED") {
          ocr = latest;
        } else {
          progress.error = error.message || "OCR processing failed.";
          state.processingByDocument[documentId] = progress;
          renderDocuments();
          throw new Error(progress.error);
        }
      }
    }

    if (processingStatus(ocr, "status") !== "COMPLETED") {
      progress.error = (ocr && ocr.error_message) || "OCR did not complete successfully.";
      state.processingByDocument[documentId] = progress;
      renderDocuments();
      throw new Error(progress.error);
    }

    progress.stage = "EXTRACTION";
    progress.error = null;
    state.processingByDocument[documentId] = progress;
    renderDocuments();

    let extraction;
    try {
      extraction = await getOptionalProcessingResult(documentId, "extraction");
    } catch (error) {
      progress.error = error.message || "Could not retrieve the extraction status.";
      state.processingByDocument[documentId] = progress;
      renderDocuments();
      throw new Error(progress.error);
    }
    if (processingStatus(extraction, "extraction_status") !== "COMPLETED") {
      try {
        extraction = await api.request(documentProcessingPath(documentId, "extraction"), { method: "POST" });
      } catch (error) {
        const latest = await getOptionalProcessingResult(documentId, "extraction").catch(function () { return null; });
        if (processingStatus(latest, "extraction_status") === "COMPLETED") {
          extraction = latest;
        } else {
          progress.error = (latest && latest.error_message) || error.message || "Data extraction failed.";
          state.processingByDocument[documentId] = progress;
          renderDocuments();
          throw new Error(progress.error);
        }
      }
    }

    if (processingStatus(extraction, "extraction_status") !== "COMPLETED") {
      progress.error = (extraction && extraction.error_message) || "Data extraction did not complete successfully.";
      state.processingByDocument[documentId] = progress;
      renderDocuments();
      throw new Error(progress.error);
    }

    state.processingByDocument[documentId] = { stage: "COMPLETED", error: null };
    return { ocr: ocr, extraction: extraction };
  }

  async function uploadDocument(event) {
    event.preventDefault();
    hideAlert("document-alert");
    const typeId = byId("document-type-select").value;
    const fileInput = byId("document-file");
    const file = fileInput.files && fileInput.files[0];
    const documentType = state.documentTypes.find(function (item) { return item.id === typeId; });

    if (!documentType) {
      showAlert("document-alert", "Select an active document type before uploading.", "warning");
      return;
    }
    if (!file) {
      showAlert("document-alert", "Choose a document file before uploading.", "warning");
      return;
    }

    const category = String(documentType.category || "").toUpperCase();
    if (!["IDENTITY", "ADDRESS"].includes(category)) {
      showAlert("document-alert", "This document category is not supported by the individual customer verification endpoint.", "warning");
      return;
    }

    const button = byId("upload-document-button");
    button.disabled = true;
    button.textContent = "Uploading…";
    let uploadedDocument = null;
    try {
      const verificationCase = await getOrCreateVerificationCase(category);
      const formData = new FormData();
      formData.append("document_type_id", documentType.id);
      formData.append("file", file, file.name);
      uploadedDocument = await api.request(
        "/api/v1/customers/" + encodeURIComponent(state.customer.id) +
          "/verification-cases/" + encodeURIComponent(verificationCase.id) + "/documents",
        { method: "POST", body: formData }
      );
      fileInput.value = "";
      byId("document-type-select").value = "";
      await loadAllDocuments();

      if (!uploadedDocument || !uploadedDocument.id) {
        throw new Error("The document was uploaded, but the API did not return its document ID. Check the uploaded documents list before trying again.");
      }

      button.textContent = "Running OCR…";
      try {
        await processDocument(uploadedDocument.id);
        await loadAllDocuments();
        showAlert("document-alert", "Document uploaded. OCR and data extraction completed. The extracted information is ready for staff review; the document has not been approved.", "success");
      } catch (processingError) {
        await loadAllDocuments();
        showAlert("document-alert", "The document was uploaded successfully, but automatic processing did not finish: " + (processingError.message || "Unknown processing error") + " The file remains saved; use Retry processing beside the document.", "warning");
      }
    } catch (error) {
      showAlert("document-alert", error.message || "Document upload failed.", "danger");
      if (uploadedDocument && uploadedDocument.id) await loadAllDocuments();
    } finally {
      button.disabled = false;
      button.textContent = "Upload";
    }
  }

  async function loadAllDocuments() {
    const results = await Promise.all(state.cases.map(async function (verificationCase) {
      try {
        const response = await api.request(
          "/api/v1/customers/" + encodeURIComponent(state.customer.id) +
            "/verification-cases/" + encodeURIComponent(verificationCase.id) + "/documents"
        );
        const documents = response && Array.isArray(response.documents) ? response.documents : [];
        return documents.map(function (item) {
          return Object.assign({}, item, { verification_type: verificationCase.verification_type });
        });
      } catch (_error) {
        return [];
      }
    }));

    const documents = results.flat();
    state.documents = await Promise.all(documents.map(async function (item) {
      try {
        const values = await Promise.all([
          getOptionalProcessingResult(item.id, "ocr"),
          getOptionalProcessingResult(item.id, "extraction"),
        ]);
        return Object.assign({}, item, { ocr_result: values[0], extraction_result: values[1] });
      } catch (error) {
        return Object.assign({}, item, { processing_load_error: error.message || "Processing status unavailable." });
      }
    }));
    renderDocuments();
    renderDocumentRequirements();
  }

  function renderDocumentRequirements() {
    const container = byId("document-requirements-checklist");
    if (!container) return;
    container.replaceChildren();

    const requirements = [
      { category: "IDENTITY", title: "Identity document", description: "At least one identity document" },
      { category: "ADDRESS", title: "Proof of address", description: "At least one address document" },
    ];
    let satisfiedCount = 0;

    requirements.forEach(function (requirement) {
      const available = state.documentTypes.some(function (item) {
        return String(item.category || "").toUpperCase() === requirement.category;
      });
      const documents = state.documents.filter(function (item) {
        const status = String(item.status || "").toUpperCase();
        return String(item.verification_type || "").toUpperCase() === requirement.category &&
          !["REJECTED", "EXPIRED"].includes(status);
      });
      const satisfied = available && documents.length > 0;
      if (satisfied) satisfiedCount += 1;

      const row = makeElement("div", "document-requirement-row");
      const mark = makeElement("span", "document-requirement-mark " + (satisfied ? "complete" : (available ? "missing" : "unavailable")), satisfied ? "✓" : (available ? "!" : "–"));
      const details = makeElement("div", "document-requirement-copy");
      details.appendChild(makeElement("strong", "", requirement.title));
      details.appendChild(makeElement("small", "", available ? requirement.description : "No active document type is configured for this category."));
      const stateLabel = makeElement("span", "document-requirement-state " + (satisfied ? "complete" : "pending"), satisfied ? "Received" : (available ? "Missing" : "Not configured"));
      row.append(mark, details, stateLabel);
      container.appendChild(row);
    });

    const allSatisfied = satisfiedCount === requirements.length;
    const summary = byId("document-requirements-summary");
    if (summary) {
      summary.className = "document-requirements-summary " + (allSatisfied ? "complete" : "pending");
      summary.textContent = allSatisfied
        ? "Baseline collection checklist satisfied. Documents may still be processing or awaiting review."
        : "Collection checklist: " + satisfiedCount + " of " + requirements.length + " required categories received.";
    }
  }

  function appendExtractionPreview(container, extraction) {
    if (!extraction || processingStatus(extraction, "extraction_status") !== "COMPLETED") return;
    const fields = [
      ["First name", extraction.first_name],
      ["Middle name", extraction.middle_name],
      ["Last name", extraction.last_name],
      ["Date of birth", extraction.date_of_birth],
      ["Nationality", extraction.nationality],
      ["Document number", extraction.document_number],
      ["Expiry date", extraction.expiry_date],
      ["Address", extraction.address],
    ].filter(function (field) { return field[1] !== null && field[1] !== undefined && field[1] !== ""; });
    if (!fields.length) return;

    const disclosure = document.createElement("details");
    disclosure.className = "document-extraction-preview";
    disclosure.appendChild(makeElement("summary", "", "View extracted fields (" + fields.length + ")"));
    const list = makeElement("dl", "document-extraction-fields");
    fields.forEach(function (field) {
      list.appendChild(makeElement("dt", "", field[0]));
      list.appendChild(makeElement("dd", "", field[1]));
    });
    disclosure.appendChild(list);
    container.appendChild(disclosure);
  }

  function reviewPath(documentId, suffix) {
    return "/api/v1/documents/" + encodeURIComponent(documentId) + "/review" + (suffix || "");
  }

  function closeDocumentReview() {
    if (state.reviewPreviewUrl) {
      URL.revokeObjectURL(state.reviewPreviewUrl);
      state.reviewPreviewUrl = null;
    }
    state.reviewBundle = null;
    const panel = byId("document-review-panel");
    if (panel) panel.classList.add("d-none");
    const preview = byId("review-document-preview");
    if (preview) preview.replaceChildren();
  }

  function reviewLabel(value) {
    return label(String(value || "").replace(/([a-z])([A-Z])/g, "$1 $2"));
  }

  function appendReviewInput(container, fieldName, value, options) {
    const settings = options || {};
    const column = makeElement("div", settings.fullWidth ? "col-12" : "col-12 col-md-6");
    const labelNode = makeElement("label", "form-label", reviewLabel(fieldName));
    const input = makeElement(settings.multiline ? "textarea" : "input", "form-control");
    const id = "review-field-" + String(fieldName).replace(/[^a-z0-9_-]/gi, "-");
    labelNode.htmlFor = id;
    input.id = id;
    if (settings.multiline) {
      input.rows = 2;
    } else {
      input.type = settings.date ? "date" : "text";
    }
    input.maxLength = settings.maxLength || 2000;
    input.value = value === null || value === undefined ? "" : String(value);
    input.setAttribute("data-review-field", fieldName);
    if (settings.additional) input.setAttribute("data-additional-field", fieldName);
    column.append(labelNode, input);
    container.appendChild(column);
  }

  function renderReviewWarnings(extraction) {
    const container = byId("review-warnings");
    container.replaceChildren();
    const fields = extraction.additional_fields || {};
    if (fields.is_synthetic_sample === true) {
      container.appendChild(makeElement(
        "div",
        "review-warning-item critical",
        "Fictional test sample detected. This is not valid identity or address evidence. Approval is available only when the backend explicitly enables synthetic-document approval in development/testing."
      ));
    }
    (Array.isArray(extraction.validation_warnings) ? extraction.validation_warnings : []).forEach(function (warning) {
      container.appendChild(makeElement("div", "review-warning-item", warning));
    });
    if (!container.childElementCount) {
      container.appendChild(makeElement("div", "text-success staff-help", "No extraction validation warnings were returned. Still compare every field with the original document."));
    }
  }

  function renderDocumentPreview(bundle) {
    const container = byId("review-document-preview");
    container.replaceChildren();
    if (!state.reviewPreviewUrl) {
      container.appendChild(makeElement("div", "document-empty", "The preview could not be loaded. Use the recognized OCR text and the stored source file to verify the values."));
      return;
    }
    const fileType = String(bundle.document.file_type || "").toLowerCase();
    if (fileType.indexOf("image/") === 0) {
      const image = makeElement("img", "", "");
      image.src = state.reviewPreviewUrl;
      image.alt = "Uploaded document scan";
      container.appendChild(image);
    } else {
      const frame = makeElement("iframe", "", "");
      frame.src = state.reviewPreviewUrl;
      frame.title = "Uploaded PDF document";
      frame.loading = "lazy";
      container.appendChild(frame);
    }
  }

  function renderDocumentReview() {
    const bundle = state.reviewBundle;
    if (!bundle) return;
    const documentRecord = bundle.document;
    const extraction = bundle.extraction;
    const additional = extraction.additional_fields || {};
    const reviewStatus = String(extraction.review_status || "PENDING_REVIEW").toUpperCase();
    const pending = reviewStatus === "PENDING_REVIEW";
    const synthetic = additional.is_synthetic_sample === true;
    const typeMismatch = (Array.isArray(extraction.validation_warnings) ? extraction.validation_warnings : [])
      .some(function (warning) { return String(warning).toLowerCase().startsWith("document type mismatch:"); });

    text("document-review-title", "Review " + (documentRecord.file_name || "document"));
    text("review-document-subtitle", (documentRecord.file_type || "Document") + " · " + (documentRecord.file_size || 0).toLocaleString() + " bytes");
    text("review-status-chip", label(reviewStatus));
    byId("review-status-chip").className = "status-chip review-status-" + reviewStatus.toLowerCase();
    text("review-detected-type", "Detected type: " + label(extraction.detected_document_type || "unknown"));
    text("review-ocr-text", bundle.ocr_result && bundle.ocr_result.extracted_text ? bundle.ocr_result.extracted_text : "No recognized text is available.");

    renderDocumentPreview(bundle);
    renderReviewWarnings(extraction);

    const canonical = byId("review-canonical-fields");
    canonical.replaceChildren();
    [
      ["first_name", extraction.first_name, false],
      ["middle_name", extraction.middle_name, false],
      ["last_name", extraction.last_name, false],
      ["date_of_birth", extraction.date_of_birth, true],
      ["nationality", extraction.nationality, false],
      ["document_number", extraction.document_number, false],
      ["expiry_date", extraction.expiry_date, true],
      ["address", extraction.address, false],
    ].forEach(function (field) {
      appendReviewInput(canonical, field[0], field[1], { date: field[2], multiline: field[0] === "address", fullWidth: field[0] === "address" });
    });

    const additionalContainer = byId("review-additional-fields");
    additionalContainer.replaceChildren();
    const readOnlyContainer = byId("review-readonly-fields");
    readOnlyContainer.replaceChildren();
    const additionalEntries = Object.keys(additional).sort().filter(function (key) {
      return key !== "is_synthetic_sample" && key !== "uploaded_document_type";
    });
    additionalEntries.forEach(function (key) {
      const value = additional[key];
      const isDate = /(^|_)(date|start|end)$/.test(key) || key.indexOf("date") >= 0;
      appendReviewInput(additionalContainer, key, value, {
        additional: true,
        date: isDate && /^\d{4}-\d{2}-\d{2}$/.test(String(value || "")),
        multiline: key === "service_address" || key === "billing_address",
      });
    });
    ["uploaded_document_type", "is_synthetic_sample"].forEach(function (key) {
      if (Object.prototype.hasOwnProperty.call(additional, key)) {
        const item = makeElement("span", "review-readonly-field");
        item.appendChild(makeElement("strong", "", reviewLabel(key) + ":"));
        item.appendChild(makeElement("span", "", String(additional[key])));
        readOnlyContainer.appendChild(item);
      }
    });
    if (!additionalEntries.length && !readOnlyContainer.childElementCount) {
      additionalContainer.appendChild(makeElement("div", "col-12 document-empty", "No document-specific fields were extracted."));
    }

    const save = byId("save-document-review");
    const approve = byId("approve-document-review");
    const reject = byId("reject-document-review");
    const reasonPanel = byId("review-rejection-fields");
    [save, approve, reject].forEach(function (button) {
      button.classList.toggle("d-none", !pending);
      button.disabled = !pending;
    });
    reasonPanel.classList.toggle("d-none", !pending);
    byId("review-readonly-note").classList.toggle("d-none", pending);
    Array.from(byId("document-review-form").elements).forEach(function (control) {
      if (control.id !== "review-rejection-reason") control.disabled = !pending;
    });
    approve.disabled = !pending || typeMismatch;
    approve.title = typeMismatch
      ? "Re-upload this file under the matching document type before approval."
      : (synthetic
        ? "Testing-only: the backend must enable ALLOW_SYNTHETIC_DOCUMENT_APPROVAL in development/testing."
        : "Approval applies supported identity fields to the customer profile.");
  }

  async function openDocumentReview(documentId) {
    closeDocumentReview();
    const panel = byId("document-review-panel");
    panel.classList.remove("d-none");
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
    showAlert("review-alert", "Loading document, OCR text, and extracted fields…", "info");
    try {
      state.reviewBundle = await api.request(reviewPath(documentId));
      try {
        const preview = await api.requestBlob("/api/v1/documents/" + encodeURIComponent(documentId) + "/preview");
        state.reviewPreviewUrl = URL.createObjectURL(preview.blob);
      } catch (previewError) {
        state.reviewPreviewUrl = null;
        showAlert("review-alert", "The review data loaded, but the original file preview failed: " + (previewError.message || "Preview unavailable."), "warning");
      }
      renderDocumentReview();
      if (!byId("review-alert").classList.contains("alert-warning")) hideAlert("review-alert");
    } catch (error) {
      showAlert("review-alert", error.message || "Could not load this document for review.", "danger");
    }
  }

  function buildReviewUpdatePayload() {
    const payload = { additional_fields: {} };
    Array.from(byId("review-canonical-fields").querySelectorAll("[data-review-field]")).forEach(function (input) {
      const value = String(input.value || "").trim();
      payload[input.getAttribute("data-review-field")] = value || null;
    });
    Array.from(byId("review-additional-fields").querySelectorAll("[data-additional-field]")).forEach(function (input) {
      const key = input.getAttribute("data-additional-field");
      payload.additional_fields[key] = String(input.value || "").trim();
    });
    return payload;
  }

  async function saveDocumentReview(event) {
    event.preventDefault();
    if (!state.reviewBundle) return;
    const button = byId("save-document-review");
    button.disabled = true;
    button.textContent = "Saving…";
    try {
      const updated = await api.request(reviewPath(state.reviewBundle.document.id), {
        method: "PATCH",
        body: buildReviewUpdatePayload(),
      });
      state.reviewBundle.extraction = updated;
      renderDocumentReview();
      showAlert("review-alert", "Corrections saved. The extraction is still pending review until it is explicitly approved or rejected.", "success");
      await loadAllDocuments();
    } catch (error) {
      showAlert("review-alert", error.message || "Could not save review corrections.", "danger");
    } finally {
      button.textContent = "Save corrections";
      button.disabled = false;
      if (state.reviewBundle) renderDocumentReview();
    }
  }

  async function approveDocumentReview() {
    if (!state.reviewBundle) return;
    if (!window.confirm("Approve this extraction? Supported identity fields will be applied to the customer profile. This does not complete the separate verification case.")) return;
    const button = byId("approve-document-review");
    button.disabled = true;
    try {
      const updated = await api.request(reviewPath(state.reviewBundle.document.id) + "/approve", { method: "POST" });
      state.reviewBundle.extraction = updated;
      renderDocumentReview();
      showAlert("review-alert", "Extraction approved. Supported identity fields were applied to the customer profile.", "success");
      await loadAllDocuments();
    } catch (error) {
      showAlert("review-alert", error.message || "Could not approve this extraction.", "danger");
    } finally {
      if (state.reviewBundle) renderDocumentReview();
    }
  }

  async function rejectDocumentReview() {
    if (!state.reviewBundle) return;
    const reason = String(byId("review-rejection-reason").value || "").trim();
    if (!reason) {
      showAlert("review-alert", "Enter a reason before rejecting this document.", "warning");
      byId("review-rejection-reason").focus();
      return;
    }
    const button = byId("reject-document-review");
    button.disabled = true;
    try {
      const updated = await api.request(reviewPath(state.reviewBundle.document.id) + "/reject", {
        method: "POST",
        body: { reason: reason },
      });
      state.reviewBundle.extraction = updated;
      renderDocumentReview();
      showAlert("review-alert", "Extraction rejected. The decision and reason have been recorded.", "success");
      await loadAllDocuments();
    } catch (error) {
      showAlert("review-alert", error.message || "Could not reject this extraction.", "danger");
    } finally {
      if (state.reviewBundle) renderDocumentReview();
    }
  }

  async function retryDocumentProcessing(documentId, button) {
    button.disabled = true;
    button.textContent = "Processing…";
    try {
      await processDocument(documentId);
      await loadAllDocuments();
      showAlert("document-alert", "OCR and data extraction completed. The extracted information is ready for staff review.", "success");
    } catch (error) {
      await loadAllDocuments();
      showAlert("document-alert", error.message || "Document processing could not be completed.", "warning");
    } finally {
      button.disabled = false;
      button.textContent = "Retry processing";
    }
  }

  function renderDocuments() {
    const container = byId("uploaded-documents");
    container.replaceChildren();
    const documents = state.documents.slice().sort(function (a, b) {
      return String(b.created_at || "").localeCompare(String(a.created_at || ""));
    });
    text("document-count-chip", documents.length + " uploaded");

    if (!documents.length) {
      container.appendChild(makeElement("div", "document-empty", "No documents uploaded yet."));
      renderDocumentRequirements();
      return;
    }

    const typeNames = new Map(state.documentTypes.map(function (item) { return [item.id, item.name]; }));
    documents.forEach(function (item) {
      const row = makeElement("div", "uploaded-document-row");
      const icon = makeElement("div", "uploaded-document-icon", String(item.file_type || "FILE").toUpperCase().includes("PDF") ? "PDF" : "FILE");
      const details = makeElement("div", "uploaded-document-details");
      details.appendChild(makeElement("strong", "", item.file_name || "Uploaded document"));
      const category = item.verification_type ? label(item.verification_type) : "Verification";
      const typeName = typeNames.get(item.document_type_id) || "Document";
      details.appendChild(makeElement("small", "", typeName + " · " + category + " · " + label(item.status)));

      const ocrStatus = processingStatus(item.ocr_result, "status");
      const extractionStatus = processingStatus(item.extraction_result, "extraction_status");
      const activeProcessing = state.processingByDocument[item.id];
      let ocrCopy = item.ocr_result ? "OCR " + label(ocrStatus) : "OCR not started";
      let extractionCopy = item.extraction_result ? "Extraction " + label(extractionStatus) : "Extraction not started";
      if (activeProcessing && activeProcessing.stage === "OCR" && !activeProcessing.error) {
        ocrCopy = "OCR processing…";
        extractionCopy = "Extraction waiting";
      } else if (activeProcessing && activeProcessing.stage === "EXTRACTION" && !activeProcessing.error) {
        ocrCopy = "OCR completed";
        extractionCopy = "Extraction processing…";
      } else if (activeProcessing && activeProcessing.error) {
        ocrCopy = "Processing requires attention";
      }
      details.appendChild(makeElement("small", "document-processing-status", ocrCopy + " · " + extractionCopy));

      if (activeProcessing && activeProcessing.error) {
        details.appendChild(makeElement("small", "text-danger", activeProcessing.error));
      } else if (item.processing_load_error) {
        details.appendChild(makeElement("small", "text-danger", item.processing_load_error));
      } else if (item.ocr_result && item.ocr_result.error_message) {
        details.appendChild(makeElement("small", "text-danger", item.ocr_result.error_message));
      } else if (item.extraction_result && item.extraction_result.error_message) {
        details.appendChild(makeElement("small", "text-danger", item.extraction_result.error_message));
      }

      appendExtractionPreview(details, item.extraction_result);
      row.appendChild(icon);
      row.appendChild(details);

      const created = item.created_at ? new Date(item.created_at) : null;
      row.appendChild(makeElement("span", "uploaded-document-date", created && !Number.isNaN(created.getTime()) ? created.toLocaleString() : ""));

      const isProcessing = activeProcessing && !activeProcessing.error && ["OCR", "EXTRACTION"].includes(activeProcessing.stage);
      if (extractionStatus !== "COMPLETED" && !isProcessing) {
        const retry = makeElement("button", "btn btn-sm btn-outline-primary document-retry-button", "Retry processing");
        retry.type = "button";
        retry.addEventListener("click", function () { retryDocumentProcessing(item.id, retry); });
        row.appendChild(retry);
      }
      if (extractionStatus === "COMPLETED") {
        const review = makeElement("button", "btn btn-sm btn-outline-primary document-retry-button", "Review fields");
        review.type = "button";
        const reviewStatus = String((item.extraction_result || {}).review_status || "PENDING_REVIEW").toUpperCase();
        review.title = "Open field-by-field review · " + label(reviewStatus);
        review.addEventListener("click", function () { openDocumentReview(item.id); });
        row.appendChild(review);
      }
      container.appendChild(row);
    });
  }

  function startAnotherCustomer() {
    window.location.assign("/customers/new");
  }

  async function start() {
    const logout = byId("logout-button");
    if (logout) logout.addEventListener("click", signOut);
    window.addEventListener("finpilot:session-expired", function () { window.location.replace("/"); });

    if (!await requireOnboardingAccess()) return;

    byId("customer-profile-form").addEventListener("submit", createCustomer);
    byId("document-upload-form").addEventListener("submit", uploadDocument);
    byId("retry-workflow-button").addEventListener("click", retryWorkflow);
    byId("start-another-customer").addEventListener("click", startAnotherCustomer);
    byId("document-review-form").addEventListener("submit", saveDocumentReview);
    byId("approve-document-review").addEventListener("click", approveDocumentReview);
    byId("reject-document-review").addEventListener("click", rejectDocumentReview);
    byId("close-document-review").addEventListener("click", closeDocumentReview);
    window.addEventListener("beforeunload", function () {
      if (state.reviewPreviewUrl) URL.revokeObjectURL(state.reviewPreviewUrl);
    });
  }

  document.addEventListener("DOMContentLoaded", start);
})();
