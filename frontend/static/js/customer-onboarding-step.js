(function () {
  "use strict";

  const api = window.FinPilotApi;
  const auth = window.FinPilotAuth;
  const STEPS = [
    { slug: "create-account", name: "Create Account", defaultRole: "Customer Onboarding Officer", description: "Confirm the customer record was created for the person being served." },
    { slug: "customer-information", name: "Customer Information", defaultRole: "Customer Onboarding Officer", description: "Review and correct the customer's personal and contact information." },
    { slug: "address-collection", name: "Address Collection", defaultRole: "Customer Onboarding Officer", description: "Record at least one complete current customer address and select the primary address." },
    { slug: "document-upload", name: "Document Upload", defaultRole: "Customer Onboarding Officer", description: "Collect identity and address evidence, then complete OCR and extraction review." },
    { slug: "identity-verification", name: "Identity Verification", defaultRole: "Customer Onboarding Officer", description: "The Customer Onboarding Officer completes the identity checks. Eligible low-risk cases can use branch fast-track; exceptions are sent to an independent Reviewer." },
    { slug: "compliance-review", name: "Compliance Review", defaultRole: "Compliance Officer", description: "Review compliance cases, screening outcomes and any escalations." },
    { slug: "approved", name: "Approved", defaultRole: "Compliance Officer", description: "Record the final approval after all preceding work and decisions are complete." }
  ];

  const state = {
    customerId: "",
    user: null,
    progress: null,
    customer: null,
    execution: null,
    stepExecutions: [],
    currentIndex: -1,
    selectedIndex: -1,
    addresses: [],
    complianceCases: [],
    verificationCases: [],
    profileSaved: false,
    acknowledgement: false,
    isLoading: false,
    singleEmployeeMode: false,
    documentTypes: [],
    documents: [],
    processing: new Set(),
    reviewBundle: null,
    previewUrl: null,
    reviewDocumentId: null,
    docUI: null,
    refreshInFlight: false,
    lastRefreshAt: 0,
  };

  const byId = function (id) { return document.getElementById(id); };
  const normalize = function (value) { return String(value || "").replace(/[^a-z0-9]/gi, "").toUpperCase(); };

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function setText(id, value) {
    const node = byId(id);
    if (node) node.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
  }

  function showAlert(message, kind) {
    const node = byId("onboarding-alert");
    if (!node) return;
    node.className = "alert alert-" + (kind || "danger");
    node.textContent = message;
    node.classList.remove("d-none");
  }

  function hideAlert() {
    const node = byId("onboarding-alert");
    if (node) node.classList.add("d-none");
  }

  function label(value) {
    return String(value || "Unknown").replace(/_/g, " ").toLowerCase().replace(/\b\w/g, function (c) { return c.toUpperCase(); });
  }

  function routeFor(index) {
    return "/customers/" + encodeURIComponent(state.customerId) + "/onboarding/steps/" + STEPS[index].slug;
  }

  function activeStepIndex() {
    return state.stepExecutions.findIndex(function (item) {
      return String(item.status || "").toUpperCase() === "IN_PROGRESS";
    });
  }

  function roleCanAdvance(step) {
    if (!state.user || !step) return false;
    const userRole = normalize(state.user.role);
    const stepRole = normalize(step.assigned_role || STEPS[state.selectedIndex].defaultRole);
    if (userRole === "ADMINISTRATOR") return true;
    if (userRole === stepRole) return true;
    if (state.singleEmployeeMode && userRole === "CUSTOMERONBOARDINGOFFICER" && stepRole === "COMPLIANCEOFFICER") {
      return true;
    }
    return false;
  }

  async function request(path, options) {
    return api.request(path, options || {});
  }

  function customerPath(suffix) {
    return "/api/v1/customers/" + encodeURIComponent(state.customerId) + (suffix || "");
  }

  function documentPath(id, suffix) {
    return "/api/v1/documents/" + encodeURIComponent(id) + (suffix || "");
  }

  function caseDocumentsPath(caseId) {
    return customerPath("/verification-cases/" + encodeURIComponent(caseId) + "/documents");
  }

  function renderCustomerHeader() {
    const c = state.customer || {};
    const fullName = [c.first_name, c.middle_name, c.last_name].filter(Boolean).join(" ");
    setText("onboarding-customer-name", fullName || "Customer onboarding");
    setText("onboarding-customer-meta", [c.email, c.phone_number, "Customer ID: " + state.customerId].filter(Boolean).join(" · "));
    byId("customer-profile-link").href = "/customers/" + encodeURIComponent(state.customerId);
    byId("back-to-profile-button").href = "/customers/" + encodeURIComponent(state.customerId);
  }

  function renderProgress() {
    const completed = state.stepExecutions.filter(function (s) { return String(s.status).toUpperCase() === "COMPLETED"; }).length;
    const pct = state.stepExecutions.length ? Math.round(completed / state.stepExecutions.length * 100) : 0;
    setText("workflow-progress-label", completed + " of " + state.stepExecutions.length + " steps completed");
    const bar = byId("workflow-progress-bar");
    bar.style.width = pct + "%";
    bar.setAttribute("aria-valuenow", String(pct));
    setText("workflow-status-chip", label(state.execution.status));
  }

  function renderNavigation() {
    const nav = byId("onboarding-step-nav");
    nav.replaceChildren();
    STEPS.forEach(function (definition, index) {
      const executionStep = state.stepExecutions[index] || {};
      const status = String(executionStep.status || "PENDING").toUpperCase();
      const item = document.createElement("a");
      item.className = "onboarding-nav-item";
      if (index === state.selectedIndex) item.classList.add("active");
      if (status === "COMPLETED") item.classList.add("completed");
      if (index > state.currentIndex) item.classList.add("locked");
      item.href = routeFor(index);
      item.setAttribute("aria-label", "Open step " + (index + 1) + ": " + definition.name);
      const number = make("span", "onboarding-nav-number", status === "COMPLETED" ? "✓" : String(index + 1));
      const copy = make("span", "onboarding-nav-copy");
      copy.appendChild(make("strong", "", definition.name));
      copy.appendChild(make("small", "", label(status) + " · " + (executionStep.assigned_role || definition.defaultRole)));
      item.append(number, copy);
      item.addEventListener("click", function (event) {
        if (index > state.currentIndex) {
          event.preventDefault();
          showAccessMessage("This step is locked until the previous steps have been completed.", "warning");
        }
      });
      nav.appendChild(item);
    });
  }

  function showAccessMessage(message, kind) {
    const node = byId("step-access-message");
    node.className = "alert alert-" + (kind || "info") + " mt-3";
    node.textContent = message;
    node.classList.remove("d-none");
  }

  function hideAccessMessage() {
    const node = byId("step-access-message");
    node.classList.add("d-none");
    node.textContent = "";
  }

  function appendField(container, labelText, value) {
    const item = make("div", "step-info-item");
    item.appendChild(make("span", "", labelText));
    item.appendChild(make("strong", "", value || "Not provided"));
    container.appendChild(item);
  }

  function appendInfoGrid(container, fields) {
    const grid = make("div", "step-info-grid");
    fields.forEach(function (field) { appendField(grid, field[0], field[1]); });
    container.appendChild(grid);
  }

  function createAcknowledgement(container, text) {
    const wrapper = make("div", "step-checklist");
    const labelNode = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = false;
    input.addEventListener("change", function () {
      state.acknowledgement = input.checked;
      updateAdvanceState();
    });
    labelNode.append(input, make("span", "", text));
    wrapper.appendChild(labelNode);
    container.appendChild(wrapper);
  }

  function currentDefinition() {
    return STEPS[state.selectedIndex];
  }

  function currentExecutionStep() {
    return state.stepExecutions[state.selectedIndex] || null;
  }

  function isViewingCurrentStep() {
    return state.selectedIndex === state.currentIndex;
  }

  function setStepHeader() {
    const definition = currentDefinition();
    const executionStep = currentExecutionStep() || {};
    setText("step-kicker", "STEP " + (state.selectedIndex + 1) + " OF " + STEPS.length);
    setText("step-title", definition.name);
    setText("step-description", definition.description);
    setText("step-owner-badge", executionStep.assigned_role || definition.defaultRole);
    const accessNode = byId("step-access-message");
    if (state.selectedIndex > state.currentIndex) {
      showAccessMessage("This step is locked. Complete the active step before opening it.", "warning");
    } else if (state.selectedIndex < state.currentIndex || String(executionStep.status).toUpperCase() === "COMPLETED") {
      showAccessMessage("This step has already been completed. It is available for read-only review.", "success");
    } else if (!roleCanAdvance(executionStep)) {
      showAccessMessage("This step is assigned to " + (executionStep.assigned_role || definition.defaultRole) + ". Sign in with that role to perform and advance this step.", "warning");
    } else {
      accessNode.classList.add("d-none");
      accessNode.textContent = "";
    }
  }

  function renderCreateAccount(container) {
    const c = state.customer;
    const card = make("div", "step-action-card");
    card.appendChild(make("h3", "", "Confirm customer account"));
    card.appendChild(make("p", "", "The customer profile was created before this workflow execution. Confirm that the correct person and record are selected before continuing."));
    appendInfoGrid(card, [
      ["Customer", [c.first_name, c.middle_name, c.last_name].filter(Boolean).join(" ")],
      ["Customer ID", c.id],
      ["Email", c.email],
      ["Phone", c.phone_number],
      ["Profile status", label(c.status)],
      ["Intake channel", state.progress.intake_channel || "STAFF_ASSISTED"],
    ]);
    container.appendChild(card);
    createAcknowledgement(container, "I confirmed that this customer profile belongs to the customer present for onboarding.");
  }

  function renderCustomerInformation(container) {
    const c = state.customer;
    state.stepDataReady = false;
    const form = make("form", "step-form-grid");
    form.noValidate = true;
    const fields = [
      ["first_name", "First name", c.first_name, "text", true],
      ["middle_name", "Middle name", c.middle_name, "text", false],
      ["last_name", "Last name", c.last_name, "text", true],
      ["date_of_birth", "Date of birth", c.date_of_birth ? String(c.date_of_birth).slice(0, 10) : "", "date", false],
      ["nationality", "Nationality", c.nationality, "text", false],
      ["country_of_residence", "Country of residence", c.country_of_residence, "text", false],
      ["email", "Email address", c.email, "email", true],
      ["phone_number", "Phone number", c.phone_number, "tel", true],
    ];
    const inputs = {};
    fields.forEach(function (field) {
      const wrapper = make("div", "");
      const labelNode = make("label", "form-label", field[1]);
      const input = make("input", "form-control");
      input.type = field[3];
      input.name = field[0];
      input.value = field[2] || "";
      if (field[4]) input.required = true;
      labelNode.htmlFor = "customer-field-" + field[0];
      input.id = labelNode.htmlFor;
      wrapper.append(labelNode, input);
      form.appendChild(wrapper);
      inputs[field[0]] = input;
    });
    const action = make("div", "full-width d-flex flex-wrap gap-2 align-items-center");
    const save = make("button", "btn btn-outline-primary", "Save customer information");
    save.type = "submit";
    const saved = make("span", "small text-secondary", "Save your changes before advancing.");
    action.append(save, saved);
    form.appendChild(action);
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!form.reportValidity()) return;
      save.disabled = true;
      save.textContent = "Saving…";
      const payload = {};
      Object.keys(inputs).forEach(function (key) {
        const value = String(inputs[key].value || "").trim();
        payload[key] = value || null;
      });
      try {
        state.customer = await request(customerPath(""), { method: "PUT", body: payload });
        state.profileSaved = true;
        state.stepDataReady = true;
        saved.textContent = "Customer information saved.";
        saved.className = "small text-success";
        renderCustomerHeader();
        updateAdvanceState();
      } catch (error) {
        saved.textContent = error.message || "Could not save customer information.";
        saved.className = "small text-danger";
      } finally {
        save.disabled = false;
        save.textContent = "Save customer information";
      }
    });
    container.appendChild(make("p", "text-secondary small", "Check names, date of birth, nationality, country of residence and contact details against the information supplied by the customer."));
    container.appendChild(form);
    createAcknowledgement(container, "I have reviewed the information and confirmed it is accurate.");
  }

  function hasCompletePrimaryAddress(addresses) {
    return (Array.isArray(addresses) ? addresses : []).some(function (address) {
      return Boolean(address.is_primary) && ["address_line_1", "city", "country"].every(function (field) {
        return String(address[field] || "").trim().length > 0;
      });
    });
  }

  function renderAddressList(container) {
    const list = make("div", "step-address-list");
    if (!state.addresses.length) {
      list.appendChild(make("div", "step-address-empty", "No address has been recorded yet. Add a residential or mailing address below."));
    } else {
      state.addresses.forEach(function (address) {
        const row = make("div", "step-address-row");
        const copy = make("div", "step-address-copy");
        const line = [address.address_line_1, address.address_line_2, address.city, address.state, address.postal_code, address.country].filter(Boolean).join(", ");
        copy.append(make("strong", "", line), make("small", "", label(address.address_type)));
        const right = make("div", "d-grid gap-2");
        if (address.is_primary) {
          right.appendChild(make("span", "step-address-primary", "Primary address"));
        } else {
          const primary = make("button", "btn btn-sm btn-outline-secondary", "Make primary");
          primary.type = "button";
          primary.addEventListener("click", async function () {
            primary.disabled = true;
            try {
              await request(customerPath("/addresses/" + encodeURIComponent(address.id) + "/primary"), { method: "PATCH" });
              await loadAddresses();
              await renderSelectedStep();
            } catch (error) {
              showAlert(error.message || "Could not change the primary address.", "danger");
              primary.disabled = false;
            }
          });
          right.appendChild(primary);
        }

        const remove = make("button", "btn btn-sm btn-outline-danger", "Delete");
        remove.type = "button";
        remove.addEventListener("click", async function () {
          const addressLabel = [address.address_line_1, address.city, address.country].filter(Boolean).join(", ");
          if (!window.confirm("Delete this saved address" + (addressLabel ? " (" + addressLabel + ")" : "") + "?")) return;
          remove.disabled = true;
          remove.textContent = "Deleting…";
          try {
            await request(customerPath("/addresses/" + encodeURIComponent(address.id)), { method: "DELETE" });
            await loadAddresses();
            await renderSelectedStep();
          } catch (error) {
            showAlert(error.message || "Could not delete this address.", "danger");
            remove.disabled = false;
            remove.textContent = "Delete";
          }
        });
        right.appendChild(remove);
        row.append(copy, right);
        list.appendChild(row);
      });
    }
    container.appendChild(list);
  }

  async function loadAddresses() {
    state.addresses = await request(customerPath("/addresses"));
    if (!Array.isArray(state.addresses)) state.addresses = [];
  }

  function renderAddressCollection(container) {
    const listTitle = make("h3", "step-section-title", "Recorded addresses");
    container.appendChild(listTitle);
    renderAddressList(container);
    const card = make("div", "step-action-card");
    card.appendChild(make("h3", "", "Add an address"));
    card.appendChild(make("p", "", "Required to advance: save at least one address with Address line 1, City and Country, then mark it as the primary address."));
    const form = make("form", "step-form-grid");
    const fields = [
      ["address_line_1", "Address line 1", "text", true],
      ["address_line_2", "Address line 2", "text", false],
      ["city", "City", "text", true],
      ["state", "State / province", "text", false],
      ["country", "Country", "text", true],
      ["postal_code", "Postal code", "text", false],
    ];
    const inputs = {};
    fields.forEach(function (field) {
      const wrapper = make("div", "");
      const labelNode = make("label", "form-label", field[1]);
      const input = make("input", "form-control");
      input.type = field[2];
      input.name = field[0];
      input.required = field[3];
      input.id = "address-field-" + field[0];
      labelNode.htmlFor = input.id;
      wrapper.append(labelNode, input);
      form.appendChild(wrapper);
      inputs[field[0]] = input;
    });
    const typeWrap = make("div", "");
    const typeLabel = make("label", "form-label", "Address type");
    const type = make("select", "form-select");
    type.id = "address-type";
    type.append(new Option("Residential", "residential"), new Option("Mailing", "mailing"));
    typeLabel.htmlFor = type.id;
    typeWrap.append(typeLabel, type);
    form.appendChild(typeWrap);
    const primaryWrap = make("div", "d-flex align-items-center gap-2 pt-4");
    const primary = document.createElement("input");
    primary.type = "checkbox";
    primary.checked = state.addresses.length === 0 || !state.addresses.some(function (a) { return a.is_primary; });
    primary.id = "address-primary";
    const primaryLabel = make("label", "form-check-label", "Set as primary address");
    primaryLabel.htmlFor = primary.id;
    primaryWrap.append(primary, primaryLabel);
    form.appendChild(primaryWrap);
    const submitWrap = make("div", "full-width");
    const submit = make("button", "btn btn-outline-primary", "Save address");
    submit.type = "submit";
    submitWrap.appendChild(submit);
    form.appendChild(submitWrap);
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!form.reportValidity()) return;
      submit.disabled = true;
      submit.textContent = "Saving…";
      const payload = {};
      Object.keys(inputs).forEach(function (key) { payload[key] = String(inputs[key].value || "").trim() || null; });
      payload.address_type = type.value;
      payload.is_primary = primary.checked;
      try {
        await request(customerPath("/addresses"), { method: "POST", body: payload });
        await loadAddresses();
        await renderSelectedStep();
      } catch (error) {
        showAlert(error.message || "Could not save this address.", "danger");
      } finally {
        submit.disabled = false;
        submit.textContent = "Save address";
      }
    });
    card.appendChild(form);
    container.appendChild(card);
    createAcknowledgement(container, "I confirm that the saved primary address is the customer's current address and that it matches the information provided.");
  }

  function categoryCount(category) {
    const counts = state.progress.document_category_counts || {};
    const match = Object.keys(counts).find(function (key) { return normalize(key) === normalize(category); });
    return match ? Number(counts[match] || 0) : 0;
  }

  // ---------------------------------------------------------------------------
  // Document Upload step — built once, then updated in place
  // ---------------------------------------------------------------------------

  function docStepAlert(scope, message, kind) {
    const id = scope === "review" ? "doc-step-review-alert" : "doc-step-alert";
    const node = document.getElementById(id);
    if (!node) return;
    node.className = "alert alert-" + (kind || "danger") + (scope === "review" ? " mb-3" : " mb-3");
    node.textContent = message;
    node.classList.remove("d-none");
  }

  function hideDocStepAlert(scope) {
    const id = scope === "review" ? "doc-step-review-alert" : "doc-step-alert";
    const node = document.getElementById(id);
    if (node) node.classList.add("d-none");
  }

  async function optionalRequest(path) {
    try { return await request(path); }
    catch (error) { if (error && error.status === 404) return null; throw error; }
  }

  async function loadDocumentTypes() {
    if (state.documentTypes.length) return;
    try {
      state.documentTypes = await request("/api/v1/verification-document-types/active");
      if (!Array.isArray(state.documentTypes)) state.documentTypes = [];
    } catch (_error) {
      state.documentTypes = [];
    }
  }

  async function loadDocumentStates(doc) {
    const [ocr, extraction, review] = await Promise.all([
      optionalRequest(documentPath(doc.id, "/ocr")).catch(function () { return null; }),
      optionalRequest(documentPath(doc.id, "/extraction")).catch(function () { return null; }),
      optionalRequest(documentPath(doc.id, "/review")).catch(function () { return null; }),
    ]);
    doc.ocr_state = ocr;
    doc.extraction_state = extraction;
    doc.review_bundle = review;
  }

  async function loadCustomerDocuments() {
    state.documents = [];
    if (!Array.isArray(state.verificationCases) || !state.verificationCases.length) {
      try { await loadVerificationCases(); } catch (_error) { return; }
    }
    const all = [];
    for (const verificationCase of state.verificationCases || []) {
      const caseType = normalize(verificationCase.verification_type);
      if (caseType !== "IDENTITY" && caseType !== "ADDRESS") continue;
      try {
        const response = await request(caseDocumentsPath(verificationCase.id));
        const docs = Array.isArray(response) ? response : (response && response.documents) || [];
        docs.forEach(function (doc) {
          all.push(Object.assign({}, doc, {
            verification_type: verificationCase.verification_type,
            verification_case_id: verificationCase.id,
          }));
        });
      } catch (_error) {
        // Skip cases whose documents could not be loaded.
      }
    }
    state.documents = all.sort(function (a, b) {
      return String(b.created_at || "").localeCompare(String(a.created_at || ""));
    });
    await Promise.all(state.documents.map(loadDocumentStates));
  }

  function documentReviewStatus(doc) {
    const extraction = doc.review_bundle && doc.review_bundle.extraction;
    if (extraction) return normalize(extraction.review_status);
    if (doc.extraction_state) return normalize(doc.extraction_state.extraction_status || doc.extraction_state.status);
    return "NOT_STARTED";
  }

  function revokePreview() {
    if (state.previewUrl) {
      try { URL.revokeObjectURL(state.previewUrl); } catch (_error) { /* ignore */ }
    }
    state.previewUrl = null;
  }

  function computeDocumentStepReady() {
    return categoryCount("IDENTITY") > 0 && categoryCount("ADDRESS") > 0;
  }

  function updateDocumentCounts() {
    if (!state.docUI) return;
    const identity = categoryCount("IDENTITY");
    const address = categoryCount("ADDRESS");
    const total = state.progress.document_count || 0;
    state.docUI.counts.replaceChildren();
    [[identity, "Identity documents"], [address, "Address documents"], [total, "Total documents"]].forEach(function (item) {
      const card = make("div", "step-count-item");
      card.append(make("strong", "", String(item[0])), make("small", "", item[1]));
      state.docUI.counts.appendChild(card);
    });
  }

  function updateDocumentWarning() {
    if (!state.docUI) return;
    const ready = computeDocumentStepReady();
    if (ready) {
      state.docUI.warning.classList.add("d-none");
      state.docUI.warning.textContent = "";
    } else {
      state.docUI.warning.textContent = "Upload at least one identity document and one proof-of-address document before advancing.";
      state.docUI.warning.classList.remove("d-none");
    }
  }

  function updateDocumentList() {
    if (!state.docUI) return;
    const list = state.docUI.list;
    list.replaceChildren();
    if (!state.documents.length) {
      list.appendChild(make("div", "text-secondary small mb-3", "No documents have been uploaded for this customer yet."));
      return;
    }
    state.documents.forEach(function (doc) {
      const row = make("div", "step-case-row");
      const copy = make("div", "step-address-copy");
      copy.appendChild(make("strong", "", doc.file_name || "Uploaded document"));
      copy.appendChild(make("small", "",
        label(doc.verification_type) + " · " + (doc.file_type || "File") + " · " + label(doc.status)));
      const ocrStatus = normalize(doc.ocr_state && doc.ocr_state.status);
      const extractionStatus = normalize(doc.extraction_state && (doc.extraction_state.extraction_status || doc.extraction_state.status));
      const reviewStatus = documentReviewStatus(doc);
      copy.appendChild(make("small", "",
        "OCR: " + label(ocrStatus || "NOT STARTED") + " · Extraction: " + label(extractionStatus || "NOT STARTED") + " · Review: " + label(reviewStatus)));
      if (doc.review_bundle && doc.review_bundle.extraction && doc.review_bundle.extraction.rejection_reason) {
        copy.appendChild(make("small", "text-danger", "Rejected: " + doc.review_bundle.extraction.rejection_reason));
      }
      const actions = make("div", "d-grid gap-2");
      if (ocrStatus !== "COMPLETED" || extractionStatus !== "COMPLETED") {
        const process = make("button", "btn btn-sm btn-outline-primary",
          state.processing.has(doc.id) ? "Processing…" : "Run OCR and extraction");
        process.type = "button";
        process.disabled = state.processing.has(doc.id);
        process.addEventListener("click", function () { processDocument(doc.id); });
        actions.appendChild(process);
      }
      if (extractionStatus === "COMPLETED") {
        const review = make("button", "btn btn-sm btn-outline-secondary",
          reviewStatus === "APPROVED" ? "View approved extraction" : "Review extracted fields");
        review.type = "button";
        review.addEventListener("click", function () { openReview(doc.id); });
        actions.appendChild(review);
      }
      if (normalize(doc.status) !== "SUPERSEDED") {
        const supersede = make("button", "btn btn-sm btn-outline-danger", "Supersede");
        supersede.type = "button";
        supersede.addEventListener("click", function () { supersedeDocument(doc, supersede); });
        actions.appendChild(supersede);
      }
      row.append(copy, actions);
      list.appendChild(row);
    });
  }

  function buildDocumentUploadForm() {
    const form = make("form", "step-action-card");
    form.noValidate = true;
    form.appendChild(make("h3", "", "Upload a document"));
    form.appendChild(make("p", "text-secondary small",
      "Upload an identity or address document. OCR and extraction run automatically after upload; review the extracted fields against the original before approving."));

    const typeWrap = make("div", "mb-3");
    const typeLabel = make("label", "form-label", "Document type");
    const typeSelect = make("select", "form-select");
    typeSelect.id = "doc-step-type";
    typeSelect.required = true;
    typeSelect.replaceChildren(new Option("Select a document type", ""));
    ["IDENTITY", "ADDRESS"].forEach(function (category) {
      const items = state.documentTypes.filter(function (t) {
        return normalize(t.category) === category;
      });
      if (!items.length) return;
      const group = document.createElement("optgroup");
      group.label = label(category);
      items.forEach(function (t) { group.appendChild(new Option(t.name, t.id)); });
      typeSelect.appendChild(group);
    });
    if (!state.documentTypes.length) {
      typeSelect.replaceChildren(new Option("No active document types configured", ""));
    }
    typeLabel.htmlFor = typeSelect.id;
    typeWrap.append(typeLabel, typeSelect);
    form.appendChild(typeWrap);

    const fileWrap = make("div", "mb-3");
    const fileLabel = make("label", "form-label", "Document file");
    const fileInput = make("input", "form-control");
    fileInput.type = "file";
    fileInput.id = "doc-step-file";
    fileInput.required = true;
    fileLabel.htmlFor = fileInput.id;
    fileWrap.append(fileLabel, fileInput);
    form.appendChild(fileWrap);

    const uploadBtn = make("button", "btn btn-outline-primary", "Upload and process");
    uploadBtn.type = "submit";
    uploadBtn.id = "doc-step-upload";
    uploadBtn.disabled = !state.documentTypes.length;
    form.appendChild(uploadBtn);

    form.addEventListener("submit", uploadDocument);
    return form;
  }

  function reviewPayload() {
    const payload = { additional_fields: {} };
    document.querySelectorAll("#doc-step-canonical-fields [data-review-field]").forEach(function (input) {
      const value = String(input.value || "").trim();
      payload[input.dataset.reviewField] = value || null;
    });
    document.querySelectorAll("#doc-step-additional-fields [data-review-field]").forEach(function (input) {
      payload.additional_fields[input.dataset.reviewField] = String(input.value || "").trim();
    });
    return payload;
  }

  function isReviewPending() {
    return Boolean(
      state.reviewBundle &&
      state.reviewBundle.extraction &&
      normalize(state.reviewBundle.extraction.review_status) === "PENDING_REVIEW"
    );
  }

  function populateReviewFields() {
    if (!state.reviewBundle) return;
    const extraction = state.reviewBundle.extraction || {};
    const canonical = document.getElementById("doc-step-canonical-fields");
    const additional = document.getElementById("doc-step-additional-fields");
    const warnings = document.getElementById("doc-step-review-warnings");
    if (!canonical || !additional || !warnings) return;

    const addField = function (container, key, value, isAdditional) {
      const wrap = make("div", "col-12 col-md-6");
      const labelNode = make("label", "form-label small", label(key));
      const input = make("input", "form-control form-control-sm");
      input.type = /date/.test(key) && /^\d{4}-\d{2}-\d{2}/.test(String(value || "")) ? "date" : "text";
      input.value = value == null ? "" : String(value).slice(0, input.type === "date" ? 10 : undefined);
      input.dataset.reviewField = key;
      if (isAdditional) input.dataset.additionalField = "true";
      labelNode.htmlFor = "doc-review-" + key.replace(/[^a-z0-9_-]/gi, "-");
      input.id = labelNode.htmlFor;
      wrap.append(labelNode, input);
      container.appendChild(wrap);
    };

    canonical.replaceChildren();
    additional.replaceChildren();

    ["first_name", "middle_name", "last_name", "date_of_birth", "nationality",
     "document_number", "expiry_date", "address"].forEach(function (key) {
      addField(canonical, key, extraction[key], false);
    });

    const fields = extraction.additional_fields || {};
    Object.keys(fields)
      .filter(function (key) { return !["is_synthetic_sample", "uploaded_document_type"].includes(key); })
      .sort()
      .forEach(function (key) {
        addField(additional, key, fields[key], true);
      });

    warnings.replaceChildren();
    if (fields.is_synthetic_sample === true) {
      warnings.appendChild(make("div", "small text-warning",
        "Synthetic test sample detected. It is not valid real customer identity evidence."));
    }
    (extraction.validation_warnings || []).forEach(function (w) {
      warnings.appendChild(make("div", "small text-warning", w));
    });
  }

  function applyReviewState() {
    if (!state.reviewBundle) return;
    const extraction = state.reviewBundle.extraction || {};
    const pending = normalize(extraction.review_status) === "PENDING_REVIEW";
    document.querySelectorAll("#doc-step-review-form input, #doc-step-review-form button").forEach(function (node) {
      node.disabled = !pending;
    });
    const alert = document.getElementById("doc-step-review-alert");
    if (alert && !pending) {
      alert.className = "alert alert-info mb-3";
      alert.textContent = "This extraction has already been reviewed. It is read-only.";
      alert.classList.remove("d-none");
    }
  }

  function buildReviewPanel() {
    if (!state.docUI) return;
    const container = state.docUI.review;
    container.replaceChildren();
    state.docUI.reviewPanel = null;

    if (!state.reviewBundle || !state.reviewDocumentId) {
      state.docUI.reviewDocId = null;
      return;
    }
    state.docUI.reviewDocId = state.reviewDocumentId;

    const card = make("div", "step-action-card mb-3");
    card.id = "doc-step-review-panel";
    state.docUI.reviewPanel = card;

    const header = make("div", "d-flex justify-content-between align-items-start mb-2");
    const title = make("h3", "mb-0",
      "Review " + ((state.reviewBundle.document && state.reviewBundle.document.file_name) || "document"));
    const closeBtn = make("button", "btn btn-sm btn-outline-secondary", "Close review");
    closeBtn.type = "button";
    closeBtn.addEventListener("click", closeReview);
    header.append(title, closeBtn);
    card.appendChild(header);

    card.appendChild(make("p", "text-secondary small mb-3",
      ((state.reviewBundle.document && state.reviewBundle.document.file_type) || "Document") +
      " · " + label((state.reviewBundle.extraction && state.reviewBundle.extraction.review_status) || "PENDING")));

    const reviewAlert = make("div", "alert d-none mb-3");
    reviewAlert.id = "doc-step-review-alert";
    reviewAlert.setAttribute("role", "alert");
    card.appendChild(reviewAlert);

    const previewContainer = make("div", "mb-3");
    previewContainer.id = "doc-step-preview";
    if (state.previewUrl) {
      const fileType = String((state.reviewBundle.document && state.reviewBundle.document.file_type) || "").toLowerCase();
      if (fileType.startsWith("image/")) {
        const image = make("img", "", "");
        image.src = state.previewUrl;
        image.alt = "Uploaded customer document";
        image.style.maxWidth = "100%";
        image.style.maxHeight = "600px";
        previewContainer.appendChild(image);
      } else {
        const frame = make("iframe", "", "");
        frame.src = state.previewUrl;
        frame.title = "Uploaded customer PDF";
        frame.style.width = "100%";
        frame.style.height = "600px";
        frame.style.border = "1px solid #dee2e6";
        previewContainer.appendChild(frame);
      }
    }
    card.appendChild(previewContainer);

    const ocrDetails = document.createElement("details");
    ocrDetails.className = "mb-3";
    const ocrSummary = document.createElement("summary");
    ocrSummary.textContent = "OCR text";
    ocrDetails.appendChild(ocrSummary);
    const ocrText = make("pre", "small");
    ocrText.style.whiteSpace = "pre-wrap";
    ocrText.textContent = (state.reviewBundle.ocr_result && state.reviewBundle.ocr_result.extracted_text) || "No OCR text was returned.";
    ocrDetails.appendChild(ocrText);
    card.appendChild(ocrDetails);

    const form = make("form", "");
    form.id = "doc-step-review-form";
    form.noValidate = true;
    form.addEventListener("submit", saveCorrections);

    form.appendChild(make("h4", "fs-6 mt-3 mb-2", "Extracted fields"));
    const canonicalGrid = make("div", "row g-2");
    canonicalGrid.id = "doc-step-canonical-fields";
    form.appendChild(canonicalGrid);

    form.appendChild(make("h4", "fs-6 mt-3 mb-2", "Additional fields"));
    const additionalGrid = make("div", "row g-2");
    additionalGrid.id = "doc-step-additional-fields";
    form.appendChild(additionalGrid);

    const warnings = make("div", "mt-2");
    warnings.id = "doc-step-review-warnings";
    form.appendChild(warnings);

    const btnRow = make("div", "d-flex flex-wrap gap-2 mt-3");
    const saveBtn = make("button", "btn btn-outline-primary", "Save corrections");
    saveBtn.type = "submit";
    saveBtn.id = "doc-step-save-review";
    const approveBtn = make("button", "btn btn-success", "Approve");
    approveBtn.type = "button";
    approveBtn.id = "doc-step-approve-review";
    approveBtn.addEventListener("click", approveReview);
    const rejectBtn = make("button", "btn btn-outline-danger", "Reject");
    rejectBtn.type = "button";
    rejectBtn.id = "doc-step-reject-review";
    rejectBtn.addEventListener("click", rejectReview);
    btnRow.append(saveBtn, approveBtn, rejectBtn);
    form.appendChild(btnRow);

    card.appendChild(form);
    container.appendChild(card);

    populateReviewFields();
    applyReviewState();
  }

  async function refreshDocumentsAndCounts() {
    if (state.selectedIndex !== 3 || !state.docUI) return;
    try {
      state.progress = await request(customerPath("/onboarding/progress"));
    } catch (_error) {
      // Keep the previous snapshot if the refresh fails.
    }
    await loadCustomerDocuments();
    updateDocumentCounts();
    updateDocumentList();
    updateDocumentWarning();
    state.stepDataReady = computeDocumentStepReady();
    updateAdvanceState();
  }

  async function openReview(documentId) {
    revokePreview();
    state.reviewDocumentId = documentId;
    state.reviewBundle = null;
    try {
      state.reviewBundle = await request(documentPath(documentId, "/review"));
      const preview = await api.requestBlob(documentPath(documentId, "/preview"));
      state.previewUrl = URL.createObjectURL(preview.blob);
      buildReviewPanel();
      if (state.docUI && state.docUI.reviewPanel) {
        state.docUI.reviewPanel.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } catch (error) {
      state.reviewBundle = null;
      state.reviewDocumentId = null;
      buildReviewPanel();
      docStepAlert("page", error.message || "Could not load the extraction review.", "danger");
    }
  }

  async function closeReview() {
    revokePreview();
    state.reviewBundle = null;
    state.reviewDocumentId = null;
    buildReviewPanel();
  }

  async function saveCorrections(event) {
    event.preventDefault();
    if (!state.reviewBundle) return;
    const saveBtn = document.getElementById("doc-step-save-review");
    if (saveBtn) saveBtn.disabled = true;
    try {
      state.reviewBundle.extraction = await request(
        documentPath(state.reviewDocumentId, "/review"),
        { method: "PATCH", body: reviewPayload() }
      );
      docStepAlert("review", "Corrections saved. Explicit approval is still required.", "success");
    } catch (error) {
      docStepAlert("review", error.message || "Could not save extraction corrections.", "danger");
    } finally {
      const b = document.getElementById("doc-step-save-review");
      if (b) b.disabled = !isReviewPending();
    }
  }

  async function approveReview() {
    if (!state.reviewBundle) return;
    if (!window.confirm("Approve these extracted fields after comparing them with the original document?")) return;
    try {
      state.reviewBundle.extraction = await request(
        documentPath(state.reviewDocumentId, "/review/approve"),
        { method: "POST" }
      );
      applyReviewState();
      docStepAlert("review", "Extraction approved and supported identity fields applied to the customer profile.", "success");
      await refreshDocumentsAndCounts();
    } catch (error) {
      docStepAlert("review", error.message || "Could not approve this extraction.", "danger");
    }
  }

  async function rejectReview() {
    if (!state.reviewBundle) return;
    const reason = window.prompt("Enter the reason for rejecting this extraction:");
    if (!reason || !reason.trim()) return;
    try {
      state.reviewBundle.extraction = await request(
        documentPath(state.reviewDocumentId, "/review/reject"),
        { method: "POST", body: { reason: reason.trim() } }
      );
      applyReviewState();
      docStepAlert("review", "Extraction rejected and the reason recorded.", "success");
      await refreshDocumentsAndCounts();
    } catch (error) {
      docStepAlert("review", error.message || "Could not reject this extraction.", "danger");
    }
  }

  async function processDocument(documentId) {
    state.processing.add(documentId);
    updateDocumentList();
    docStepAlert("page", "Running OCR and structured extraction…", "info");
    try {
      let ocr = await optionalRequest(documentPath(documentId, "/ocr"));
      if (normalize(ocr && ocr.status) !== "COMPLETED") {
        ocr = await request(documentPath(documentId, "/ocr"), { method: "POST" });
      }
      if (normalize(ocr && ocr.status) !== "COMPLETED") {
        throw new Error((ocr && ocr.error_message) || "OCR did not complete successfully.");
      }
      let extraction = await optionalRequest(documentPath(documentId, "/extraction"));
      if (normalize(extraction && (extraction.extraction_status || extraction.status)) !== "COMPLETED") {
        extraction = await request(documentPath(documentId, "/extraction"), { method: "POST" });
      }
      if (normalize(extraction && (extraction.extraction_status || extraction.status)) !== "COMPLETED") {
        throw new Error((extraction && extraction.error_message) || "Structured extraction did not complete successfully.");
      }
      state.processing.delete(documentId);
      await refreshDocumentsAndCounts();
      await openReview(documentId);
    } catch (error) {
      state.processing.delete(documentId);
      docStepAlert("page", error.message || "Document processing failed.", "danger");
      updateDocumentList();
    }
  }

  async function uploadDocument(event) {
    event.preventDefault();
    hideDocStepAlert("page");
    const typeSelect = document.getElementById("doc-step-type");
    const fileInput = document.getElementById("doc-step-file");
    const typeId = typeSelect ? typeSelect.value : "";
    const file = fileInput && fileInput.files && fileInput.files[0];
    const type = state.documentTypes.find(function (t) { return t.id === typeId; });
    if (!type) { docStepAlert("page", "Select an active document type.", "warning"); return; }
    if (!file) { docStepAlert("page", "Choose a document file.", "warning"); return; }
    const category = normalize(type.category);
    if (category !== "IDENTITY" && category !== "ADDRESS") {
      docStepAlert("page", "Only identity and address documents are supported in this standard onboarding flow.", "warning");
      return;
    }

    const btn = document.getElementById("doc-step-upload");
    if (btn) { btn.disabled = true; btn.textContent = "Uploading…"; }

    try {
      let verificationCase = state.verificationCases.find(function (c) {
        return normalize(c.verification_type) === category &&
               ["NOT_STARTED", "PENDING", "UNDER_REVIEW"].includes(normalize(c.status));
      });
      if (!verificationCase) {
        verificationCase = await request(customerPath("/onboarding/verification-cases"), {
          method: "POST",
          body: { verification_type: category },
        });
        state.verificationCases.push(verificationCase);
      }

      const body = new FormData();
      body.append("document_type_id", type.id);
      body.append("file", file, file.name);
      const uploaded = await request(caseDocumentsPath(verificationCase.id), { method: "POST", body });
      if (!uploaded || !uploaded.id) throw new Error("The upload response did not include a document ID.");

      if (fileInput) fileInput.value = "";
      if (typeSelect) typeSelect.value = "";

      await processDocument(uploaded.id);
    } catch (error) {
      docStepAlert("page", error.message || "Document upload failed.", "danger");
      await refreshDocumentsAndCounts();
    } finally {
      const b = document.getElementById("doc-step-upload");
      if (b) { b.disabled = false; b.textContent = "Upload and process"; }
    }
  }

  async function supersedeDocument(doc, button) {
    const fileName = doc.file_name || "this document";
    if (!window.confirm('Supersede "' + fileName + '"? The document stays in the audit history but no longer counts as onboarding evidence.')) return;
    if (button) { button.disabled = true; button.textContent = "Superseding…"; }
    try {
      await request(
        customerPath(
          "/verification-cases/" +
            encodeURIComponent(doc.verification_case_id) +
            "/documents/" +
            encodeURIComponent(doc.id) +
            "/supersede"
        ),
        { method: "POST" }
      );
      if (state.reviewDocumentId === doc.id) {
        revokePreview();
        state.reviewBundle = null;
        state.reviewDocumentId = null;
        buildReviewPanel();
      }
      docStepAlert("page", "Document superseded. It no longer counts as onboarding evidence.", "success");
      await refreshDocumentsAndCounts();
    } catch (error) {
      if (button) { button.disabled = false; button.textContent = "Supersede"; }
      docStepAlert("page", error.message || "Could not supersede the document.", "danger");
    }
  }

  async function renderDocumentUpload(container) {
    try {
      state.progress = await request(customerPath("/onboarding/progress"));
    } catch (_error) {
      // Keep the previous snapshot if the refresh fails.
    }
    await loadDocumentTypes();
    await loadCustomerDocuments();

    const alert = make("div", "alert d-none mb-3");
    alert.id = "doc-step-alert";
    alert.setAttribute("role", "alert");
    container.appendChild(alert);

    const counts = make("div", "step-count-grid");
    container.appendChild(counts);

    const uploadCard = buildDocumentUploadForm();
    container.appendChild(uploadCard);

    const list = make("div", "step-case-list mb-3");
    container.appendChild(list);

    const review = make("div", "");
    container.appendChild(review);

    createAcknowledgement(
      container,
      "I confirmed that the required identity and address documents have been uploaded and reviewed."
    );

    const warning = make("div", "alert alert-warning mb-0 d-none");
    container.appendChild(warning);

    state.docUI = {
      alert: alert,
      counts: counts,
      uploadCard: uploadCard,
      list: list,
      review: review,
      warning: warning,
      reviewPanel: null,
      reviewDocId: null,
    };

    updateDocumentCounts();
    updateDocumentList();

    if (state.reviewBundle && state.reviewDocumentId) {
      buildReviewPanel();
    }

    state.stepDataReady = computeDocumentStepReady();
    updateDocumentWarning();

    if (!state.documentTypes.length) {
      docStepAlert(
        "page",
        "Your tenant has no active verification document types. An Administrator must configure document types before documents can be uploaded.",
        "warning"
      );
    }
  }

  async function loadVerificationCases() {
    state.verificationCases = await request(customerPath("/onboarding/verification-cases"));
    if (!Array.isArray(state.verificationCases)) state.verificationCases = [];
  }

  function latestVerificationCases() {
    const latestByType = new Map();
    (state.verificationCases || [])
      .slice()
      .sort(function (a, b) {
        return String(a.created_at || "").localeCompare(String(b.created_at || ""));
      })
      .forEach(function (item) {
        latestByType.set(normalize(item.verification_type), item);
      });
    return Array.from(latestByType.values());
  }

  function computeVerificationDataReady() {
    const latestCases = latestVerificationCases();
    return latestCases.length > 0 && latestCases.every(function (item) {
      return normalize(item.status) === "APPROVED";
    });
  }

  function renderIdentityVerification(container) {
    const cases = state.verificationCases || [];
    const list = make("div", "step-case-list");
    if (!cases.length) {
      list.appendChild(make("div", "step-address-empty", "No verification cases have been recorded for this customer."));
    } else {
      cases.forEach(function (item) {
        const row = make("div", "step-case-row");
        row.append(
          make("strong", "", label(item.verification_type) + " verification"),
          make("span", "", label(item.status))
        );
        list.appendChild(row);
      });
    }
    container.appendChild(list);

    const riskApprovalContainer = document.createElement("div");
    riskApprovalContainer.id = "onboarding-verification-risk-approval";
    riskApprovalContainer.className = "mb-3";
    container.appendChild(riskApprovalContainer);

    const latestCases = latestVerificationCases();
    const verificationCaseIds = latestCases
      .map(function (item) { return item.id; })
      .filter(Boolean);
    const caseStatuses = {};
    latestCases.forEach(function (item) {
      if (item && item.id && item.status) {
        caseStatuses[item.id] = normalize(item.status);
      }
    });

    if (window.FinPilotOnboardingVerification) {
      window.FinPilotOnboardingVerification.mount(riskApprovalContainer, {
        customerId: state.customerId,
        caseIds: verificationCaseIds,
        caseStatuses: caseStatuses,
      });
    }

    createAcknowledgement(container, "I confirmed that every required verification case is approved, or that the customer was completed through an authorized branch fast-track action.");

    state.stepDataReady = computeVerificationDataReady();

    if (!state.stepDataReady) {
      container.appendChild(make("div", "alert alert-warning mb-0", "All required verification cases must be APPROVED before this step can be advanced. Pending, under-review or rejected cases need further action."));
    }
  }

  async function loadComplianceCases() {
    state.complianceCases = await request("/api/v1/compliance-cases/customer/" + encodeURIComponent(state.customerId));
    if (!Array.isArray(state.complianceCases)) state.complianceCases = [];
  }

  async function resolveComplianceCase(caseId, reason, button) {
    const trimmed = String(reason || "").trim();
    if (!trimmed) {
      showAlert("Enter a resolution reason before closing this compliance case.", "warning");
      return;
    }
    button.disabled = true;
    button.textContent = "Resolving…";
    try {
      await request("/api/v1/compliance-cases/" + encodeURIComponent(caseId) + "/status", {
        method: "PATCH",
        body: { status: "RESOLVED", resolution_reason: trimmed },
      });
      await loadComplianceCases();
      await renderSelectedStep();
    } catch (error) {
      showAlert(error.message || "Could not resolve this compliance case.", "danger");
      button.disabled = false;
      button.textContent = "Mark resolved";
    }
  }

  function renderComplianceReview(container) {
    const list = make("div", "step-case-list");
    if (!state.complianceCases.length) {
      list.appendChild(make("div", "step-address-empty", "No customer-specific compliance cases were returned. Complete the institution's required screening checks and record the outcome before final approval."));
    } else {
      state.complianceCases.forEach(function (item) {
        const card = make("div", "step-action-card");
        const row = make("div", "step-case-row");
        row.append(
          make("strong", "", label(item.case_type || "Compliance case") + " · " + String(item.id || "").slice(0, 8)),
          make("span", "", label(item.status) + (item.priority ? " · " + label(item.priority) : ""))
        );
        card.appendChild(row);
        if (!["RESOLVED", "CLOSED"].includes(normalize(item.status))) {
          const reason = make("textarea", "form-control mt-2");
          reason.rows = 2;
          reason.maxLength = 10000;
          reason.placeholder = "Resolution reason / investigation outcome (required)";
          const resolve = make("button", "btn btn-sm btn-outline-primary mt-2", "Mark resolved");
          resolve.type = "button";
          resolve.addEventListener("click", function () {
            resolveComplianceCase(item.id, reason.value, resolve);
          });
          card.append(reason, resolve);
        } else if (item.resolution_reason) {
          card.appendChild(make("p", "small text-secondary mt-2 mb-0", "Resolution: " + item.resolution_reason));
        }
        list.appendChild(card);
      });
    }
    container.appendChild(list);
    createAcknowledgement(container, "I reviewed the customer's compliance obligations and resolved or formally dispositioned all items required before approval.");
    const unresolved = state.complianceCases.some(function (item) {
      return !["RESOLVED", "CLOSED"].includes(normalize(item.status));
    });
    state.stepDataReady = !unresolved;
    if (unresolved) {
      container.appendChild(make("div", "alert alert-warning mb-0", "At least one compliance case remains open. Resolve it above before advancing to final approval."));
    }
  }

  function renderApproved(container) {
    const c = state.customer;
    appendInfoGrid(container, [
      ["Customer", [c.first_name, c.middle_name, c.last_name].filter(Boolean).join(" ")],
      ["Customer record status", label(c.status)],
      ["Documents collected", state.progress.document_count || 0],
      ["Verification cases", state.progress.verification_case_count || 0],
      ["Compliance cases", state.complianceCases.length],
      ["Workflow steps completed before approval", STEPS.length - 1],
    ]);
    const card = make("div", "step-action-card");
    card.appendChild(make("h3", "", "Final approval"));
    card.appendChild(make("p", "", "Only the Compliance Officer (or an Administrator) may complete this step. FinPilot records the final workflow transition. Completing the standard Approved step also moves an eligible customer from NEW through PENDING_VERIFICATION to VERIFIED, with status history and audit events."));
    container.appendChild(card);
    createAcknowledgement(container, "I confirm all required customer onboarding, identity verification and compliance checks are complete and approve this customer.");
  }

  async function renderSelectedStep() {
    if (state.selectedIndex < 0 || state.selectedIndex >= STEPS.length) return;
    state.acknowledgement = false;
    state.stepDataReady = true;
    byId("step-notes").value = "";
    hideAccessMessage();
    setStepHeader();
    state.docUI = null;
    const container = byId("step-content");
    container.replaceChildren();
    const index = state.selectedIndex;
    if (index > state.currentIndex) {
      container.appendChild(make("div", "alert alert-secondary", "This page exists, but it is locked until the earlier steps are completed."));
    } else if (index === 0) {
      renderCreateAccount(container);
    } else if (index === 1) {
      state.profileSaved = false;
      renderCustomerInformation(container);
    } else if (index === 2) {
      try {
        await loadAddresses();
        renderAddressCollection(container);
        state.stepDataReady = hasCompletePrimaryAddress(state.addresses);
      } catch (error) {
        container.appendChild(make("div", "alert alert-danger", error.message || "Could not load customer addresses."));
        state.stepDataReady = false;
      }
    } else if (index === 3) {
      try {
        await renderDocumentUpload(container);
      } catch (error) {
        container.appendChild(make("div", "alert alert-danger", error.message || "Could not load the document upload step."));
        state.stepDataReady = false;
      }
    } else if (index === 4) {
      try {
        await loadVerificationCases();
        renderIdentityVerification(container);
      } catch (error) {
        container.appendChild(make("div", "alert alert-danger", error.message || "Could not load verification outcomes."));
        state.stepDataReady = false;
      }
    } else if (index === 5) {
      if (!roleCanAdvance(currentExecutionStep())) {
        container.appendChild(make("div", "alert alert-secondary", "Compliance Review is assigned to a Compliance Officer. The onboarding officer cannot make or record compliance decisions."));
        state.stepDataReady = false;
      } else try {
        await loadComplianceCases();
        renderComplianceReview(container);
      } catch (error) {
        container.appendChild(make("div", "alert alert-danger", error.message || "Could not load compliance cases."));
        state.stepDataReady = false;
      }
    } else if (index === 6) {
      if (roleCanAdvance(currentExecutionStep())) {
        try { await loadComplianceCases(); } catch (_error) { state.complianceCases = []; }
      }
      renderApproved(container);
    }
    if (!isViewingCurrentStep() || !roleCanAdvance(currentExecutionStep())) {
      container.querySelectorAll("input, select, textarea, button").forEach(function (control) {
        control.disabled = true;
      });
    }
    updateAdvanceState();
  }

  function updateAdvanceState() {
    const button = byId("advance-step-button");
    const step = currentExecutionStep();
    const roleAllowed = isViewingCurrentStep() && roleCanAdvance(step);
    const dataReady = state.stepDataReady !== false;
    const ackReady = state.acknowledgement === true;
    const canAdvance = roleAllowed && dataReady && ackReady && !state.isLoading;
    button.disabled = !canAdvance;
    button.classList.toggle("d-none", !roleAllowed || !isViewingCurrentStep());
    if (!roleAllowed) {
      setText("advance-help", "Only the role assigned to this active step can advance it.");
    } else if (!dataReady && state.selectedIndex === 2) {
      setText("advance-help", "Save a complete address and mark it as primary before continuing.");
    } else if (!dataReady) {
      setText("advance-help", "Complete the required work for this step before continuing.");
    } else if (!ackReady) {
      setText("advance-help", "Confirm the step checklist to enable the advance button.");
    } else {
      setText("advance-help", "Your role is authorized. You can now record this step as completed.");
    }
  }

  async function loadState() {
    const [progress, user] = await Promise.all([
      request(customerPath("/onboarding/progress")),
      auth.getCurrentUser(),
    ]);
    state.progress = progress;
    state.customer = progress.customer;
    state.execution = progress.execution;
    state.user = user;
    state.singleEmployeeMode = progress.single_employee_mode_enabled === true;
    state.stepExecutions = progress.execution && Array.isArray(progress.execution.step_executions)
      ? progress.execution.step_executions.slice().sort(function (a, b) { return a.order_number - b.order_number; })
      : [];
    renderCustomerHeader();
    setText("user-name", [user.first_name, user.last_name].filter(Boolean).join(" ") || user.email || "FinPilot user");
    setText("user-role", label(user.role));
    setText("user-avatar", ([user.first_name, user.last_name].filter(Boolean).join(" ") || user.email || "F").slice(0, 1).toUpperCase());
  }

  async function startWorkflow() {
    const button = byId("start-workflow-button");
    button.disabled = true;
    button.textContent = "Starting…";
    hideAlert();
    try {
      await request(customerPath("/onboarding"), { method: "POST", body: { intake_channel: "STAFF_ASSISTED" } });
      await boot(true);
    } catch (error) {
      showAlert(error.message || "Could not start this customer's onboarding workflow.", "danger");
      button.disabled = false;
      button.textContent = "Start onboarding";
    }
  }

  async function advanceCurrentStep() {
    const button = byId("advance-step-button");
    button.disabled = true;
    button.textContent = "Advancing…";
    state.isLoading = true;
    hideAlert();
    try {
      const definition = currentDefinition();
      const execution = await request(customerPath("/onboarding/advance"), {
        method: "POST",
        body: {
          notes: String(byId("step-notes").value || "").trim() || null,
          result: {
            step_slug: definition.slug,
            step_name: definition.name,
            checklist_confirmed: true,
            advanced_by_role: state.user.role,
          },
        },
      });
      state.execution = execution;
      if (String(execution.status || "").toUpperCase() === "COMPLETED") {
        window.location.assign("/customers/" + encodeURIComponent(state.customerId));
        return;
      }
      const next = Array.isArray(execution.step_executions)
        ? execution.step_executions.find(function (item) { return String(item.status).toUpperCase() === "IN_PROGRESS"; })
        : null;
      if (next) {
        const nextIndex = Number(next.order_number) - 1;
        if (nextIndex >= 0 && nextIndex < STEPS.length) {
          window.location.assign(routeFor(nextIndex));
          return;
        }
      }
      await boot(true);
    } catch (error) {
      showAlert(error.message || "The workflow step could not be advanced.", "danger");
      button.disabled = false;
      button.textContent = "Advance to next step";
    } finally {
      state.isLoading = false;
    }
  }

  async function refreshDocumentUploadState() {
    if (state.selectedIndex !== 3 || !state.docUI) return;

    // 1. Throttle: at most one auto-refresh every 3 seconds.
    const now = Date.now();
    if (now - state.lastRefreshAt < 3000) return;
    state.lastRefreshAt = now;

    // 2. Do not re-enter while a refresh, upload, or OCR is in flight.
    if (state.refreshInFlight || state.processing.size > 0) return;

    // 3. Skip while the review panel is open — rebuilding the iframe triggers
    //    focus again and would loop.
    if (state.reviewBundle) return;

    // 4. Skip while the user is typing in a form field.
    const ae = document.activeElement;
    if (ae && (ae.tagName === "INPUT" || ae.tagName === "SELECT" || ae.tagName === "TEXTAREA")) return;

    state.refreshInFlight = true;
    try {
      await refreshDocumentsAndCounts();
    } finally {
      state.refreshInFlight = false;
    }
  }

  async function boot(redirectIfBase) {
    try {
      await loadState();
      if (!state.execution) {
        const role = normalize(state.user && state.user.role);
        const canStart = role === "ADMINISTRATOR" || role === "CUSTOMERONBOARDINGOFFICER";
        if (!canStart) {
          byId("workflow-start-card").classList.remove("d-none");
          byId("workflow-main").classList.add("d-none");
          byId("workflow-completed-card").classList.add("d-none");
          return;
        }
        try {
          await request(customerPath("/onboarding"), {
            method: "POST",
            body: { intake_channel: "STAFF_ASSISTED" },
          });
          await loadState();
        } catch (error) {
          const message = String((error && error.message) || "");
          if (!/already in progress/i.test(message)) {
            showAlert(message || "Could not start the onboarding workflow.", "danger");
            byId("workflow-start-card").classList.remove("d-none");
            byId("workflow-main").classList.add("d-none");
            byId("workflow-completed-card").classList.add("d-none");
            return;
          }
          await loadState();
        }
      }
      byId("workflow-start-card").classList.add("d-none");
      if (String(state.execution.status || "").toUpperCase() === "COMPLETED") {
        byId("workflow-main").classList.add("d-none");
        byId("workflow-completed-card").classList.remove("d-none");
        const verified = String(state.customer.status || "").toUpperCase() === "VERIFIED";
        setText("workflow-completed-copy", verified
          ? "All seven workflow steps are complete and the customer is VERIFIED."
          : "The workflow is complete, but the customer status is not VERIFIED. Review the customer record and its verification outcome.");
        byId("workflow-completed-badge").textContent = verified ? "Completed & Verified" : "Workflow completed";
        byId("workflow-completed-badge").className = verified ? "onboarding-result-badge" : "onboarding-status-chip";
        return;
      }
      byId("workflow-completed-card").classList.add("d-none");
      byId("workflow-main").classList.remove("d-none");
      state.currentIndex = activeStepIndex();
      if (state.currentIndex < 0) {
        showAlert("The execution has no active step. Ask an Administrator to inspect the workflow definition.", "warning");
        return;
      }
      renderProgress();
      const parts = window.location.pathname.split("/").filter(Boolean);
      const selectedSlug = parts.length >= 5 && parts[3] === "steps" ? parts[4] : "";
      const requestedIndex = STEPS.findIndex(function (step) { return step.slug === selectedSlug; });
      state.selectedIndex = requestedIndex >= 0 ? requestedIndex : state.currentIndex;
      if (redirectIfBase && !selectedSlug) {
        window.history.replaceState(null, "", routeFor(state.currentIndex));
      }
      renderNavigation();
      await renderSelectedStep();
    } catch (error) {
      showAlert(error.message || "Could not load this customer's onboarding workflow.", "danger");
    }
  }

  async function signOut() {
    const button = byId("logout-button");
    if (button) button.disabled = true;
    try { await auth.logout(); } finally { window.location.replace("/"); }
  }

  async function initialize() {
    const pathParts = window.location.pathname.split("/").filter(Boolean);
    state.customerId = pathParts.length >= 2 ? decodeURIComponent(pathParts[1]) : "";
    if (!state.customerId) {
      showAlert("A customer ID was not supplied in the page URL.", "danger");
      return;
    }
    const logout = byId("logout-button");
    if (logout) logout.addEventListener("click", signOut);
    window.addEventListener("finpilot:session-expired", function () { window.location.replace("/"); });
    byId("start-workflow-button").addEventListener("click", startWorkflow);
    byId("advance-step-button").addEventListener("click", advanceCurrentStep);

    window.addEventListener("finpilot:verification-approved", async function () {
      if (state.selectedIndex !== 4) return;
      try {
        await loadVerificationCases();
        state.stepDataReady = computeVerificationDataReady();
        updateAdvanceState();
      } catch (_error) {
        // Keep the existing button state if the refresh fails.
      }
    });

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") refreshDocumentUploadState();
    });

    await boot(true);
  }

  document.addEventListener("DOMContentLoaded", initialize);
})();