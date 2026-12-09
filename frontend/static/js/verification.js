(() => {
  "use strict";

  const API_ROOT = "/api/v1";
  const state = {
    user: null,
    token: null,
    customer: null,
    cases: [],
    selectedCase: null,
    reviewers: [],
    canManage: false,
    isReviewer: false,
    queue: [],
  };

  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);

  function isToken(value) {
    return typeof value === "string" && value.trim().length >= 24;
  }

  function collectTokens(value, path, results, depth = 0) {
    if (depth > 5 || value == null) return;
    if (typeof value === "string") {
      const trimmed = value.trim();
      try {
        const parsed = JSON.parse(trimmed);
        if (parsed && typeof parsed === "object") {
          collectTokens(parsed, path, results, depth + 1);
          return;
        }
      } catch (_) { /* A regular token is not JSON. */ }
      const pathLower = path.toLowerCase();
      if (isToken(trimmed) && !pathLower.includes("refresh") && !pathLower.includes("id_token")) {
        const score = (pathLower.includes("access") ? 20 : 0)
          + (pathLower.includes("token") ? 5 : 0)
          + (trimmed.split(".").length === 3 ? 2 : 0);
        results.push({ token: trimmed, score });
      }
      return;
    }
    if (Array.isArray(value)) {
      value.forEach((item, index) => collectTokens(item, `${path}[${index}]`, results, depth + 1));
      return;
    }
    if (typeof value === "object") {
      Object.entries(value).forEach(([key, nested]) => {
        if (/refresh/i.test(key)) return;
        collectTokens(nested, `${path}.${key}`, results, depth + 1);
      });
    }
  }

  function findAccessToken() {
    const candidates = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const key = sessionStorage.key(i) || "";
      if (/refresh/i.test(key)) continue;
      const raw = sessionStorage.getItem(key);
      if (!raw) continue;
      collectTokens(raw, key, candidates);
    }
    candidates.sort((a, b) => b.score - a.score);
    return candidates[0]?.token ?? null;
  }

  function responseMessage(payload, fallback) {
    if (payload && typeof payload.message === "string" && payload.message.trim()) return payload.message;
    if (Array.isArray(payload?.detail)) {
      const messages = payload.detail.map((item) => item?.msg || item?.message).filter(Boolean);
      if (messages.length) return messages.join("; ");
    }
    if (Array.isArray(payload?.errors)) {
      const messages = payload.errors.map((item) => item?.message || item?.msg).filter(Boolean);
      if (messages.length) return messages.join("; ");
    }
    if (typeof payload?.detail === "string") return payload.detail;
    return fallback;
  }

  async function apiRequest(path, options = {}) {
    const token = state.token || findAccessToken();
    if (!token) throw new Error("Your login session was not found in this browser tab. Sign in again and reopen Verification.");

    const headers = new Headers(options.headers || {});
    headers.set("Accept", "application/json");
    headers.set("Authorization", `Bearer ${token}`);
    if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }

    let response;
    try {
      response = await fetch(path.startsWith("/") ? path : `${API_ROOT}${path}`, {
        ...options,
        headers,
        credentials: "same-origin",
      });
    } catch (_) {
      throw new Error("FinPilot could not reach the API. Check that the backend is running and try again.");
    }

    let payload = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      payload = await response.json().catch(() => null);
    }
    if (!response.ok || payload?.success === false) {
      const message = responseMessage(payload, `Request failed (${response.status}).`);
      if (response.status === 401) {
        throw new Error(`${message} Your session may have expired; sign in again.`);
      }
      if (response.status === 403) {
        throw new Error(`${message} Your account does not have permission for this action.`);
      }
      throw new Error(message);
    }
    return payload?.data ?? null;
  }

  function showAlert(message, kind = "danger") {
    const alert = $("#page-alert");
    alert.className = `alert alert-${kind}`;
    alert.textContent = message;
    alert.classList.remove("d-none");
  }

  function clearAlert() {
    const alert = $("#page-alert");
    alert.className = "alert d-none";
    alert.textContent = "";
  }

  function setBusy(button, busy, busyText = "Working…") {
    if (!button) return;
    if (busy) {
      button.dataset.originalText = button.textContent;
      button.disabled = true;
      button.textContent = busyText;
    } else {
      button.disabled = false;
      if (button.dataset.originalText) button.textContent = button.dataset.originalText;
    }
  }

  function fullName(person) {
    return [person?.first_name, person?.middle_name, person?.last_name].filter(Boolean).join(" ") || "Unknown customer";
  }

  function formatDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
  }

  function shortId(value) {
    const id = String(value || "");
    return id ? `${id.slice(0, 8)}…${id.slice(-4)}` : "—";
  }

  function statusClass(status) {
    const normalized = String(status || "").toLowerCase().replaceAll("_", "-");
    if (normalized === "pending") return "vfy-status-pending";
    if (normalized === "under-review") return "vfy-status-under-review";
    if (normalized === "approved") return "vfy-status-approved";
    if (normalized === "rejected") return "vfy-status-rejected";
    return "vfy-status-default";
  }

  function statusBadge(status) {
    const label = String(status || "UNKNOWN").replaceAll("_", " ");
    return `<span class="vfy-status ${statusClass(status)}">${escapeHtml(label)}</span>`;
  }

  function setUserChip(user) {
    const name = [user.first_name, user.last_name].filter(Boolean).join(" ") || user.email || "FinPilot user";
    $("#current-user-name").textContent = name;
    $("#current-user-role").textContent = user.role || "Authenticated user";
    $("#current-user-avatar").textContent = name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
  }

  function updateStats(cases) {
    const pending = cases.filter((item) => item.status === "PENDING").length;
    const underReview = cases.filter((item) => item.status === "UNDER_REVIEW").length;
    const completed = cases.filter((item) => ["APPROVED", "REJECTED"].includes(item.status)).length;
    $("#stat-my-queue").textContent = String(cases.length);
    $("#stat-pending").textContent = String(pending);
    $("#stat-under-review").textContent = String(underReview);
    $("#stat-completed").textContent = String(completed);
  }

  function renderQueue(cases) {
    const body = $("#queue-rows");
    if (!cases.length) {
      body.innerHTML = '<tr><td colspan="6" class="vfy-empty">There are no assigned verification cases in this queue.</td></tr>';
      return;
    }
    body.innerHTML = cases.map((item) => `
      <tr>
        <td><span class="vfy-id" title="${escapeHtml(item.verification_case_id)}">${escapeHtml(shortId(item.verification_case_id))}</span></td>
        <td><span class="vfy-id" title="${escapeHtml(item.customer_id)}">${escapeHtml(shortId(item.customer_id))}</span></td>
        <td>${escapeHtml(item.verification_type)}</td>
        <td>${statusBadge(item.status)}</td>
        <td><span class="vfy-id" title="${escapeHtml(item.assigned_to)}">${escapeHtml(shortId(item.assigned_to))}</span></td>
        <td><button class="btn btn-sm btn-outline-primary" type="button" data-open-queue-case="${escapeHtml(item.customer_id)}" data-case-id="${escapeHtml(item.verification_case_id)}">Open</button></td>
      </tr>`).join("");
    $$('[data-open-queue-case]').forEach((button) => {
      button.addEventListener("click", async () => {
        activateTab("customer");
        await selectCustomerById(button.dataset.openQueueCase);
        const row = state.cases.find((item) => item.id === button.dataset.caseId);
        if (row) await openCase(row);
      });
    });
  }

  async function loadQueue() {
    const button = $("#refresh-queue");
    setBusy(button, true, "Refreshing…");
    try {
      const endpoint = state.canManage
        ? `${API_ROOT}/verification-cases/assigned`
        : `${API_ROOT}/verification-cases/assigned-to-me`;
      const payload = await apiRequest(endpoint);
      state.queue = Array.isArray(payload?.cases) ? payload.cases : [];
      renderQueue(state.queue);
      updateStats(state.queue);
      $("#queue-title").textContent = state.canManage ? "Team assignment queue" : "Assigned to me";
      $("#queue-description").textContent = state.canManage
        ? "Cases that currently have a reviewer assigned in your tenant."
        : "Cases assigned to your reviewer account.";
      $("#queue-foot").textContent = `${payload?.total ?? state.queue.length} assigned case(s). Unassigned cases are not included in this queue.`;
    } catch (error) {
      $("#queue-rows").innerHTML = `<tr><td colspan="6" class="vfy-empty">${escapeHtml(error.message)}</td></tr>`;
      showAlert(error.message);
    } finally {
      setBusy(button, false);
    }
  }

  async function searchCustomers(query) {
    const params = new URLSearchParams({ page: "1", page_size: "12" });
    if (query.includes("@")) params.set("email", query);
    else if (/^[+\d\s().-]+$/.test(query) && /\d/.test(query)) params.set("phone_number", query);
    else params.set("name", query);
    const data = await apiRequest(`${API_ROOT}/customers?${params.toString()}`);
    return Array.isArray(data?.customers) ? data.customers : [];
  }

  function renderCustomerSearchResults(customers) {
    const target = $("#customer-search-results");
    if (!customers.length) {
      target.innerHTML = '<div class="vfy-help-text">No matching customers were found.</div>';
      return;
    }
    target.innerHTML = customers.map((customer) => `
      <div class="vfy-customer-result">
        <div><strong>${escapeHtml(fullName(customer))}</strong><small>${escapeHtml(customer.email || customer.phone_number || "No contact details")} · ${escapeHtml(customer.status || "")}</small></div>
        <button class="btn btn-sm btn-outline-primary" type="button" data-select-customer="${escapeHtml(customer.id)}">Select</button>
      </div>`).join("");
    $$('[data-select-customer]').forEach((button) => button.addEventListener("click", async () => {
      const selected = customers.find((item) => item.id === button.dataset.selectCustomer);
      if (selected) await selectCustomer(selected);
    }));
  }

  async function selectCustomer(customer) {
    state.customer = customer;
    state.selectedCase = null;
    $("#selected-customer").classList.remove("d-none");
    $("#customer-case-workspace").classList.remove("d-none");
    $("#selected-customer-name").textContent = fullName(customer);
    $("#selected-customer-meta").textContent = `${customer.email || "No email"} · ${customer.phone_number || "No phone"} · ${customer.status || ""}`;
    $("#customer-search-results").innerHTML = "";
    $("#customer-search").value = "";
    await loadCustomerCases();
  }

  async function selectCustomerById(customerId) {
    try {
      const customer = await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(customerId)}`);
      await selectCustomer(customer);
    } catch (error) {
      showAlert(error.message);
    }
  }

  async function loadCustomerCases() {
    if (!state.customer?.id) return;
    const body = $("#customer-case-rows");
    body.innerHTML = '<tr><td colspan="6" class="vfy-empty">Loading cases…</td></tr>';
    try {
      const cases = await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification-cases`);
      state.cases = Array.isArray(cases) ? cases : [];
      if (!state.cases.length) {
        body.innerHTML = '<tr><td colspan="6" class="vfy-empty">No verification cases exist for this customer yet.</td></tr>';
        return;
      }
      body.innerHTML = state.cases.map((item) => `
        <tr>
          <td><span class="vfy-id" title="${escapeHtml(item.id)}">${escapeHtml(shortId(item.id))}</span></td>
          <td>${escapeHtml(item.verification_type)}</td>
          <td>${statusBadge(item.status)}</td>
          <td><span class="vfy-id" title="${escapeHtml(item.assigned_to || "")}">${escapeHtml(shortId(item.assigned_to))}</span></td>
          <td>${escapeHtml(formatDate(item.created_at))}</td>
          <td><button class="btn btn-sm btn-outline-primary" type="button" data-open-case="${escapeHtml(item.id)}">Details</button></td>
        </tr>`).join("");
      $$('[data-open-case]').forEach((button) => button.addEventListener("click", () => {
        const item = state.cases.find((candidate) => candidate.id === button.dataset.openCase);
        if (item) openCase(item);
      }));
    } catch (error) {
      body.innerHTML = `<tr><td colspan="6" class="vfy-empty">${escapeHtml(error.message)}</td></tr>`;
    }
  }

  function setCaseMessage(message, kind = "muted") {
    const node = $("#case-action-message");
    node.className = `small mt-3 text-${kind}`;
    node.textContent = message;
  }

  async function loadReviewers() {
    if (state.user?.role !== "Administrator") {
      $("#reviewer-select").classList.add("d-none");
      $("#reviewer-manual-wrap").classList.remove("d-none");
      $("#reviewer-help").textContent = "Enter the UUID of an active Reviewer in this tenant. The API verifies their role and active status.";
      return;
    }
    try {
      const data = await apiRequest(`${API_ROOT}/users?page=1&page_size=100`);
      state.reviewers = (data?.users || []).filter((user) => user.role === "Reviewer" && user.status === "active" && !user.is_deleted);
      const select = $("#reviewer-select");
      select.innerHTML = '<option value="">Choose an active reviewer</option>' + state.reviewers.map((user) =>
        `<option value="${escapeHtml(user.id)}">${escapeHtml(`${user.first_name} ${user.last_name}`.trim())} · ${escapeHtml(user.email)}</option>`
      ).join("");
      select.classList.remove("d-none");
      $("#reviewer-manual-wrap").classList.add("d-none");
      if (!state.reviewers.length) $("#reviewer-help").textContent = "No active reviewer accounts were returned for this tenant.";
    } catch (error) {
      // The user list endpoint is restricted to administrators and organization administrators.
      // Compliance officers can still assign through the supported assignment API using a reviewer UUID.
      $("#reviewer-select").classList.add("d-none");
      $("#reviewer-manual-wrap").classList.remove("d-none");
      $("#reviewer-help").textContent = "Reviewer directory is not available to this role. Enter an active Reviewer UUID; the API validates it.";
    }
  }

  async function openCase(item) {
    state.selectedCase = item;
    $("#case-detail").classList.remove("d-none");
    $("#detail-case-title").textContent = `${item.verification_type} verification`;
    $("#detail-case-subtitle").textContent = `Case ${item.id}`;
    $("#detail-case-summary").innerHTML = [
      ["Status", item.status], ["Case ID", item.id], ["Assigned reviewer", item.assigned_to || "Unassigned"], ["Created", formatDate(item.created_at)],
    ].map(([label, value]) => `<div class="vfy-detail-item"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("");

    const managerPanel = $("#manager-actions");
    managerPanel.classList.toggle("d-none", !state.canManage);
    $("#reviewer-actions").classList.toggle("d-none", !state.isReviewer);
    $("#move-to-pending").classList.toggle("d-none", !(state.canManage && item.status === "NOT_STARTED"));
    $("#assignment-history").classList.add("d-none");
    $("#assignment-history").innerHTML = "";

    if (state.canManage) await loadReviewers();

    const isAssignedReviewer = state.isReviewer && item.assigned_to === state.user.id;
    const canStart = isAssignedReviewer && item.status === "PENDING";
    const canDecide = isAssignedReviewer && item.status === "UNDER_REVIEW";
    $("#start-review").classList.toggle("d-none", !canStart);
    $("#submit-review-form").classList.toggle("d-none", !canDecide);
    $("#reviewer-action-guidance").textContent = !isAssignedReviewer
      ? "Only the reviewer assigned to this case can start or submit its review."
      : item.status === "PENDING"
        ? "Start the review before recording a decision."
        : item.status === "UNDER_REVIEW"
          ? "Record one decision after assessing the available evidence."
          : "This case is not currently awaiting a reviewer action.";
  }

  async function submitCreateCase(initiate) {
    if (!state.customer?.id) return showAlert("Select a customer first.");
    const type = $("#verification-type").value;
    const endpoint = initiate
      ? `${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification`
      : `${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification-cases`;
    const button = initiate ? $("#create-case-form button[type='submit']") : $("#create-draft-case");
    setBusy(button, true, initiate ? "Initiating…" : "Creating…");
    clearAlert();
    try {
      const created = await apiRequest(endpoint, { method: "POST", body: JSON.stringify({ verification_type: type }) });
      showAlert(initiate ? "Verification initiated and created as PENDING." : "Draft verification case created as NOT_STARTED.", "success");
      await loadCustomerCases();
      const matching = state.cases.find((item) => item.id === created?.id);
      if (matching) await openCase(matching);
    } catch (error) {
      showAlert(error.message);
    } finally {
      setBusy(button, false);
    }
  }

  async function assignSelectedCase() {
    const item = state.selectedCase;
    if (!item || !state.customer) return;
    const reviewerId = state.user.role === "Administrator" ? $("#reviewer-select").value : $("#reviewer-id-manual").value.trim();
    if (!reviewerId) return setCaseMessage("Select or enter a reviewer before assigning.", "danger");
    const button = $("#assign-case");
    setBusy(button, true, "Assigning…");
    try {
      await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification-cases/${encodeURIComponent(item.id)}/assignment`, {
        method: "PATCH", body: JSON.stringify({ assigned_to: reviewerId }),
      });
      await loadCustomerCases();
      const refreshed = state.cases.find((candidate) => candidate.id === item.id);
      if (refreshed) await openCase(refreshed);
      setCaseMessage("Case assigned successfully. The reviewer will receive an in-app notification.", "success");
      await loadQueue();
    } catch (error) {
      setCaseMessage(error.message, "danger");
    } finally {
      setBusy(button, false);
    }
  }

  async function moveDraftToPending() {
    const item = state.selectedCase;
    if (!item || !state.customer) return;
    const button = $("#move-to-pending");
    setBusy(button, true, "Updating…");
    try {
      await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification-cases/${encodeURIComponent(item.id)}/status`, {
        method: "PATCH", body: JSON.stringify({ status: "PENDING" }),
      });
      await loadCustomerCases();
      const refreshed = state.cases.find((candidate) => candidate.id === item.id);
      if (refreshed) await openCase(refreshed);
      setCaseMessage("The draft is now pending and can be assigned to a reviewer.", "success");
    } catch (error) {
      setCaseMessage(error.message, "danger");
    } finally {
      setBusy(button, false);
    }
  }

  async function showAssignmentHistory() {
    const item = state.selectedCase;
    if (!item || !state.customer) return;
    const target = $("#assignment-history");
    target.classList.remove("d-none");
    target.textContent = "Loading assignment history…";
    try {
      const history = await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification-cases/${encodeURIComponent(item.id)}/assignment-history`);
      if (!Array.isArray(history) || !history.length) {
        target.textContent = "No assignment history is recorded for this case.";
        return;
      }
      target.innerHTML = history.map((entry) => `
        <div class="vfy-history-row"><span><strong>${escapeHtml(shortId(entry.assigned_to))}</strong> assigned by ${escapeHtml(shortId(entry.assigned_by))}${entry.previous_reviewer ? ` · previous: ${escapeHtml(shortId(entry.previous_reviewer))}` : ""}</span><time>${escapeHtml(formatDate(entry.assigned_at))}</time></div>`).join("");
    } catch (error) {
      target.textContent = error.message;
    }
  }

  async function startReview() {
    const item = state.selectedCase;
    if (!item || !state.customer) return;
    const button = $("#start-review");
    setBusy(button, true, "Starting…");
    try {
      await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification-cases/${encodeURIComponent(item.id)}/reviews/start`, { method: "POST" });
      await loadCustomerCases();
      const refreshed = state.cases.find((candidate) => candidate.id === item.id);
      if (refreshed) await openCase(refreshed);
      setCaseMessage("Review started. You can now submit a decision.", "success");
    } catch (error) {
      setCaseMessage(error.message, "danger");
    } finally {
      setBusy(button, false);
    }
  }

  async function submitReview(event) {
    event.preventDefault();
    const item = state.selectedCase;
    if (!item || !state.customer) return;
    const button = $("#submit-review-form button[type='submit']");
    const decision = $("#review-decision").value;
    const notes = $("#review-notes").value.trim();
    setBusy(button, true, "Submitting…");
    try {
      await apiRequest(`${API_ROOT}/customers/${encodeURIComponent(state.customer.id)}/verification-cases/${encodeURIComponent(item.id)}/reviews`, {
        method: "POST", body: JSON.stringify({ decision, notes: notes || null }),
      });
      $("#review-notes").value = "";
      await loadCustomerCases();
      const refreshed = state.cases.find((candidate) => candidate.id === item.id);
      if (refreshed) await openCase(refreshed);
      setCaseMessage(`Review decision recorded: ${decision.replaceAll("_", " ")}. The case status has been updated by the backend.`, "success");
      await loadQueue();
    } catch (error) {
      setCaseMessage(error.message, "danger");
    } finally {
      setBusy(button, false);
    }
  }

  function activateTab(name) {
    const isQueue = name === "queue";
    $("#queue-panel").classList.toggle("d-none", !isQueue);
    $("#customer-panel").classList.toggle("d-none", isQueue);
    $$(".vfy-tab").forEach((tab) => {
      const selected = tab.dataset.tab === name;
      tab.classList.toggle("active", selected);
      tab.setAttribute("aria-selected", String(selected));
    });
  }

  function wireEvents() {
    $$(".vfy-tab").forEach((tab) => tab.addEventListener("click", () => activateTab(tab.dataset.tab)));
    $("#refresh-queue").addEventListener("click", loadQueue);
    $("#refresh-cases").addEventListener("click", loadCustomerCases);
    $("#create-draft-case").addEventListener("click", () => submitCreateCase(false));
    $("#create-case-form").addEventListener("submit", (event) => { event.preventDefault(); submitCreateCase(true); });
    $("#assign-case").addEventListener("click", assignSelectedCase);
    $("#move-to-pending").addEventListener("click", moveDraftToPending);
    $("#show-assignment-history").addEventListener("click", showAssignmentHistory);
    $("#start-review").addEventListener("click", startReview);
    $("#submit-review-form").addEventListener("submit", submitReview);
    $("#clear-customer").addEventListener("click", () => {
      state.customer = null;
      state.cases = [];
      state.selectedCase = null;
      $("#selected-customer").classList.add("d-none");
      $("#customer-case-workspace").classList.add("d-none");
      $("#customer-search").focus();
    });
    $("#close-case-detail").addEventListener("click", () => $("#case-detail").classList.add("d-none"));
    $("#customer-search-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const query = $("#customer-search").value.trim();
      if (query.length < 2) return showAlert("Enter at least two characters to search for a customer.", "warning");
      clearAlert();
      $("#customer-search-results").textContent = "Searching…";
      try {
        const customers = await searchCustomers(query);
        renderCustomerSearchResults(customers);
      } catch (error) {
        $("#customer-search-results").textContent = error.message;
      }
    });
  }

  async function initialize() {
    wireEvents();
    state.token = findAccessToken();
    if (!state.token) {
      showAlert("Your login session was not found in this browser tab. Please sign in, then open Verification from the workspace.", "warning");
      $("#queue-rows").innerHTML = '<tr><td colspan="6" class="vfy-empty">Sign in to view verification work.</td></tr>';
      return;
    }
    try {
      state.user = await apiRequest(`${API_ROOT}/me`);
      setUserChip(state.user);
      state.canManage = ["Administrator", "Compliance Officer"].includes(state.user.role);
      state.isReviewer = state.user.role === "Reviewer";
      $("#customer-search-block").classList.toggle("d-none", !state.canManage);
      $("#create-case-card").classList.toggle("d-none", !state.canManage);
      if (!state.canManage && !state.isReviewer) {
        showAlert("Your account can access the workspace, but the verification APIs do not grant it queue, assignment or review permissions.", "warning");
      }
      await loadQueue();
      const customerId = new URLSearchParams(window.location.search).get("customer_id");
      if (customerId) {
        activateTab("customer");
        await selectCustomerById(customerId);
      }
    } catch (error) {
      showAlert(error.message);
      $("#queue-rows").innerHTML = `<tr><td colspan="6" class="vfy-empty">${escapeHtml(error.message)}</td></tr>`;
    }
  }

  document.addEventListener("DOMContentLoaded", initialize);
})();
