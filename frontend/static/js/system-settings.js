(function () {
  "use strict";

  const api = window.FinPilotApi;
  const CATEGORY_OPTIONS = [
    { value: "WORKFLOW", label: "Workflow" },
    { value: "NOTIFICATION_TEMPLATE", label: "Notification template" },
    { value: "SLA", label: "SLA" },
    { value: "RISK", label: "Risk" },
    { value: "DOCUMENT", label: "Document" },
    { value: "VERIFICATION", label: "Verification" },
  ];
  const BRANCH_CONFIGURATION_KEY = "workflow.customer_onboarding";
  const SINGLE_EMPLOYEE_CONFIGURATION_KEY = "verification.single_employee_mode";
  const DEFAULT_FAST_TRACK_SCORE = 20;

  const state = {
    user: null,
    configurations: [],
    editingConfiguration: null,
    branchConfiguration: null,
    singleEmployeeConfiguration: null,
    configurationModal: null,
    historyModal: null,
  };

  const $ = function (selector) { return document.querySelector(selector); };
  const byId = function (id) { return document.getElementById(id); };

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
  }

  function normalizedRole(value) {
    return String(value || "").toUpperCase().replace(/[^A-Z]/g, "");
  }

  function setText(id, value) {
    const node = byId(id);
    if (node) node.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
  }

  function showAlert(message, kind) {
    if (window.FinPilotToast) {
      window.FinPilotToast.show(message, kind || "success");
      return;
    }
    const node = byId("settings-alert");
    if (!node) return;
    node.className = "alert alert-" + (kind || "danger");
    node.textContent = message;
    node.classList.remove("d-none");
    node.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function clearAlert() {
    const node = byId("settings-alert");
    if (!node) return;
    node.textContent = "";
    node.classList.add("d-none");
  }

  function showFormAlert(message) {
    const node = byId("configuration-form-alert");
    node.textContent = message;
    node.classList.remove("d-none");
  }

  function clearFormAlert() {
    const node = byId("configuration-form-alert");
    node.textContent = "";
    node.classList.add("d-none");
  }

  function setBusy(button, busy, busyText) {
    if (!button) return;
    if (busy) {
      button.dataset.originalText = button.textContent;
      button.disabled = true;
      button.textContent = busyText || "Saving…";
    } else {
      button.disabled = false;
      if (button.dataset.originalText) {
        button.textContent = button.dataset.originalText;
        delete button.dataset.originalText;
      }
    }
  }

  function initializeCategoryOptions() {
    const editorSelect = byId("configuration-category");
    const filterSelect = byId("configuration-category-filter");
    const supportedCategories = CATEGORY_OPTIONS;
    editorSelect.innerHTML = supportedCategories.map(function (item) {
      return '<option value="' + item.value + '">' + escapeHtml(item.label) + '</option>';
    }).join("");
    filterSelect.insertAdjacentHTML("beforeend", supportedCategories.map(function (item) {
      return '<option value="' + item.value + '">' + escapeHtml(item.label) + '</option>';
    }).join(""));
  }

  function categoryLabel(value) {
    const match = CATEGORY_OPTIONS.find(function (item) { return item.value === value; });
    return match ? match.label : value;
  }

  function getBranchConfiguration() {
    return state.configurations.find(function (item) { return item.key === BRANCH_CONFIGURATION_KEY; }) || null;
  }

  function renderSummary() {
    const active = state.configurations.filter(function (item) { return item.status === "ACTIVE"; }).length;
    setText("stat-total", state.configurations.length);
    setText("stat-active", active);
    setText("stat-inactive", state.configurations.length - active);
  }

  function getSingleEmployeeConfiguration() {
    return state.configurations.find(function (item) {
      return item.key === SINGLE_EMPLOYEE_CONFIGURATION_KEY;
    }) || null;
  }

  function renderSingleEmployee() {
    const configuration = getSingleEmployeeConfiguration();
    state.singleEmployeeConfiguration = configuration;
    const value = configuration && configuration.value && typeof configuration.value === "object"
      ? configuration.value
      : {};
    const enabled = Boolean(configuration && configuration.status === "ACTIVE" && value.enabled === true);
    byId("single-employee-enabled").checked = enabled;
    const statePill = byId("single-employee-state");
    statePill.textContent = enabled ? "Enabled" : "Disabled";
    statePill.className = "settings-state-pill " + (enabled ? "is-enabled" : "is-disabled");
    if (!configuration) {
      setText("single-employee-meta", "No verification.single_employee_mode configuration exists yet. Saving creates it.");
    } else {
      setText("single-employee-meta", "Configuration " + configuration.status.toLowerCase() + " · Last updated " + formatDate(configuration.updated_at));
    }
  }

  function renderBranchFastTrack() {
    const configuration = getBranchConfiguration();
    state.branchConfiguration = configuration;
    const value = configuration && configuration.value && typeof configuration.value === "object"
      ? configuration.value
      : {};
    const enabled = Boolean(configuration && configuration.status === "ACTIVE" && value.branch_fast_track_enabled === true);
    const score = Number.isInteger(value.branch_fast_track_max_risk_score)
      ? value.branch_fast_track_max_risk_score
      : DEFAULT_FAST_TRACK_SCORE;

    byId("fast-track-enabled").checked = enabled;
    byId("fast-track-max-score").value = String(score);
    byId("fast-track-score-range").value = String(score);

    const statePill = byId("fast-track-state");
    statePill.textContent = enabled ? "Enabled" : "Disabled";
    statePill.className = "settings-state-pill " + (enabled ? "is-enabled" : "is-disabled");
    if (!configuration) {
      setText("fast-track-meta", "No workflow.customer_onboarding configuration exists yet. Saving creates it.");
    } else {
      setText("fast-track-meta", "Configuration " + configuration.status.toLowerCase() + " · Last updated " + formatDate(configuration.updated_at));
    }
  }

  function filteredConfigurations() {
    const query = byId("configuration-search").value.trim().toLowerCase();
    const category = byId("configuration-category-filter").value;
    const status = byId("configuration-status-filter").value;
    return state.configurations.filter(function (item) {
      if (category && item.category !== category) return false;
      if (status && item.status !== status) return false;
      if (!query) return true;
      return String(item.key).toLowerCase().includes(query)
        || String(item.category).toLowerCase().includes(query);
    });
  }

  function renderConfigurationRows() {
    const rows = byId("configuration-rows");
    const empty = byId("configuration-empty");
    const items = filteredConfigurations();
    if (!items.length) {
      rows.innerHTML = "";
      empty.classList.remove("d-none");
    } else {
      empty.classList.add("d-none");
      rows.innerHTML = items.map(function (item) {
        const active = item.status === "ACTIVE";
        const statusText = active ? "Active" : "Inactive";
        const valuePreview = JSON.stringify(item.value || {});
        const shortPreview = valuePreview.length > 130 ? valuePreview.slice(0, 127) + "…" : valuePreview;
        return '<tr>'
          + '<td><span class="settings-key">' + escapeHtml(item.key) + '</span>'
          + '<span class="settings-description">' + escapeHtml(shortPreview) + '</span></td>'
          + '<td><span class="settings-category">' + escapeHtml(categoryLabel(item.category)) + '</span></td>'
          + '<td><span class="settings-status ' + (active ? "active" : "inactive") + '">' + statusText + '</span></td>'
          + '<td>' + escapeHtml(formatDate(item.updated_at)) + '</td>'
          + '<td><div class="settings-action-group">'
          + '<button class="btn btn-outline-primary" type="button" data-config-edit="' + escapeHtml(item.id) + '">Edit JSON</button>'
          + '<button class="btn btn-outline-secondary" type="button" data-config-status="' + escapeHtml(item.id) + '" data-next-status="' + (active ? "INACTIVE" : "ACTIVE") + '">' + (active ? "Deactivate" : "Activate") + '</button>'
          + '<button class="btn btn-outline-secondary" type="button" data-config-history="' + escapeHtml(item.id) + '">History</button>'
          + '</div></td>'
          + '</tr>';
      }).join("");
    }
    setText("configuration-count", items.length + " of " + state.configurations.length + " configurations");
  }

  function renderAll() {
    renderSummary();
    renderBranchFastTrack();
    renderSingleEmployee();
    renderConfigurationRows();
  }

  async function loadConfigurations() {
    const rows = byId("configuration-rows");
    rows.innerHTML = '<tr><td colspan="5" class="settings-empty">Loading configurations…</td></tr>';
    const data = await api.request("/api/v1/system-configurations");
    state.configurations = Array.isArray(data) ? data : [];
    renderAll();
    setText("settings-connection", "Settings loaded");
  }

  function populateHeader(user) {
    const fullName = [user.first_name, user.last_name].filter(Boolean).join(" ").trim() || user.email || "Administrator";
    const initials = fullName.split(/\s+/).filter(Boolean).slice(0, 2).map(function (part) {
      return part.charAt(0);
    }).join("").toUpperCase() || "F";
    setText("user-name", fullName);
    setText("user-role", user.role || "Administrator");
    setText("user-avatar", initials);
  }

  function openConfigurationModal(configuration) {
    clearFormAlert();
    state.editingConfiguration = configuration || null;
    const editing = Boolean(configuration);
    setText("configuration-modal-title", editing ? "Edit configuration" : "Add configuration");
    byId("configuration-key").value = editing ? configuration.key : "";
    byId("configuration-category").value = editing ? configuration.category : "WORKFLOW";
    byId("configuration-value").value = JSON.stringify(editing ? configuration.value : { enabled: false }, null, 2);
    byId("configuration-key").disabled = editing;
    byId("configuration-category").disabled = editing;
    byId("configuration-status-field").classList.toggle("d-none", editing);
    byId("configuration-create-status").value = "ACTIVE";
    byId("save-configuration").textContent = editing ? "Save changes" : "Create configuration";
    state.configurationModal.show();
  }

  function parseConfigurationJson() {
    let value;
    try {
      value = JSON.parse(byId("configuration-value").value);
    } catch (error) {
      throw new Error("Configuration value is not valid JSON: " + error.message);
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      throw new Error("Configuration value must be a JSON object, not an array or scalar.");
    }
    return value;
  }

  async function saveConfiguration(event) {
    event.preventDefault();
    clearFormAlert();
    const button = byId("save-configuration");
    let value;
    try {
      value = parseConfigurationJson();
    } catch (error) {
      showFormAlert(error.message);
      return;
    }
    setBusy(button, true, "Saving…");
    try {
      if (state.editingConfiguration) {
        await api.request("/api/v1/system-configurations/" + encodeURIComponent(state.editingConfiguration.id), {
          method: "PUT",
          body: { value: value },
        });
        showAlert("Configuration updated successfully.", "success");
      } else {
        const key = byId("configuration-key").value.trim();
        const category = byId("configuration-category").value;
        const expectedPrefix = category.toLowerCase() + ".";
        if (!key.startsWith(expectedPrefix)) {
          throw new Error("The key must start with '" + expectedPrefix + "'.");
        }
        await api.request("/api/v1/system-configurations", {
          method: "POST",
          body: {
            key: key,
            category: category,
            value: value,
            status: byId("configuration-create-status").value,
          },
        });
        showAlert("Configuration created successfully.", "success");
      }
      state.configurationModal.hide();
      await loadConfigurations();
    } catch (error) {
      showFormAlert(error.message || "The configuration could not be saved.");
    } finally {
      setBusy(button, false);
    }
  }

  async function saveBranchFastTrack() {
    clearAlert();
    const button = byId("save-fast-track");
    const enabled = byId("fast-track-enabled").checked;
    const score = Number(byId("fast-track-max-score").value);
    if (!Number.isInteger(score) || score < 0 || score > 100) {
      showAlert("Maximum permitted risk score must be a whole number between 0 and 100.");
      return;
    }

    const existing = getBranchConfiguration();
    const currentValue = existing && existing.value && typeof existing.value === "object"
      ? existing.value
      : {};
    const value = Object.assign({}, currentValue, {
      branch_fast_track_enabled: enabled,
      branch_fast_track_max_risk_score: score,
    });

    setBusy(button, true, "Saving policy…");
    try {
      if (existing) {
        await api.request("/api/v1/system-configurations/" + encodeURIComponent(existing.id), {
          method: "PUT",
          body: { value: value },
        });
        if (enabled && existing.status !== "ACTIVE") {
          await api.request("/api/v1/system-configurations/" + encodeURIComponent(existing.id) + "/status", {
            method: "PATCH",
            body: { status: "ACTIVE" },
          });
        }
      } else {
        await api.request("/api/v1/system-configurations", {
          method: "POST",
          body: {
            key: BRANCH_CONFIGURATION_KEY,
            category: "WORKFLOW",
            status: "ACTIVE",
            value: value,
          },
        });
      }
      await loadConfigurations();
      showAlert(enabled ? "Branch fast-track policy saved. It is enabled only for this tenant." : "Branch fast-track policy saved and disabled.", "success");
    } catch (error) {
      showAlert(error.message || "The branch fast-track policy could not be saved.");
    } finally {
      setBusy(button, false);
    }
  }

  async function saveSingleEmployeePolicy() {
    clearAlert();
    const button = byId("save-single-employee");
    const enabled = byId("single-employee-enabled").checked;
    const existing = getSingleEmployeeConfiguration();
    const value = Object.assign(
      {},
      existing && existing.value && typeof existing.value === "object" ? existing.value : {},
      { enabled: enabled }
    );

    setBusy(button, true, "Saving policy…");
    try {
      if (existing) {
        await api.request("/api/v1/system-configurations/" + encodeURIComponent(existing.id), {
          method: "PUT",
          body: { value: value },
        });
        if (enabled && existing.status !== "ACTIVE") {
          await api.request("/api/v1/system-configurations/" + encodeURIComponent(existing.id) + "/status", {
            method: "PATCH",
            body: { status: "ACTIVE" },
          });
        }
      } else {
        await api.request("/api/v1/system-configurations", {
          method: "POST",
          body: {
            key: SINGLE_EMPLOYEE_CONFIGURATION_KEY,
            category: "VERIFICATION",
            status: "ACTIVE",
            value: value,
          },
        });
      }
      await loadConfigurations();
      showAlert(enabled ? "Single-employee verification enabled for this tenant." : "Single-employee verification disabled.", "success");
    } catch (error) {
      showAlert(error.message || "The single-employee verification policy could not be saved. Confirm that the VERIFICATION configuration category is installed.");
    } finally {
      setBusy(button, false);
    }
  }

  async function changeConfigurationStatus(configurationId, nextStatus) {
    const configuration = state.configurations.find(function (item) { return item.id === configurationId; });
    if (!configuration) return;
    const action = nextStatus === "ACTIVE" ? "activate" : "deactivate";
    if (!window.confirm("Are you sure you want to " + action + " '" + configuration.key + "'?")) return;
    clearAlert();
    try {
      await api.request("/api/v1/system-configurations/" + encodeURIComponent(configurationId) + "/status", {
        method: "PATCH",
        body: { status: nextStatus },
      });
      await loadConfigurations();
      showAlert("Configuration " + (nextStatus === "ACTIVE" ? "activated" : "deactivated") + " successfully.", "success");
    } catch (error) {
      showAlert(error.message || "The configuration status could not be changed.");
    }
  }

  async function showConfigurationHistory(configurationId) {
    const configuration = state.configurations.find(function (item) { return item.id === configurationId; });
    if (!configuration) return;
    setText("configuration-history-title", "Configuration history");
    setText("configuration-history-key", configuration.key);
    const target = byId("configuration-history-list");
    target.innerHTML = '<div class="settings-empty">Loading audit history…</div>';
    state.historyModal.show();
    try {
      const history = await api.request("/api/v1/system-configurations/" + encodeURIComponent(configurationId) + "/history");
      if (!Array.isArray(history) || !history.length) {
        target.innerHTML = '<div class="settings-empty"><strong>No history available</strong><span>No configuration audit entries were returned.</span></div>';
        return;
      }
      target.innerHTML = history.map(function (entry) {
        const actor = entry.email || entry.user_id || "System";
        const metadata = [formatDate(entry.timestamp), actor, entry.ip_address].filter(Boolean).map(escapeHtml).join(" · ");
        return '<article class="settings-history-item"><strong>' + escapeHtml(String(entry.event_type || "CONFIGURATION EVENT").replaceAll("_", " ")) + '</strong><div class="settings-history-meta">' + metadata + '</div></article>';
      }).join("");
    } catch (error) {
      target.innerHTML = '<div class="settings-empty"><strong>Could not load history</strong><span>' + escapeHtml(error.message) + '</span></div>';
    }
  }

  function bindEvents() {
    byId("logout-button").addEventListener("click", async function () {
      const button = byId("logout-button");
      setBusy(button, true, "Signing out…");
      await window.FinPilotAuth.logout();
      window.location.replace("/");
    });
    byId("add-configuration").addEventListener("click", function () { openConfigurationModal(null); });
    byId("configuration-form").addEventListener("submit", saveConfiguration);
    byId("save-fast-track").addEventListener("click", saveBranchFastTrack);
    byId("save-single-employee").addEventListener("click", saveSingleEmployeePolicy);
    byId("fast-track-score-range").addEventListener("input", function (event) {
      byId("fast-track-max-score").value = event.target.value;
    });
    byId("fast-track-max-score").addEventListener("input", function (event) {
      const value = Number(event.target.value);
      if (Number.isInteger(value) && value >= 0 && value <= 100) byId("fast-track-score-range").value = String(value);
    });
    ["configuration-search", "configuration-category-filter", "configuration-status-filter"].forEach(function (id) {
      byId(id).addEventListener(id === "configuration-search" ? "input" : "change", renderConfigurationRows);
    });
    byId("refresh-configurations").addEventListener("click", async function () {
      clearAlert();
      try { await loadConfigurations(); } catch (error) { showAlert(error.message || "Could not refresh settings."); }
    });
    byId("configuration-rows").addEventListener("click", function (event) {
      const button = event.target.closest("button[data-config-edit], button[data-config-status], button[data-config-history]");
      if (!button) return;
      if (button.dataset.configEdit) {
        const configuration = state.configurations.find(function (item) { return item.id === button.dataset.configEdit; });
        if (configuration) openConfigurationModal(configuration);
      } else if (button.dataset.configStatus) {
        changeConfigurationStatus(button.dataset.configStatus, button.dataset.nextStatus);
      } else if (button.dataset.configHistory) {
        showConfigurationHistory(button.dataset.configHistory);
      }
    });
    window.addEventListener("finpilot:session-expired", function () { window.location.replace("/"); });
  }

  async function initialize() {
    if (!api || !api.session || !api.session.getAccessToken()) {
      window.location.replace("/");
      return;
    }
    state.configurationModal = window.bootstrap.Modal.getOrCreateInstance(byId("configuration-modal"));
    state.historyModal = window.bootstrap.Modal.getOrCreateInstance(byId("configuration-history-modal"));
    initializeCategoryOptions();
    bindEvents();
    try {
      const user = await api.request("/api/v1/me");
      state.user = user;
      if (normalizedRole(user && user.role) !== "ADMINISTRATOR") {
        byId("settings-workspace").classList.add("d-none");
        byId("settings-denied").classList.remove("d-none");
        setText("settings-connection", "Access restricted");
        return;
      }
      populateHeader(user);
      byId("settings-workspace").classList.remove("d-none");
      window.dispatchEvent(new CustomEvent("finpilot:settings-ready"));
      await loadConfigurations();
    } catch (error) {
      if (error && error.status === 401) {
        window.location.replace("/");
        return;
      }
      setText("settings-connection", "Unable to connect");
      showAlert(error.message || "Could not load system settings.");
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialize, { once: true });
  } else {
    initialize();
  }
})();
