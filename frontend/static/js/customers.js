(function () {
  "use strict";

  const api = window.FinPilotApi;
  const auth = window.FinPilotAuth;
  const roleAdministrator = "ADMINISTRATOR";
  const pageSize = 10;

  const state = {
    page: 1,
    totalPages: 0,
    filters: {},
  };

  const byId = function (id) {
    return document.getElementById(id);
  };

  function setText(id, value) {
    const element = byId(id);
    if (element) {
      element.textContent =
        value === null || value === undefined || value === "" ? "—" : String(value);
    }
  }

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

  function normalizeRole(value) {
    if (value && typeof value === "object") {
      value =
        typeof value.value === "string"
          ? value.value
          : typeof value.name === "string"
            ? value.name
            : "";
    }
    return String(value || "")
      .replace(/[^a-z0-9]/gi, "")
      .toUpperCase();
  }

  function canCreateCustomer(user) {
    const role = normalizeRole(user && user.role);
    return role === roleAdministrator || role === "CUSTOMERONBOARDINGOFFICER";
  }

  function canManageCustomer(user) {
    return normalizeRole(user && user.role) === roleAdministrator;
  }

  function showUser(user) {
    const name =
      [user.first_name, user.last_name].filter(Boolean).join(" ").trim() ||
      user.email ||
      "FinPilot user";
    setText("user-name", name);
    setText("user-role", String(user.role || "").replace(/_/g, " "));
    setText("user-avatar", (name.charAt(0) || "F").toUpperCase());
  }

  async function requireUser() {
    if (!auth || !auth.hasSession()) {
      window.location.replace("/");
      return null;
    }
    try {
      const user = await auth.getCurrentUser();
      showUser(user);
      return user;
    } catch (_error) {
      api.session.clear();
      window.location.replace("/");
      return null;
    }
  }

  function formatDate(value, includeTime) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    const options = includeTime
      ? { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }
      : { year: "numeric", month: "short", day: "numeric" };
    return new Intl.DateTimeFormat(undefined, options).format(date);
  }

  function labelStatus(value) {
    return String(value || "unknown")
      .replace(/_/g, " ")
      .replace(/\b\w/g, function (character) {
        return character.toUpperCase();
      });
  }

  function createElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  }

  function statusBadge(status) {
    const value = String(status || "").toLowerCase();
    return createElement(
      "span",
      "customer-status customer-status-" + value,
      labelStatus(value)
    );
  }

  async function signOut() {
    const button = byId("logout-button");
    if (button) button.disabled = true;
    if (auth) await auth.logout();
    window.location.replace("/");
  }

  function initializeCommon() {
    const logout = byId("logout-button");
    if (logout) logout.addEventListener("click", signOut);
    window.addEventListener("finpilot:session-expired", function () {
      window.location.replace("/");
    });
  }

  function setLoading(loading) {
    const button = byId("search-button");
    if (button) {
      button.disabled = loading;
      button.textContent = loading ? "Searching…" : "Search";
    }
    const loadingNode = byId("customer-loading");
    if (loadingNode) loadingNode.classList.toggle("d-none", !loading);
  }

  function appendCell(row, value, className) {
    const cell = createElement("td", className || "", value);
    row.appendChild(cell);
    return cell;
  }

  function customerProfileUrl(customerId) {
    return "/customers/" + encodeURIComponent(customerId);
  }

  function renderCustomers(customers) {
    const body = byId("customer-table-body");
    body.replaceChildren();
    customers.forEach(function (customer) {
      const row = document.createElement("tr");

      const nameCell = document.createElement("td");
      const fullName = [customer.first_name, customer.middle_name, customer.last_name]
        .filter(Boolean)
        .join(" ");
      const nameLink = createElement("a", "customer-name-link", fullName);
      nameLink.href = customerProfileUrl(customer.id);
      nameLink.setAttribute("aria-label", "Open profile for " + fullName);
      nameCell.appendChild(nameLink);
      const id = createElement(
        "span",
        "customer-secondary",
        "ID: " + String(customer.id).slice(0, 8) + "…"
      );
      id.title = String(customer.id);
      nameCell.appendChild(id);
      row.appendChild(nameCell);

      const contactCell = document.createElement("td");
      const email = createElement("div", "", customer.email || "No email");
      const phone = createElement(
        "span",
        "customer-secondary",
        customer.phone_number || "No phone number"
      );
      contactCell.append(email, phone);
      row.appendChild(contactCell);

      const statusCell = document.createElement("td");
      statusCell.appendChild(statusBadge(customer.status));
      row.appendChild(statusCell);

      appendCell(row, formatDate(customer.created_at, false));

      const actionCell = createElement("td", "text-end");
      const profileButton = createElement(
        "a",
        "btn btn-sm btn-outline-primary",
        "Open profile"
      );
      profileButton.href = customerProfileUrl(customer.id);
      profileButton.setAttribute("aria-label", "Open profile for " + fullName);
      actionCell.appendChild(profileButton);
      row.appendChild(actionCell);

      body.appendChild(row);
    });
  }

  function updatePagination(result) {
    const total = Number(result.total || 0);
    const currentPage = Number(result.page || state.page);
    const totalPages = Number(result.total_pages || 0);
    state.page = currentPage;
    state.totalPages = totalPages;
    const start = total === 0 ? 0 : (currentPage - 1) * pageSize + 1;
    const end = Math.min(currentPage * pageSize, total);
    setText(
      "customer-pagination-copy",
      "Showing " + start + "–" + end + " of " + total + " customers"
    );
    setText(
      "page-indicator",
      "Page " + currentPage + (totalPages ? " of " + totalPages : "")
    );
    setText("customer-total-chip", total + " total");
    byId("previous-page").disabled = currentPage <= 1;
    byId("next-page").disabled = totalPages === 0 || currentPage >= totalPages;
  }

  function buildCustomerQuery() {
    const params = new URLSearchParams();
    params.set("page", String(state.page));
    params.set("page_size", String(pageSize));
    params.set("sort_by", "created_at");
    params.set("sort_order", "desc");
    Object.entries(state.filters).forEach(function (entry) {
      if (entry[1]) params.set(entry[0], entry[1]);
    });
    return params.toString();
  }

  async function loadCustomers() {
    hideAlert("customer-alert");
    setLoading(true);
    byId("customer-table-wrap").classList.add("d-none");
    byId("customer-empty").classList.add("d-none");
    try {
      const result = await api.request("/api/v1/customers?" + buildCustomerQuery());
      const customers = Array.isArray(result && result.customers) ? result.customers : [];
      renderCustomers(customers);
      updatePagination(result || {});
      byId("customer-table-wrap").classList.toggle("d-none", customers.length === 0);
      byId("customer-empty").classList.toggle("d-none", customers.length !== 0);
    } catch (error) {
      const message =
        error && error.status === 403
          ? "Your role does not have permission to search the customer directory. Administrators, Compliance Officers, and Customer Onboarding Officers can use this page."
          : error.message || "Could not load customers.";
      showAlert("customer-alert", message, "danger");
      setText("customer-total-chip", "Unavailable");
    } finally {
      setLoading(false);
    }
  }

  async function initializeList(user) {
    const addButton = byId("add-customer-button");
    if (addButton && !canCreateCustomer(user)) addButton.classList.add("d-none");
    byId("customer-search-form").addEventListener("submit", function (event) {
      event.preventDefault();
      state.page = 1;
      state.filters = {
        name: byId("filter-name").value.trim(),
        email: byId("filter-email").value.trim(),
        phone_number: byId("filter-phone").value.trim(),
        status: byId("filter-status").value,
      };
      loadCustomers();
    });
    byId("clear-search-button").addEventListener("click", function () {
      byId("customer-search-form").reset();
      state.filters = {};
      state.page = 1;
      loadCustomers();
    });
    byId("previous-page").addEventListener("click", function () {
      if (state.page > 1) {
        state.page -= 1;
        loadCustomers();
      }
    });
    byId("next-page").addEventListener("click", function () {
      if (state.page < state.totalPages) {
        state.page += 1;
        loadCustomers();
      }
    });
    await loadCustomers();
  }

  function valueOrNull(value) {
    const trimmed = String(value || "").trim();
    return trimmed ? trimmed : null;
  }

  async function initializeCreate(user) {
    if (!canCreateCustomer(user)) {
      showAlert(
        "customer-form-alert",
        "Only Administrators and Customer Onboarding Officers can create customer records. Return to the customer directory.",
        "warning"
      );
      const submit = byId("create-customer-submit");
      if (submit) submit.disabled = true;
      return;
    }
    const form = byId("customer-create-form");
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      hideAlert("customer-form-alert");
      if (!form.reportValidity()) return;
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
      const submit = byId("create-customer-submit");
      submit.disabled = true;
      submit.textContent = "Creating…";
      try {
        const customer = await api.request("/api/v1/customers", {
          method: "POST",
          body: payload,
        });
        if (!customer || !customer.id) {
          throw new Error("The API response did not include the new customer ID.");
        }
        window.location.assign(customerProfileUrl(customer.id));
      } catch (error) {
        showAlert(
          "customer-form-alert",
          error.message || "Could not create the customer.",
          "danger"
        );
      } finally {
        submit.disabled = false;
        submit.textContent = "Create customer";
      }
    });
  }

  function setDetailValue(id, value) {
    setText(id, value === null || value === undefined || value === "" ? "—" : value);
  }

  function customerStatusValue(customer) {
    const status = customer && customer.status;
    if (status && typeof status === "object") {
      return String(status.value || status.name || "").toUpperCase();
    }
    return String(status || "").toUpperCase();
  }

  function renderCustomerActions(user, customer) {
    const container = byId("customer-detail-actions");
    if (!container) return;
    container.replaceChildren();
    if (!canManageCustomer(user)) return;

    const status = customerStatusValue(customer);

    if (status !== "ARCHIVED") {
      const archiveButton = createElement(
        "button",
        "btn btn-outline-warning",
        "Archive customer"
      );
      archiveButton.type = "button";
      archiveButton.addEventListener("click", function () {
        archiveCustomer(customer, archiveButton);
      });
      container.appendChild(archiveButton);
    }

    if (status === "NEW") {
      const deleteButton = createElement(
        "button",
        "btn btn-outline-danger",
        "Delete customer"
      );
      deleteButton.type = "button";
      deleteButton.addEventListener("click", function () {
        deleteCustomer(customer, deleteButton);
      });
      container.appendChild(deleteButton);
    }
  }

  async function archiveCustomer(customer, button) {
    if (
      !window.confirm(
        "Archive this customer? The profile will be hidden from the default customer list, but its records remain available for audit."
      )
    ) {
      return;
    }
    hideAlert("customer-detail-alert");
    if (button) button.disabled = true;
    try {
      await api.request(
        "/api/v1/customers/" + encodeURIComponent(customer.id) + "/archive",
        { method: "POST", body: {} }
      );
      window.location.reload();
    } catch (error) {
      showAlert(
        "customer-detail-alert",
        error.message || "Could not archive this customer.",
        "danger"
      );
      if (button) button.disabled = false;
    }
  }

  async function deleteCustomer(customer, button) {
    if (
      !window.confirm(
        "Delete this customer permanently? This is only allowed when the customer has no onboarding, verification, document, compliance, risk, or audit records."
      )
    ) {
      return;
    }
    hideAlert("customer-detail-alert");
    if (button) button.disabled = true;
    try {
      await api.request("/api/v1/customers/" + encodeURIComponent(customer.id), {
        method: "DELETE",
      });
      window.location.assign("/customers");
    } catch (error) {
      showAlert(
        "customer-detail-alert",
        error.message || "Could not delete this customer.",
        "danger"
      );
      if (button) button.disabled = false;
    }
  }

  async function initializeDetail(user) {
    const parts = window.location.pathname.split("/").filter(Boolean);
    const customerId =
      parts.length >= 2 ? decodeURIComponent(parts[parts.length - 1]) : "";
    if (!customerId) {
      showAlert(
        "customer-detail-alert",
        "A customer ID was not supplied in the page URL.",
        "danger"
      );
      byId("customer-detail-loading").classList.add("d-none");
      return;
    }
    try {
      const customer = await api.request(
        "/api/v1/customers/" + encodeURIComponent(customerId)
      );
      const fullName = [customer.first_name, customer.middle_name, customer.last_name]
        .filter(Boolean)
        .join(" ");
      setText("customer-detail-title", fullName);
      setText("customer-detail-subtitle", "Customer profile and record information");
      setText("customer-full-name", fullName);
      setText("customer-record-id", "Customer ID: " + customer.id);
      const status = statusBadge(customer.status);
      byId("customer-detail-status").replaceWith(status);
      status.id = "customer-detail-status";
      setDetailValue("detail-email", customer.email);
      setDetailValue("detail-phone", customer.phone_number);
      setDetailValue(
        "detail-date-of-birth",
        customer.date_of_birth ? formatDate(customer.date_of_birth, false) : null
      );
      setDetailValue("detail-nationality", customer.nationality);
      setDetailValue("detail-country", customer.country_of_residence);
      setDetailValue("detail-created", formatDate(customer.created_at, true));
      setDetailValue("detail-updated", formatDate(customer.updated_at, true));
      byId("customer-detail-loading").classList.add("d-none");
      byId("customer-detail-content").classList.remove("d-none");
      renderCustomerActions(user, customer);
    } catch (error) {
      const message =
        error && error.status === 403
          ? "You do not have permission to view this customer."
          : error && error.status === 404
            ? "The customer was not found in your tenant."
            : error.message || "Could not retrieve the customer.";
      showAlert("customer-detail-alert", message, "danger");
      byId("customer-detail-loading").classList.add("d-none");
    }
  }

  async function start() {
    initializeCommon();
    const user = await requireUser();
    if (!user) return;
    if (byId("customer-list-page")) return initializeList(user);
    if (byId("customer-create-form")) return initializeCreate(user);
    if (byId("customer-detail-content")) return initializeDetail(user);
  }

  document.addEventListener("DOMContentLoaded", start);
})();