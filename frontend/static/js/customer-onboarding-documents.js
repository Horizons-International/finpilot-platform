(function () {
  "use strict";

  const api = window.FinPilotApi;
  const auth = window.FinPilotAuth;
  const state = {
    customerId: "",
    user: null,
    customer: null,
    types: [],
    cases: [],
    documents: [],
    reviewBundle: null,
    previewUrl: null,
    processing: new Set(),
  };
  const $ = (selector) => document.querySelector(selector);
  const normalize = (value) => String(value || "").replace(/[^a-z0-9]/gi, "").toUpperCase();
  const label = (value) => String(value || "Unknown").replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  function showAlert(id, message, kind) {
    const node = document.getElementById(id);
    node.className = "alert alert-" + (kind || "danger");
    node.textContent = message;
    node.classList.remove("d-none");
  }
  function hideAlert(id) { const node = document.getElementById(id); if (node) node.classList.add("d-none"); }
  function setText(id, value) { const node = document.getElementById(id); if (node) node.textContent = value == null || value === "" ? "—" : String(value); }
  function apiCustomer(suffix) { return "/api/v1/customers/" + encodeURIComponent(state.customerId) + (suffix || ""); }
  function documentPath(id, suffix) { return "/api/v1/documents/" + encodeURIComponent(id) + (suffix || ""); }
  function caseDocumentsPath(caseId) { return apiCustomer("/verification-cases/" + encodeURIComponent(caseId) + "/documents"); }

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function roleCanUseDocuments(user) {
    const role = normalize(user && user.role);
    return role === "ADMINISTRATOR" || role === "CUSTOMERONBOARDINGOFFICER";
  }

  async function loadCases() {
    state.cases = await api.request(apiCustomer("/onboarding/verification-cases"));
    if (!Array.isArray(state.cases)) state.cases = [];
  }

  async function getOrCreateCase(category) {
    const existing = state.cases.find((item) => normalize(item.verification_type) === normalize(category) && ["NOT_STARTED", "PENDING", "UNDER_REVIEW"].includes(normalize(item.status)));
    if (existing) return existing;
    const created = await api.request(apiCustomer("/onboarding/verification-cases"), {
      method: "POST",
      body: { verification_type: category },
    });
    state.cases.push(created);
    renderCaseSummary();
    return created;
  }

  async function loadTypes() {
    state.types = await api.request("/api/v1/verification-document-types/active");
    if (!Array.isArray(state.types)) state.types = [];
    const select = $("#document-type");
    select.replaceChildren(new Option("Select a document type", ""));
    ["IDENTITY", "ADDRESS"].forEach((category) => {
      const items = state.types.filter((item) => normalize(item.category) === category);
      if (!items.length) return;
      const group = document.createElement("optgroup");
      group.label = label(category);
      items.forEach((item) => group.appendChild(new Option(item.name, item.id)));
      select.appendChild(group);
    });
    if (!state.types.length) {
      select.replaceChildren(new Option("No active document types configured", ""));
      showAlert("page-alert", "Your tenant has no active verification document types. An Administrator must configure document types before documents can be uploaded.", "warning");
    }
  }

  async function loadDocuments() {
    const all = [];
    for (const item of state.cases) {
      try {
        const result = await api.request(caseDocumentsPath(item.id));
        (result && Array.isArray(result.documents) ? result.documents : []).forEach((doc) => {
          all.push(Object.assign({}, doc, { verification_type: item.verification_type, verification_case_id: item.id }));
        });
      } catch (error) {
        showAlert("page-alert", "Could not retrieve documents for a verification case: " + (error.message || "Unknown error"), "warning");
      }
    }
    state.documents = all.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    await Promise.all(state.documents.map(loadDocumentStates));
    renderDocuments();
  }

  async function optionalRequest(path) {
    try { return await api.request(path); }
    catch (error) { if (error && error.status === 404) return null; throw error; }
  }

  async function loadDocumentStates(doc) {
    const [ocr, extraction, review] = await Promise.all([
      optionalRequest(documentPath(doc.id, "/ocr")).catch(() => null),
      optionalRequest(documentPath(doc.id, "/extraction")).catch(() => null),
      optionalRequest(documentPath(doc.id, "/review")).catch(() => null),
    ]);
    doc.ocr_state = ocr;
    doc.extraction_state = extraction;
    doc.review_bundle = review;
  }

  function renderCaseSummary() {
    const identities = state.cases.filter((item) => normalize(item.verification_type) === "IDENTITY");
    const addresses = state.cases.filter((item) => normalize(item.verification_type) === "ADDRESS");
    setText("case-status-summary", "Identity cases: " + identities.map((x) => label(x.status)).join(", ") + (addresses.length ? " · Address cases: " + addresses.map((x) => label(x.status)).join(", ") : " · Address case will be created when the first address document is uploaded."));
  }

  function documentReviewStatus(doc) {
    const extraction = doc.review_bundle && doc.review_bundle.extraction;
    if (extraction) return normalize(extraction.review_status);
    if (doc.extraction_state) return normalize(doc.extraction_state.extraction_status || doc.extraction_state.status);
    return "NOT_STARTED";
  }

  function renderDocuments() {
    const list = $("#document-list");
    list.replaceChildren();
    const identityDocs = state.documents.filter((x) => normalize(x.verification_type) === "IDENTITY");
    const addressDocs = state.documents.filter((x) => normalize(x.verification_type) === "ADDRESS");
    setText("identity-count", identityDocs.length);
    setText("address-count", addressDocs.length);
    setText("total-count", state.documents.length);
    if (!state.documents.length) {
      list.appendChild(make("div", "text-secondary small", "No documents have been uploaded for this customer yet."));
      renderCaseSummary();
      return;
    }
    state.documents.forEach((doc) => {
      const row = make("article", "onboarding-document-row");
      const copy = make("div", "onboarding-document-copy");
      copy.appendChild(make("strong", "", doc.file_name || "Uploaded document"));
      copy.appendChild(make("small", "", label(doc.verification_type) + " · " + (doc.file_type || "File") + " · " + label(doc.status)));
      const ocrStatus = normalize(doc.ocr_state && doc.ocr_state.status);
      const extractionStatus = normalize(doc.extraction_state && (doc.extraction_state.extraction_status || doc.extraction_state.status));
      const reviewStatus = documentReviewStatus(doc);
      copy.appendChild(make("small", "", "OCR: " + label(ocrStatus || "NOT STARTED") + " · Extraction: " + label(extractionStatus || "NOT STARTED") + " · Review: " + label(reviewStatus)));
      if (doc.review_bundle && doc.review_bundle.extraction && doc.review_bundle.extraction.rejection_reason) {
        copy.appendChild(make("small", "text-danger", "Rejected: " + doc.review_bundle.extraction.rejection_reason));
      }
      const actions = make("div", "onboarding-document-actions");
      if (ocrStatus !== "COMPLETED" || extractionStatus !== "COMPLETED") {
        const process = make("button", "btn btn-sm btn-outline-primary", state.processing.has(doc.id) ? "Processing…" : "Run / retry OCR and extraction");
        process.type = "button";
        process.disabled = state.processing.has(doc.id);
        process.addEventListener("click", () => processDocument(doc.id));
        actions.appendChild(process);
      }
      if (extractionStatus === "COMPLETED") {
        const review = make("button", "btn btn-sm btn-outline-secondary", reviewStatus === "APPROVED" ? "View approved extraction" : "Review extracted fields");
        review.type = "button";
        review.addEventListener("click", () => openReview(doc.id));
        actions.appendChild(review);
      }
      row.append(copy, actions);
      list.appendChild(row);
    });
    renderCaseSummary();
  }

  async function processDocument(documentId) {
    state.processing.add(documentId);
    renderDocuments();
    setText("upload-progress", "Running OCR and structured extraction…");
    try {
      let ocr = await optionalRequest(documentPath(documentId, "/ocr"));
      if (normalize(ocr && ocr.status) !== "COMPLETED") {
        ocr = await api.request(documentPath(documentId, "/ocr"), { method: "POST" });
      }
      if (normalize(ocr && ocr.status) !== "COMPLETED") throw new Error((ocr && ocr.error_message) || "OCR did not complete successfully.");
      let extraction = await optionalRequest(documentPath(documentId, "/extraction"));
      if (normalize(extraction && (extraction.extraction_status || extraction.status)) !== "COMPLETED") {
        extraction = await api.request(documentPath(documentId, "/extraction"), { method: "POST" });
      }
      if (normalize(extraction && (extraction.extraction_status || extraction.status)) !== "COMPLETED") throw new Error((extraction && extraction.error_message) || "Structured extraction did not complete successfully.");
      setText("upload-progress", "OCR and extraction completed. Review the extracted values against the original document.");
      await loadDocuments();
      await openReview(documentId);
    } catch (error) {
      setText("upload-progress", error.message || "Document processing failed.");
      showAlert("page-alert", error.message || "Could not process the document.", "warning");
      await loadDocuments();
    } finally {
      state.processing.delete(documentId);
      renderDocuments();
    }
  }

  async function uploadDocument(event) {
    event.preventDefault();
    hideAlert("page-alert");
    const typeId = $("#document-type").value;
    const file = $("#document-file").files && $("#document-file").files[0];
    const type = state.types.find((item) => item.id === typeId);
    if (!type) return showAlert("page-alert", "Select an active document type.", "warning");
    if (!file) return showAlert("page-alert", "Choose a document file.", "warning");
    const category = normalize(type.category);
    if (!["IDENTITY", "ADDRESS"].includes(category)) return showAlert("page-alert", "Only identity and address documents are supported in this standard onboarding flow.", "warning");

    const button = $("#upload-button");
    button.disabled = true;
    button.textContent = "Uploading…";
    try {
      const verificationCase = await getOrCreateCase(category);
      const body = new FormData();
      body.append("document_type_id", type.id);
      body.append("file", file, file.name);
      const uploaded = await api.request(caseDocumentsPath(verificationCase.id), { method: "POST", body });
      if (!uploaded || !uploaded.id) throw new Error("The upload response did not include a document ID.");
      $("#document-file").value = "";
      $("#document-type").value = "";
      await loadDocuments();
      await processDocument(uploaded.id);
    } catch (error) {
      showAlert("page-alert", error.message || "Document upload failed.", "danger");
      await loadDocuments();
    } finally {
      button.disabled = false;
      button.textContent = "Upload and process";
    }
  }

  function addReviewField(container, key, value, isAdditional) {
    const wrap = make("div", "col-12 col-md-6 review-field");
    const labelNode = make("label", "", label(key));
    const input = make("input", "form-control");
    input.type = /date/.test(key) && /^\d{4}-\d{2}-\d{2}/.test(String(value || "")) ? "date" : "text";
    input.value = value == null ? "" : String(value).slice(0, input.type === "date" ? 10 : undefined);
    input.dataset.reviewField = key;
    if (isAdditional) input.dataset.additionalField = "true";
    labelNode.htmlFor = "review-" + key.replace(/[^a-z0-9_-]/gi, "-");
    input.id = labelNode.htmlFor;
    wrap.append(labelNode, input);
    container.appendChild(wrap);
  }

  function revokePreview() {
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = null;
  }

  async function openReview(documentId) {
    hideAlert("review-alert");
    revokePreview();
    $("#review-panel").classList.remove("d-none");
    $("#review-panel").scrollIntoView({ behavior: "smooth", block: "start" });
    setText("review-subtitle", "Loading original document and extracted fields…");
    try {
      state.reviewBundle = await api.request(documentPath(documentId, "/review"));
      const preview = await api.requestBlob(documentPath(documentId, "/preview"));
      state.previewUrl = URL.createObjectURL(preview.blob);
      const previewContainer = $("#document-preview");
      previewContainer.replaceChildren();
      if (String(state.reviewBundle.document.file_type || "").toLowerCase().startsWith("image/")) {
        const image = make("img", "", "");
        image.src = state.previewUrl;
        image.alt = "Uploaded customer document";
        previewContainer.appendChild(image);
      } else {
        const frame = make("iframe", "", "");
        frame.src = state.previewUrl;
        frame.title = "Uploaded customer PDF";
        previewContainer.appendChild(frame);
      }
      setText("review-title", "Review " + (state.reviewBundle.document.file_name || "document"));
      setText("review-subtitle", (state.reviewBundle.document.file_type || "Document") + " · " + label(state.reviewBundle.extraction.review_status));
      setText("ocr-text", state.reviewBundle.ocr_result.extracted_text || "No OCR text was returned.");
      renderReviewFields();
    } catch (error) {
      showAlert("review-alert", error.message || "Could not load the extraction review.", "danger");
    }
  }

  function renderReviewFields() {
    const extraction = state.reviewBundle.extraction;
    const canonical = $("#canonical-fields");
    const additional = $("#additional-fields");
    canonical.replaceChildren();
    additional.replaceChildren();
    ["first_name", "middle_name", "last_name", "date_of_birth", "nationality", "document_number", "expiry_date", "address"].forEach((key) => {
      addReviewField(canonical, key, extraction[key], false);
    });
    const fields = extraction.additional_fields || {};
    Object.keys(fields).filter((key) => !["is_synthetic_sample", "uploaded_document_type"].includes(key)).sort().forEach((key) => {
      addReviewField(additional, key, fields[key], true);
    });
    const warnings = $("#review-warnings");
    warnings.replaceChildren();
    if (fields.is_synthetic_sample === true) warnings.appendChild(make("div", "review-warning", "Synthetic test sample detected. It is not valid real customer identity evidence."));
    (extraction.validation_warnings || []).forEach((warning) => warnings.appendChild(make("div", "review-warning", warning)));
    const pending = normalize(extraction.review_status) === "PENDING_REVIEW";
    ["#review-form input", "#review-form button"].forEach((selector) => {
      document.querySelectorAll(selector).forEach((node) => { node.disabled = !pending; });
    });
    $("#approve-review").disabled = !pending;
    $("#reject-review").disabled = !pending;
    $("#save-review").disabled = !pending;
    if (!pending) showAlert("review-alert", "This extraction has already been reviewed. It is read-only.", "info");
  }

  function reviewPayload() {
    const payload = { additional_fields: {} };
    document.querySelectorAll("#canonical-fields [data-review-field]").forEach((input) => {
      const value = String(input.value || "").trim();
      payload[input.dataset.reviewField] = value || null;
    });
    document.querySelectorAll("#additional-fields [data-review-field]").forEach((input) => {
      payload.additional_fields[input.dataset.reviewField] = String(input.value || "").trim();
    });
    return payload;
  }

  async function saveCorrections(event) {
    event.preventDefault();
    if (!state.reviewBundle) return;
    const button = $("#save-review");
    button.disabled = true;
    try {
      state.reviewBundle.extraction = await api.request(documentPath(state.reviewBundle.document.id, "/review"), { method: "PATCH", body: reviewPayload() });
      renderReviewFields();
      showAlert("review-alert", "Corrections saved. Explicit approval is still required.", "success");
      await loadDocuments();
    } catch (error) {
      showAlert("review-alert", error.message || "Could not save extraction corrections.", "danger");
    } finally { button.disabled = false; }
  }

  async function approveReview() {
    if (!state.reviewBundle) return;
    if (!window.confirm("Approve these extracted fields after comparing them with the original document?")) return;
    const button = $("#approve-review");
    button.disabled = true;
    try {
      state.reviewBundle.extraction = await api.request(documentPath(state.reviewBundle.document.id, "/review/approve"), { method: "POST" });
      renderReviewFields();
      showAlert("review-alert", "Extraction approved and supported identity fields applied to the customer profile.", "success");
      await loadDocuments();
    } catch (error) {
      showAlert("review-alert", error.message || "Could not approve this extraction.", "danger");
    } finally { button.disabled = false; }
  }

  async function rejectReview() {
    if (!state.reviewBundle) return;
    const reason = window.prompt("Enter the reason for rejecting this extraction:");
    if (!reason || !reason.trim()) return;
    const button = $("#reject-review");
    button.disabled = true;
    try {
      state.reviewBundle.extraction = await api.request(documentPath(state.reviewBundle.document.id, "/review/reject"), { method: "POST", body: { reason: reason.trim() } });
      renderReviewFields();
      showAlert("review-alert", "Extraction rejected and the reason recorded.", "success");
      await loadDocuments();
    } catch (error) {
      showAlert("review-alert", error.message || "Could not reject this extraction.", "danger");
    } finally { button.disabled = false; }
  }

  async function initialize() {
    const parts = window.location.pathname.split("/").filter(Boolean);
    state.customerId = parts.length >= 2 ? decodeURIComponent(parts[1]) : "";
    if (!state.customerId) return showAlert("page-alert", "Customer ID is missing from the page URL.", "danger");
    if (!api || !auth || !auth.hasSession()) return window.location.replace("/");
    try {
      const [customer, user] = await Promise.all([api.request(apiCustomer("")), auth.getCurrentUser()]);
      if (!roleCanUseDocuments(user)) {
        showAlert("page-alert", "This workspace is for Customer Onboarding Officers and Administrators. Reviewer case decisions remain in Verification.", "warning");
        $("#upload-form").querySelectorAll("input, select, button").forEach((item) => { item.disabled = true; });
        return;
      }
      state.customer = customer;
      state.user = user;
      const name = [customer.first_name, customer.middle_name, customer.last_name].filter(Boolean).join(" ");
      setText("customer-title", name + " · Document collection");
      setText("customer-meta", [customer.email, customer.phone_number, "Customer ID: " + customer.id].filter(Boolean).join(" · "));
      setText("user-name", [user.first_name, user.last_name].filter(Boolean).join(" ") || user.email);
      setText("user-role", label(user.role));
      setText("user-avatar", ([user.first_name, user.last_name].filter(Boolean).join(" ") || user.email || "F").slice(0, 1).toUpperCase());
      $("#return-stepper").href = "/customers/" + encodeURIComponent(state.customerId) + "/onboarding/steps/document-upload";
      $("#return-profile").href = "/customers/" + encodeURIComponent(state.customerId);
      await Promise.all([loadCases(), loadTypes()]);
      renderCaseSummary();
      await loadDocuments();
    } catch (error) {
      showAlert("page-alert", error.message || "Could not open this customer's document workspace.", "danger");
    }

    $("#upload-form").addEventListener("submit", uploadDocument);
    $("#refresh-documents").addEventListener("click", async () => { await loadCases(); await loadDocuments(); });
    $("#review-form").addEventListener("submit", saveCorrections);
    $("#approve-review").addEventListener("click", approveReview);
    $("#reject-review").addEventListener("click", rejectReview);
    $("#close-review").addEventListener("click", () => { revokePreview(); $("#review-panel").classList.add("d-none"); });
    $("#logout-button").addEventListener("click", async () => { await auth.logout(); window.location.replace("/"); });
    window.addEventListener("beforeunload", revokePreview);
  }

  document.addEventListener("DOMContentLoaded", initialize);
})();
