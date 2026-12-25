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
    const stepRole = normalize(
      step.assigned_role || STEPS[state.selectedIndex].defaultRole
    );
    if (userRole === "ADMINISTRATOR") return true;
    if (userRole === stepRole) return true;
    if (
      state.singleEmployeeMode &&
      userRole === "CUSTOMERONBOARDINGOFFICER" &&
      stepRole === "COMPLIANCEOFFICER"
    ) {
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

  function appendLinkCard(container, title, description, href, buttonText) {
    const card = make("div", "step-action-card");
    card.appendChild(make("h3", "", title));
    card.appendChild(make("p", "", description));
    const link = make("a", "btn btn-outline-primary btn-sm", buttonText);
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener";
    card.appendChild(link);
    container.appendChild(card);
  }

  function categoryCount(category) {
    const counts = state.progress.document_category_counts || {};
    const match = Object.keys(counts).find(function (key) { return normalize(key) === normalize(category); });
    return match ? Number(counts[match] || 0) : 0;
  }

  async function refreshDocumentUploadState() {
    if (state.selectedIndex !== 3) return;
    try {
      state.progress = await request(customerPath("/onboarding/progress"));
    } catch (_error) {
      return;
    }
    const nextReady = categoryCount("IDENTITY") > 0 && categoryCount("ADDRESS") > 0;
    if (nextReady === state.stepDataReady) {
      updateAdvanceState();
      return;
    }
    const wasAcknowledged = state.acknowledgement === true;
    state.stepDataReady = nextReady;
    await renderSelectedStep();
    if (wasAcknowledged) {
      const checkbox = document.querySelector(
        "#step-content .step-checklist input[type='checkbox']"
      );
      if (checkbox) {
        checkbox.checked = true;
        state.acknowledgement = true;
        updateAdvanceState();
      }
    }
  }

  async function renderDocumentUpload(container) {
    try {
      state.progress = await request(customerPath("/onboarding/progress"));
    } catch (_error) {
      // Keep the previous snapshot if the refresh fails.
    }
    const identity = categoryCount("IDENTITY");
    const address = categoryCount("ADDRESS");
    const grid = make("div", "step-count-grid");
    [[identity, "Identity documents"], [address, "Address documents"],
     [state.progress.document_count || 0, "Total documents"]].forEach(function (item) {
      const card = make("div", "step-count-item");
      card.append(make("strong", "", String(item[0])), make("small", "", item[1]));
      grid.appendChild(card);
    });
    container.appendChild(grid);

    appendLinkCard(
      container,
      "Collect and review documents",
      "Open the staff-assisted document workspace to upload scans or PDFs, run OCR and extraction, correct extracted fields, and approve the extraction after comparing it with the source document.",
      "/customers/" + encodeURIComponent(state.customerId) + "/onboarding/documents",
      "Open document collection"
    );
    createAcknowledgement(
      container,
      "I confirmed that the required identity and address documents have been uploaded and reviewed."
    );
    state.stepDataReady = identity > 0 && address > 0;
    if (!state.stepDataReady) {
      container.appendChild(make("div", "alert alert-warning mb-0",
        "Upload at least one identity document and one proof-of-address document before advancing."));
    }
  }

  async function loadVerificationCases() {
    state.verificationCases = await request(customerPath("/onboarding/verification-cases"));
    if (!Array.isArray(state.verificationCases)) state.verificationCases = [];
  }

  // A rejected/expired case remains in the audit history. Evaluate the newest
  // case for each verification type so a properly opened replacement case can
  // satisfy the identity-verification stage without deleting history.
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

    // Inline risk assessment and verification approval.
    // The risk score is customer-level, so one assessment covers both the
    // identity and the address verification cases. Both are approved together
    // from the panel.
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
      await renderDocumentUpload(container);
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
    state.singleEmployeeMode = progress.single_employee_mode_enabled === true;
    state.customer = progress.customer;
    state.execution = progress.execution;
    state.user = user;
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

  async function boot(redirectIfBase) {
    try {
      await loadState();
      if (!state.execution) {
        const role = normalize(state.user && state.user.role);
        const canStart =
          role === "ADMINISTRATOR" || role === "CUSTOMERONBOARDINGOFFICER";
        if (!canStart) {
          byId("workflow-start-card").classList.remove("d-none");
          byId("workflow-main").classList.add("d-none");
          byId("workflow-completed-card").classList.add("d-none");
          return;
        }
        // Auto-start so the staff-assisted create flow goes straight to
        // Step 1 (Create Account) instead of an extra confirmation screen.
        try {
          await request(customerPath("/onboarding"), {
            method: "POST",
            body: { intake_channel: "STAFF_ASSISTED" },
          });
          await loadState();
        } catch (error) {
          const message = String((error && error.message) || "");
          if (!/already in progress/i.test(message)) {
            showAlert(
              message || "Could not start the onboarding workflow.",
              "danger"
            );
            byId("workflow-start-card").classList.remove("d-none");
            byId("workflow-main").classList.add("d-none");
            byId("workflow-completed-card").classList.add("d-none");
            return;
          }
          // A concurrent submit already created the execution; reload and go on.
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

    window.addEventListener("focus", refreshDocumentUploadState);
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") refreshDocumentUploadState();
    });

    await boot(true);
  }

  document.addEventListener("DOMContentLoaded", initialize);
})();