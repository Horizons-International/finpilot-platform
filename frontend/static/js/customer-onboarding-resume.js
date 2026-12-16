(function () {
  "use strict";

  const customerId = new URLSearchParams(window.location.search).get("customer_id");
  if (!customerId) return;

  const api = window.FinPilotApi;
  const originalFetch = window.fetch.bind(window);
  let resumeCustomer = null;
  let interceptCustomerCreate = false;

  function normalizeRole(value) {
    return String(value || "").replace(/[^a-z0-9]/gi, "").toUpperCase();
  }

  function showPageError(message) {
    const alert = document.getElementById("page-alert");
    if (!alert) return;
    alert.className = "alert alert-warning";
    alert.textContent = message;
    alert.classList.remove("d-none");
  }

  function delay(milliseconds) {
    return new Promise(function (resolve) { window.setTimeout(resolve, milliseconds); });
  }

  // The existing staff-assisted page expects a customer to be created by its
  // form. In resume mode, safely substitute the already-loaded customer for
  // that one POST so the existing onboarding UI and handlers can be reused
  // without creating a duplicate customer record.
  window.fetch = function (input, init) {
    let requestUrl;
    try {
      requestUrl = new URL(typeof input === "string" ? input : input.url, window.location.href);
    } catch (_error) {
      return originalFetch(input, init);
    }
    const requestMethod = String(
      (init && init.method) || (input && input.method) || "GET"
    ).toUpperCase();

    if (
      interceptCustomerCreate &&
      requestMethod === "POST" &&
      requestUrl.pathname.replace(/\/+$/, "") === "/api/v1/customers" &&
      resumeCustomer
    ) {
      interceptCustomerCreate = false;
      return Promise.resolve(new Response(
        JSON.stringify({ success: true, message: "Existing customer loaded.", data: resumeCustomer }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      ));
    }

    return originalFetch(input, init);
  };

  async function waitForStaffPage() {
    const roleNode = document.getElementById("user-role");
    for (let attempt = 0; attempt < 120; attempt += 1) {
      const roleText = roleNode ? roleNode.textContent.trim() : "";
      if (roleText && !["Verifying session", "Loading user…"].includes(roleText)) {
        await delay(0);
        const normalized = normalizeRole(roleText);
        const form = document.getElementById("customer-profile-form");
        const isDisabled = form && Array.from(form.elements).some(function (element) {
          return element.disabled;
        });
        if (isDisabled || !["ADMINISTRATOR", "CUSTOMERONBOARDINGOFFICER"].includes(normalized)) {
          throw new Error("This workspace is available to Administrators and Customer Onboarding Officers.");
        }
        return;
      }
      await delay(50);
    }
    throw new Error("The staff workspace did not finish checking your login session. Reload the page and try again.");
  }

  function fillField(id, value) {
    const field = document.getElementById(id);
    if (field) field.value = value === null || value === undefined ? "" : String(value);
  }

  async function resumeExistingCustomer() {
    try {
      await waitForStaffPage();
      const customer = await api.request("/api/v1/customers/" + encodeURIComponent(customerId));
      if (!customer || !customer.id) throw new Error("The requested customer profile could not be loaded.");
      resumeCustomer = customer;

      fillField("first-name", customer.first_name);
      fillField("middle-name", customer.middle_name);
      fillField("last-name", customer.last_name);
      fillField("email", customer.email);
      fillField("phone-number", customer.phone_number);
      fillField("date-of-birth", customer.date_of_birth ? String(customer.date_of_birth).slice(0, 10) : "");
      fillField("nationality", customer.nationality);
      fillField("country-of-residence", customer.country_of_residence);

      const title = document.querySelector(".page-heading h1");
      const subtitle = document.querySelector(".page-heading .page-subtitle");
      if (title) title.textContent = "Continue customer onboarding";
      if (subtitle) subtitle.textContent = "Resume the existing customer's staff-assisted onboarding. No duplicate profile will be created.";

      const submit = document.getElementById("create-customer-submit");
      if (submit) submit.textContent = "Continue onboarding";
      const form = document.getElementById("customer-profile-form");
      if (!form) throw new Error("The customer intake form is not available on this page.");

      interceptCustomerCreate = true;
      if (typeof form.requestSubmit === "function") {
        form.requestSubmit();
      } else {
        form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      }
    } catch (error) {
      showPageError((error && error.message) || "Could not reopen this customer's onboarding workspace.");
    }
  }

  document.addEventListener("DOMContentLoaded", resumeExistingCustomer);
})();
