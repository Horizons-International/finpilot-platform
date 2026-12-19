(function () {
  "use strict";

  const api = window.FinPilotApi;
  const state = {
    customerId: "",
    cases: [],
    types: [],
    documents: [],
    processing: new Set(),
    reviewBundle: null,
    previewUrl: null,
    container: null,
    canEdit: false,
    advanceButton: null,
    acknowledgement: null,
  };

  const normalize = (value) => String(value || "").replace(/[^a-z0-9]/gi, "").toUpperCase();
  const label = (value) => String(value || "Unknown").replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
  const customerPath = (suffix) => "/api/v1/customers/" + encodeURIComponent(state.customerId) + (suffix || "");
  const documentPath = (id, suffix) => "/api/v1/documents/" + encodeURIComponent(id) + (suffix || "");
  const caseDocumentsPath = (caseId) => customerPath("/verification-cases/" + encodeURIComponent(caseId) + "/documents");

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function setStatus(message, kind) {
    const node = state.container && state.container.querySelector("[data-document-alert]");
    if (!node) return;
    node.className = "alert alert-" + (kind || "info") + " mb-3";
    node.textContent = message;
    node.classList.remove("d-none");
  }

  function clearStatus() {
    const node = state.container && state.container.querySelector("[data-document-alert]");
    if (node) node.classList.add("d-none");
  }

  function revokePreview() {
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = null;
  }

  async function optionalRequest(path) {
    try {
      return await api.request(path);
    } catch (error) {
      if (error && error.status === 404) return null;
      throw error;
    }
  }

  async function loadCases() {
    state.cases = await api.request(customerPath("/onboarding/verification-cases"));
    if (!Array.isArray(state.cases)) state.cases = [];
  }

  async function getOrCreateCase(category) {
    const existing = state.cases.find((item) =>
      normalize(item.verification_type) === normalize(category) &&
      ["NOTSTARTED", "PENDING", "UNDERREVIEW"].includes(normalize(item.status))
    );
    if (existing) return existing;

    const created = await api.request(customerPath("/onboarding/verification-cases"), {
      method: "POST",
      body: { verification_type: String(category).toUpperCase() },
    });
    state.cases.push(created);
    renderCaseSummary();
    return created;
  }

  async function loadTypes() {
    state.types = await api.request("/api/v1/verification-document-types/active");
    if (!Array.isArray(state.types)) state.types = [];
    const select = state.container.querySelector("[data-document-type]");
    select.replaceChildren(new Option("Select a document type", ""));

    ["IDENTITY", "ADDRESS"].forEach((category) => {
      const types = state.types.filter((item) => normalize(item.category) === category);
      if (!types.length) return;
      const group = document.createElement("optgroup");
      group.label = label(category);
      types.forEach((item) => group.appendChild(new Option(item.name, item.id)));
      select.appendChild(group);
    });

    if (!state.types.some((item) => ["IDENTITY", "ADDRESS"].includes(normalize(item.category)))) {
      select.replaceChildren(new Option("No active identity or address document types", ""));
      setStatus("No active identity or address document types are configured. Ask an Administrator to configure them before uploading documents.", "warning");
    }
  }

  async function loadDocumentStates(document) {
    const [ocr, extraction, review] = await Promise.all([
      optionalRequest(documentPath(document.id, "/ocr")).catch(() => null),
      optionalRequest(documentPath(document.id, "/extraction")).catch(() => null),
      optionalRequest(documentPath(document.id, "/review")).catch(() => null),
    ]);
    document.ocr_state = ocr;
    document.extraction_state = extraction;
    document.review_bundle = review;
  }

  async function loadDocuments() {
    const documents = [];
    for (const verificationCase of state.cases) {
      const result = await api.request(caseDocumentsPath(verificationCase.id));
      const caseDocuments = result && Array.isArray(result.documents) ? result.documents : [];
      caseDocuments.forEach((document) => {
        documents.push(Object.assign({}, document, {
          verification_type: verificationCase.verification_type,
          verification_case_id: verificationCase.id,
          verification_case_status: verificationCase.status,
        }));
      });
    }
    state.documents = documents.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    await Promise.all(state.documents.map(loadDocumentStates));
    renderDocuments();
    syncAdvanceState();
  }

  function reviewStatus(document) {
    const extraction = document.review_bundle && document.review_bundle.extraction;
    if (extraction) return normalize(extraction.review_status);
    if (document.extraction_state) return normalize(document.extraction_state.review_status);
    return "NOT_STARTED";
  }

  function isCurrentEvidence(document) {
    const documentStatus = normalize(document.status);
    const caseStatus = normalize(document.verification_case_status);
    return !["SUPERSEDED", "REJECTED", "EXPIRED"].includes(documentStatus) &&
      !["REJECTED", "EXPIRED"].includes(caseStatus);
  }

  function countDocuments(category) {
    return state.documents.filter((document) =>
      isCurrentEvidence(document) && normalize(document.verification_type) === category
    ).length;
  }

  function allExtractionsApproved() {
    const currentEvidence = state.documents.filter(isCurrentEvidence);
    return currentEvidence.length > 0 &&
      currentEvidence.every((document) => reviewStatus(document) === "APPROVED");
  }

  function renderCounts() {
    const counts = state.container.querySelector("[data-document-counts]");
    counts.replaceChildren();
    [
      [countDocuments("IDENTITY"), "Identity"],
      [countDocuments("ADDRESS"), "Address"],
      [state.documents.length, "Total"],
    ].forEach(([count, title]) => {
      const item = make("div", "step-count-item");
      item.append(make("strong", "", String(count)), make("small", "", title));
      counts.appendChild(item);
    });
  }

  function renderCaseSummary() {
    const identityCases = state.cases.filter((item) => normalize(item.verification_type) === "IDENTITY");
    const addressCases = state.cases.filter((item) => normalize(item.verification_type) === "ADDRESS");
    const text = "Identity cases: " + (identityCases.map((item) => label(item.status)).join(", ") || "Not created") +
      " · Address cases: " + (addressCases.map((item) => label(item.status)).join(", ") || "Not created");
    const target = state.container.querySelector("[data-case-summary]");
    target.textContent = text;
  }

  function renderDocuments() {
    const list = state.container.querySelector("[data-document-list]");
    list.replaceChildren();
    renderCounts();
    renderCaseSummary();

    if (!state.documents.length) {
      list.appendChild(make("div", "step-address-empty", "No documents have been uploaded yet. Upload at least one identity document and one proof-of-address document."));
      syncAdvanceState();
      return;
    }

    state.documents.forEach((document) => {
      const row = make("article", "onboarding-document-row");
      const copy = make("div", "onboarding-document-copy");
      copy.appendChild(make("strong", "", document.file_name || "Uploaded document"));
      copy.appendChild(make("small", "", label(document.verification_type) + " · " + (document.file_type || "File") + " · " + label(document.status) + " · Case: " + label(document.verification_case_status)));
      const ocrStatus = normalize(document.ocr_state && document.ocr_state.status) || "NOT_STARTED";
      const extractionStatus = normalize(document.extraction_state && document.extraction_state.extraction_status) || "NOT_STARTED";
      const extractionReview = reviewStatus(document);
      copy.appendChild(make("small", "", "OCR: " + label(ocrStatus) + " · Extraction: " + label(extractionStatus) + " · Human review: " + label(extractionReview)));
      if (document.extraction_state && document.extraction_state.error_message) {
        copy.appendChild(make("small", "text-danger", document.extraction_state.error_message));
      }

      const actions = make("div", "onboarding-document-actions");
      if (ocrStatus !== "COMPLETED" || extractionStatus !== "COMPLETED") {
        const process = make("button", "btn btn-sm btn-outline-primary", state.processing.has(document.id) ? "Processing…" : "Run / retry OCR and extraction");
        process.type = "button";
        process.disabled = !state.canEdit || state.processing.has(document.id);
        process.addEventListener("click", () => processDocument(document.id));
        actions.appendChild(process);
      }
      if (extractionStatus === "COMPLETED") {
        const review = make("button", "btn btn-sm btn-outline-secondary", extractionReview === "APPROVED" ? "View approved extraction" : "Review extracted fields");
        review.type = "button";
        review.disabled = !state.canEdit;
        review.addEventListener("click", () => openReview(document.id));
        actions.appendChild(review);
      }
      row.append(copy, actions);
      list.appendChild(row);
    });
    syncAdvanceState();
  }

  function syncAdvanceState() {
    if (!state.advanceButton || !state.acknowledgement) return;
    const hasIdentity = countDocuments("IDENTITY") > 0;
    const hasAddress = countDocuments("ADDRESS") > 0;
    const approved = allExtractionsApproved();
    const confirmed = state.acknowledgement.checked;
    const ready = hasIdentity && hasAddress && approved;
    state.advanceButton.disabled = !state.canEdit || !ready || !confirmed;

    const help = document.getElementById("advance-help");
    if (!help) return;
    if (!hasIdentity || !hasAddress) {
      help.textContent = "Upload at least one identity document and one proof-of-address document before continuing.";
    } else if (!approved) {
      help.textContent = "Run OCR and extraction for every uploaded document, review the extracted fields against the original, and approve each extraction before continuing.";
    } else if (!confirmed) {
      help.textContent = "Confirm the document checklist to enable the advance button.";
    } else {
      help.textContent = "Both document categories are present and every extraction has been approved. You can now advance.";
    }
  }

  async function processDocument(documentId) {
    state.processing.add(documentId);
    renderDocuments();
    clearStatus();
    setStatus("Running OCR and structured extraction…", "info");
    try {
      let ocr = await optionalRequest(documentPath(documentId, "/ocr"));
      if (normalize(ocr && ocr.status) !== "COMPLETED") {
        ocr = await api.request(documentPath(documentId, "/ocr"), { method: "POST" });
      }
      if (normalize(ocr && ocr.status) !== "COMPLETED") {
        throw new Error((ocr && ocr.error_message) || "OCR did not complete successfully.");
      }

      let extraction = await optionalRequest(documentPath(documentId, "/extraction"));
      if (normalize(extraction && extraction.extraction_status) !== "COMPLETED") {
        extraction = await api.request(documentPath(documentId, "/extraction"), { method: "POST" });
      }
      if (normalize(extraction && extraction.extraction_status) !== "COMPLETED") {
        throw new Error((extraction && extraction.error_message) || "Structured extraction did not complete successfully.");
      }

      setStatus("OCR and extraction completed. Compare the extracted fields with the original document and approve the review.", "success");
      await loadDocuments();
      await openReview(documentId);
    } catch (error) {
      setStatus(error.message || "Document processing failed.", "danger");
      await loadDocuments().catch(() => {});
    } finally {
      state.processing.delete(documentId);
      renderDocuments();
    }
  }

  async function uploadDocument(event) {
    event.preventDefault();
    clearStatus();
    const typeSelect = state.container.querySelector("[data-document-type]");
    const fileInput = state.container.querySelector("[data-document-file]");
    const uploadButton = state.container.querySelector("[data-upload-button]");
    const documentType = state.types.find((item) => item.id === typeSelect.value);
    const file = fileInput.files && fileInput.files[0];

    if (!documentType) return setStatus("Select an active document type.", "warning");
    if (!file) return setStatus("Choose a PDF or image file to upload.", "warning");
    const category = normalize(documentType.category);
    if (!["IDENTITY", "ADDRESS"].includes(category)) {
      return setStatus("Only identity and address documents are supported in this onboarding step.", "warning");
    }

    uploadButton.disabled = true;
    uploadButton.textContent = "Uploading…";
    try {
      const verificationCase = await getOrCreateCase(category);
      const formData = new FormData();
      formData.append("document_type_id", documentType.id);
      formData.append("file", file, file.name);
      const uploaded = await api.request(caseDocumentsPath(verificationCase.id), {
        method: "POST",
        body: formData,
      });
      if (!uploaded || !uploaded.id) throw new Error("The upload response did not include a document ID.");
      fileInput.value = "";
      typeSelect.value = "";
      setStatus("Document uploaded. OCR and extraction will start now.", "success");
      await loadDocuments();
      await processDocument(uploaded.id);
    } catch (error) {
      setStatus(error.message || "Document upload failed.", "danger");
      await loadDocuments().catch(() => {});
    } finally {
      uploadButton.disabled = !state.canEdit;
      uploadButton.textContent = "Upload and review document";
    }
  }

  function addReviewField(container, key, value, additional) {
    const wrapper = make("div", "col-12 col-md-6 review-field");
    const labelNode = make("label", "", label(key));
    const input = make("input", "form-control");
    const raw = value == null ? "" : String(value);
    input.type = /date/.test(key) && /^\d{4}-\d{2}-\d{2}/.test(raw) ? "date" : "text";
    input.value = raw.slice(0, input.type === "date" ? 10 : undefined);
    input.dataset.reviewField = key;
    if (additional) input.dataset.additionalField = "true";
    input.id = "onboarding-review-" + key.replace(/[^a-z0-9_-]/gi, "-");
    labelNode.htmlFor = input.id;
    wrapper.append(labelNode, input);
    container.appendChild(wrapper);
  }

  function renderReviewFields() {
    const extraction = state.reviewBundle.extraction;
    const canonical = state.container.querySelector("[data-canonical-fields]");
    const additional = state.container.querySelector("[data-additional-fields]");
    canonical.replaceChildren();
    additional.replaceChildren();
    ["first_name", "middle_name", "last_name", "date_of_birth", "nationality", "document_number", "expiry_date", "address"].forEach((key) => {
      addReviewField(canonical, key, extraction[key], false);
    });
    const extra = extraction.additional_fields || {};
    Object.keys(extra).filter((key) => !["is_synthetic_sample", "uploaded_document_type"].includes(key)).sort().forEach((key) => {
      addReviewField(additional, key, extra[key], true);
    });

    const warnings = state.container.querySelector("[data-review-warnings]");
    warnings.replaceChildren();
    const synthetic = extra.is_synthetic_sample === true;
    const syntheticApprovalEnabled = state.reviewBundle.synthetic_approval_enabled === true;
    const validationWarnings = Array.isArray(extraction.validation_warnings)
      ? extraction.validation_warnings
      : [];
    const typeMismatch = validationWarnings.some((warning) =>
      String(warning).toLowerCase().startsWith("document type mismatch:")
    );

    if (synthetic) {
      warnings.appendChild(make(
        "div",
        "review-warning",
        syntheticApprovalEnabled
          ? "Synthetic test sample detected. It is not valid real customer evidence. TEST MODE is enabled for this non-production environment, so you may approve this fixture for workflow testing only."
          : "Synthetic test sample detected. It is not valid real customer evidence. Approval is disabled. In docker/.env set ENVIRONMENT=development and ALLOW_SYNTHETIC_DOCUMENT_APPROVAL=true, then recreate the backend containers."
      ));
    }
    validationWarnings.forEach((warning) => {
      warnings.appendChild(make("div", "review-warning", warning));
    });

    const pending = normalize(extraction.review_status) === "PENDINGREVIEW";
    const form = state.container.querySelector("[data-review-form]");
    form.querySelectorAll("input, button").forEach((node) => {
      node.disabled = !state.canEdit || !pending;
    });
    state.container.querySelector("[data-save-review]").disabled = !state.canEdit || !pending;
    state.container.querySelector("[data-reject-review]").disabled = !state.canEdit || !pending;
    const approve = state.container.querySelector("[data-approve-review]");
    const approvalBlockedBySynthetic = synthetic && !syntheticApprovalEnabled;
    approve.disabled = !state.canEdit || !pending || typeMismatch || approvalBlockedBySynthetic;
    approve.textContent = synthetic && syntheticApprovalEnabled
      ? "Approve test extraction"
      : "Approve extraction";
    approve.title = !state.canEdit
      ? "This onboarding step is read-only for the current user or is no longer active."
      : !pending
        ? "Only a pending extraction can be approved."
        : typeMismatch
          ? "The selected document type does not match the detected document type. Correct the upload before approval."
          : approvalBlockedBySynthetic
            ? "Enable ALLOW_SYNTHETIC_DOCUMENT_APPROVAL in development/testing and restart the backend."
            : synthetic
              ? "Test-only approval is enabled. This document remains fictional and must never be used as real evidence."
              : "Approve the extraction after comparing it with the original document.";

    const status = state.container.querySelector("[data-review-status]");
    if (!state.canEdit) {
      status.textContent = "This document is read-only here. Open the active Document Upload step with an Administrator or the assigned Customer Onboarding Officer.";
      status.className = "small text-warning mb-3";
    } else if (!pending) {
      status.textContent = "This extraction has already been reviewed. It is read-only: " + label(extraction.review_status) + ".";
      status.className = "small text-success mb-3";
    } else if (typeMismatch) {
      status.textContent = "Approval is blocked because the selected document type does not match the detected type. Upload the file using the correct type.";
      status.className = "small text-danger mb-3";
    } else if (approvalBlockedBySynthetic) {
      status.textContent = "This is a fictional test document. It can only be approved when the backend reports synthetic test approval as enabled in development/testing.";
      status.className = "small text-warning mb-3";
    } else if (synthetic) {
      status.textContent = "TEST MODE: synthetic extraction approval is enabled. Compare the preview and OCR text, correct fields if needed, then approve this test fixture.";
      status.className = "small text-warning mb-3";
    } else {
      status.textContent = "Pending human review. Compare the preview and OCR text, correct fields if needed, then approve or reject.";
      status.className = "small text-warning mb-3";
    }
  }

  function reviewPayload() {
    const payload = { additional_fields: {} };
    state.container.querySelectorAll("[data-canonical-fields] [data-review-field]").forEach((input) => {
      const value = String(input.value || "").trim();
      payload[input.dataset.reviewField] = value || null;
    });
    state.container.querySelectorAll("[data-additional-fields] [data-review-field]").forEach((input) => {
      payload.additional_fields[input.dataset.reviewField] = String(input.value || "").trim();
    });
    return payload;
  }

  async function openReview(documentId) {
    const panel = state.container.querySelector("[data-review-panel]");
    panel.classList.remove("d-none");
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    state.container.querySelector("[data-review-title]").textContent = "Loading document review…";
    state.container.querySelector("[data-ocr-text]").textContent = "Loading OCR text…";
    revokePreview();

    try {
      state.reviewBundle = await api.request(documentPath(documentId, "/review"));
      const preview = await api.requestBlob(documentPath(documentId, "/preview"));
      state.previewUrl = URL.createObjectURL(preview.blob);
      const previewContainer = state.container.querySelector("[data-document-preview]");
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
      state.container.querySelector("[data-review-title]").textContent = "Review " + (state.reviewBundle.document.file_name || "document");
      state.container.querySelector("[data-ocr-text]").textContent = state.reviewBundle.ocr_result.extracted_text || "No OCR text was returned.";
      renderReviewFields();
    } catch (error) {
      setStatus(error.message || "Could not load the extraction review.", "danger");
    }
  }

  async function saveCorrections(event) {
    event.preventDefault();
    if (!state.reviewBundle) return;
    const button = state.container.querySelector("[data-save-review]");
    button.disabled = true;
    try {
      state.reviewBundle.extraction = await api.request(documentPath(state.reviewBundle.document.id, "/review"), {
        method: "PATCH",
        body: reviewPayload(),
      });
      renderReviewFields();
      setStatus("Corrections saved. Explicit approval is still required.", "success");
      await loadDocuments();
    } catch (error) {
      setStatus(error.message || "Could not save extraction corrections.", "danger");
    } finally {
      button.disabled = !state.canEdit;
    }
  }

  async function approveReview() {
    if (!state.reviewBundle) return;
    if (!window.confirm("Approve these extracted fields after comparing them with the original document?")) return;
    const button = state.container.querySelector("[data-approve-review]");
    button.disabled = true;
    try {
      state.reviewBundle.extraction = await api.request(documentPath(state.reviewBundle.document.id, "/review/approve"), { method: "POST" });
      renderReviewFields();
      setStatus("Extraction approved. The document is now counted as reviewed.", "success");
      await loadDocuments();
    } catch (error) {
      setStatus(error.message || "Could not approve this extraction.", "danger");
    } finally {
      button.disabled = !state.canEdit;
    }
  }

  async function rejectReview() {
    if (!state.reviewBundle) return;
    const reason = window.prompt("Enter the reason for rejecting this extraction:");
    if (!reason || !reason.trim()) return;
    const button = state.container.querySelector("[data-reject-review]");
    button.disabled = true;
    try {
      state.reviewBundle.extraction = await api.request(documentPath(state.reviewBundle.document.id, "/review/reject"), {
        method: "POST",
        body: { reason: reason.trim() },
      });
      renderReviewFields();
      setStatus("Extraction rejected. Upload a corrected document or resolve the issue before advancing.", "warning");
      await loadDocuments();
    } catch (error) {
      setStatus(error.message || "Could not reject this extraction.", "danger");
    } finally {
      button.disabled = !state.canEdit;
    }
  }

  function buildPanel() {
    const panel = make("section", "step-action-card onboarding-inline-document-panel");
    panel.appendChild(make("h3", "", "Upload and review customer documents"));
    panel.appendChild(make("p", "", "Upload identity and proof-of-address evidence here. FinPilot will run OCR and structured extraction; compare the extracted fields with the source document and approve each extraction before advancing."));
    panel.appendChild(make("div", "alert d-none", ""));
    panel.lastChild.dataset.documentAlert = "true";

    const counts = make("div", "step-count-grid mb-3");
    counts.dataset.documentCounts = "true";
    panel.appendChild(counts);
    const caseSummary = make("div", "small text-secondary mb-3", "Loading verification cases…");
    caseSummary.dataset.caseSummary = "true";
    panel.appendChild(caseSummary);

    const form = make("form", "step-form-grid onboarding-inline-upload-form");
    form.noValidate = true;
    const typeWrap = make("div", "");
    typeWrap.appendChild(make("label", "form-label", "Document type"));
    const select = make("select", "form-select");
    select.required = true;
    select.dataset.documentType = "true";
    typeWrap.appendChild(select);
    const fileWrap = make("div", "");
    fileWrap.appendChild(make("label", "form-label", "Document file"));
    const file = make("input", "form-control");
    file.type = "file";
    file.accept = "application/pdf,image/png,image/jpeg";
    file.required = true;
    file.dataset.documentFile = "true";
    fileWrap.append(file, make("small", "form-text", "Accepted formats: PDF, PNG and JPEG. The API also checks file size and content."));
    const action = make("div", "full-width d-flex justify-content-end");
    const upload = make("button", "btn btn-primary", "Upload and review document");
    upload.type = "submit";
    upload.dataset.uploadButton = "true";
    action.appendChild(upload);
    form.append(typeWrap, fileWrap, action);
    form.addEventListener("submit", uploadDocument);
    panel.appendChild(form);

    panel.appendChild(make("h4", "step-section-title mt-4 mb-2", "Uploaded documents"));
    const list = make("div", "onboarding-document-list");
    list.dataset.documentList = "true";
    panel.appendChild(list);

    const review = make("section", "content-card mt-4 d-none");
    review.dataset.reviewPanel = "true";
    const reviewHeader = make("div", "d-flex flex-wrap justify-content-between align-items-start gap-2 mb-3");
    const titleWrap = make("div", "");
    titleWrap.append(make("p", "eyebrow mb-1", "DOCUMENT EXTRACTION REVIEW"));
    const title = make("h4", "h5 mb-1", "Review extracted fields");
    title.dataset.reviewTitle = "true";
    titleWrap.appendChild(title);
    reviewHeader.appendChild(titleWrap);
    const close = make("button", "btn btn-sm btn-outline-secondary", "Close review");
    close.type = "button";
    close.addEventListener("click", () => {
      revokePreview();
      review.classList.add("d-none");
    });
    reviewHeader.appendChild(close);
    review.appendChild(reviewHeader);

    const reviewStatus = make("p", "small text-secondary mb-3", "Compare the preview and OCR text before approving.");
    reviewStatus.dataset.reviewStatus = "true";
    review.appendChild(reviewStatus);
    const row = make("div", "row g-3");
    const left = make("div", "col-12 col-xl-5");
    const preview = make("div", "onboarding-document-preview");
    preview.dataset.documentPreview = "true";
    preview.appendChild(make("div", "text-secondary small", "Document preview will appear here."));
    left.appendChild(preview);
    const details = document.createElement("details");
    details.className = "mt-3";
    details.appendChild(make("summary", "", "Recognized OCR text"));
    const ocr = make("pre", "onboarding-ocr-text", "No OCR text loaded.");
    ocr.dataset.ocrText = "true";
    details.appendChild(ocr);
    left.appendChild(details);

    const right = make("div", "col-12 col-xl-7");
    const warnings = make("div", "mb-3");
    warnings.dataset.reviewWarnings = "true";
    right.appendChild(warnings);
    const reviewForm = make("form", "row g-3");
    reviewForm.dataset.reviewForm = "true";
    reviewForm.addEventListener("submit", saveCorrections);
    reviewForm.appendChild(make("div", "col-12", ""));
    reviewForm.lastChild.appendChild(make("h5", "h6", "Identity fields"));
    const canonical = make("div", "row g-3");
    canonical.dataset.canonicalFields = "true";
    reviewForm.appendChild(canonical);
    const extraHeading = make("div", "col-12 mt-3");
    extraHeading.appendChild(make("h5", "h6", "Additional document fields"));
    reviewForm.appendChild(extraHeading);
    const additional = make("div", "row g-3");
    additional.dataset.additionalFields = "true";
    reviewForm.appendChild(additional);
    const reviewActions = make("div", "col-12 d-flex flex-wrap justify-content-end gap-2 mt-3");
    const reject = make("button", "btn btn-outline-danger", "Reject extraction");
    reject.type = "button";
    reject.dataset.rejectReview = "true";
    reject.addEventListener("click", rejectReview);
    const save = make("button", "btn btn-outline-primary", "Save corrections");
    save.type = "submit";
    save.dataset.saveReview = "true";
    const approve = make("button", "btn btn-primary", "Approve extraction");
    approve.type = "button";
    approve.dataset.approveReview = "true";
    approve.addEventListener("click", approveReview);
    reviewActions.append(reject, save, approve);
    reviewForm.appendChild(reviewActions);
    right.appendChild(reviewForm);
    row.append(left, right);
    review.appendChild(row);
    panel.appendChild(review);

    return panel;
  }

  async function mount(container, customerId) {
    if (!api || !customerId) return;
    state.customerId = customerId;
    state.container = buildPanel();
    state.advanceButton = document.getElementById("advance-step-button");
    state.acknowledgement = document.querySelector("#step-content .step-checklist input[type='checkbox']");
    const accessMessage = document.getElementById("step-access-message");
    const stepIsReadOnly = Boolean(accessMessage && !accessMessage.classList.contains("d-none"));
    state.canEdit = Boolean(
      state.advanceButton &&
      !state.advanceButton.classList.contains("d-none") &&
      !stepIsReadOnly
    );

    container.replaceWith(state.container);
    const typeSelect = state.container.querySelector("[data-document-type]");
    const fileInput = state.container.querySelector("[data-document-file]");
    const uploadButton = state.container.querySelector("[data-upload-button]");
    typeSelect.disabled = !state.canEdit;
    fileInput.disabled = !state.canEdit;
    uploadButton.disabled = !state.canEdit;
    if (!state.canEdit) {
      setStatus(
        "Document tools are read-only because this is not the active editable Document Upload step for your account. Check the step owner and workflow status.",
        "warning"
      );
    }

    if (state.acknowledgement) {
      state.acknowledgement.addEventListener("change", syncAdvanceState);
    }
    if (state.advanceButton) {
      state.advanceButton.addEventListener("click", function (event) {
        const ready = countDocuments("IDENTITY") > 0 && countDocuments("ADDRESS") > 0 && allExtractionsApproved();
        const confirmed = Boolean(state.acknowledgement && state.acknowledgement.checked);
        if (!ready || !confirmed) {
          event.preventDefault();
          event.stopImmediatePropagation();
          syncAdvanceState();
        }
      }, true);
    }

    try {
      await Promise.all([loadCases(), loadTypes()]);
      await loadDocuments();
      renderCaseSummary();
    } catch (error) {
      setStatus(error.message || "Could not load the document upload tools.", "danger");
    }
    window.addEventListener("beforeunload", revokePreview, { once: true });
  }

  function findAndMount() {
    const content = document.getElementById("step-content");
    if (!content) return;
    const link = content.querySelector('a[href*="/onboarding/documents"]');
    if (!link) {
      content.dataset.inlineDocumentsMounted = "false";
      return;
    }
    if (content.dataset.inlineDocumentsMounted === "true") return;
    const card = link.closest(".step-action-card");
    if (!card) return;
    content.dataset.inlineDocumentsMounted = "true";
    const parts = window.location.pathname.split("/").filter(Boolean);
    const customerId = parts.length >= 2 ? decodeURIComponent(parts[1]) : "";
    mount(card, customerId).catch((error) => {
      content.dataset.inlineDocumentsMounted = "false";
      console.error("Could not mount inline onboarding document panel:", error);
    });
  }

  function observeStepContent() {
    const content = document.getElementById("step-content");
    if (!content) return;
    const observer = new MutationObserver(findAndMount);
    observer.observe(content, { childList: true, subtree: true });
    findAndMount();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", observeStepContent, { once: true });
  } else {
    observeStepContent();
  }
})();
