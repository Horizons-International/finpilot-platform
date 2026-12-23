(function () {
  "use strict";

  const api = window.FinPilotApi;
  if (!api) return;

  const LEVELS = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];

  const state = {
    tenant: [],
    globalDefaults: [],
    usingGlobalDefaults: true,
    editingId: null,
    modal: null,
    initialized: false,
    saving: false,
  };

  function byId(id) { return document.getElementById(id); }

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function showAlert(message, kind) {
    if (window.FinPilotToast) {
      window.FinPilotToast.show(message, kind || "danger");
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
    const node = byId("threshold-form-alert");
    if (!node) return;
    node.textContent = message;
    node.classList.remove("d-none");
  }

  function clearFormAlert() {
    const node = byId("threshold-form-alert");
    if (!node) return;
    node.textContent = "";
    node.classList.add("d-none");
  }

  function setBusy(button, busy, text) {
    if (!button) return;
    if (busy) {
      button.dataset.originalText = button.textContent;
      button.disabled = true;
      button.textContent = text || "Saving…";
    } else {
      button.disabled = false;
      if (button.dataset.originalText) {
        button.textContent = button.dataset.originalText;
        delete button.dataset.originalText;
      }
    }
  }

  function getModal() {
    if (state.modal) return state.modal;
    const el = byId("threshold-modal");
    if (!el || !window.bootstrap || !window.bootstrap.Modal) return null;
    state.modal = window.bootstrap.Modal.getOrCreateInstance(el);
    return state.modal;
  }

  function rowHtml(row, { editable }) {
    const active = Boolean(row.is_active);
    return (
      "<tr>" +
      '<td><span class="threshold-level threshold-level-' + escapeHtml(String(row.risk_level).toLowerCase()) + '">' +
        escapeHtml(row.risk_level) + "</span></td>" +
      '<td class="text-end">' + escapeHtml(row.min_score) + "</td>" +
      '<td class="text-end">' + escapeHtml(row.max_score) + "</td>" +
      '<td><span class="settings-status ' + (active ? "active" : "inactive") + '">' +
        (active ? "Active" : "Inactive") + "</span></td>" +
      (editable
        ? '<td><div class="settings-action-group">' +
            '<button class="btn btn-outline-secondary" type="button" data-threshold-edit="' + escapeHtml(row.id) + '">Edit</button>' +
            '<button class="btn btn-outline-danger" type="button" data-threshold-delete="' + escapeHtml(row.id) + '">Delete</button>' +
          "</div></td>"
        : '<td class="text-end text-secondary">—</td>') +
      "</tr>"
    );
  }

  function render() {
    const tenantRows = byId("threshold-tenant-rows");
    const globalRows = byId("threshold-global-rows");
    const tenantEmpty = byId("threshold-tenant-empty");
    const globalEmpty = byId("threshold-global-empty");
    const statePill = byId("thresholds-state");
    const note = byId("threshold-source-note");
    if (!tenantRows || !globalRows) return;

    if (state.tenant.length) {
      tenantRows.innerHTML = state.tenant.map(function (row) {
        return rowHtml(row, { editable: true });
      }).join("");
      if (tenantEmpty) tenantEmpty.classList.add("d-none");
    } else {
      tenantRows.innerHTML = "";
      if (tenantEmpty) tenantEmpty.classList.remove("d-none");
    }

    if (state.globalDefaults.length) {
      globalRows.innerHTML = state.globalDefaults.map(function (row) {
        return rowHtml(row, { editable: false });
      }).join("");
      if (globalEmpty) globalEmpty.classList.add("d-none");
    } else {
      globalRows.innerHTML = "";
      if (globalEmpty) globalEmpty.classList.remove("d-none");
    }

    if (statePill) {
      statePill.textContent = state.usingGlobalDefaults
        ? "Using global defaults"
        : state.tenant.length + " tenant threshold" + (state.tenant.length === 1 ? "" : "s");
      statePill.className =
        "settings-state-pill " + (state.usingGlobalDefaults ? "is-disabled" : "is-enabled");
    }

    if (note) {
      note.textContent = state.usingGlobalDefaults
        ? "No tenant-specific thresholds are configured. Scoring currently uses the global defaults below. Add a tenant threshold to override them."
        : "Tenant-specific thresholds override the global defaults. Global defaults remain available as a fallback if you delete the tenant thresholds.";
    }
  }

  async function load() {
    const tenantRows = byId("threshold-tenant-rows");
    if (tenantRows) {
      tenantRows.innerHTML =
        '<tr><td colspan="5" class="settings-empty">Loading thresholds…</td></tr>';
    }
    try {
      const data = await api.request("/api/v1/risk-scoring/thresholds");
      state.tenant = Array.isArray(data?.tenant_specific) ? data.tenant_specific : [];
      state.globalDefaults = Array.isArray(data?.global_defaults) ? data.global_defaults : [];
      state.usingGlobalDefaults = data?.using_global_defaults === true;
      render();
    } catch (error) {
      if (tenantRows) {
        tenantRows.innerHTML =
          '<tr><td colspan="5" class="settings-empty text-danger">Could not load thresholds.</td></tr>';
      }
      showAlert(error.message || "Could not load risk-level thresholds.", "danger");
    }
  }

  function openModal(threshold) {
    clearFormAlert();
    state.editingId = threshold ? threshold.id : null;
    const editing = Boolean(threshold);

    const title = byId("threshold-modal-title");
    if (title) title.textContent = editing ? "Edit risk-level threshold" : "Add risk-level threshold";

    const level = byId("threshold-risk-level");
    level.value = editing ? threshold.risk_level : "LOW";
    level.disabled = false;

    byId("threshold-min-score").value = editing ? String(threshold.min_score) : "0";
    byId("threshold-max-score").value = editing ? String(threshold.max_score) : "30";
    byId("threshold-active").checked = editing ? Boolean(threshold.is_active) : true;

    const save = byId("save-threshold");
    if (save) save.textContent = editing ? "Save changes" : "Create threshold";

    const modal = getModal();
    if (modal) modal.show();
  }

  async function save(event) {
    event.preventDefault();
    if (state.saving) return;
    clearFormAlert();
    clearAlert();

    const level = byId("threshold-risk-level").value;
    const minScore = Number(byId("threshold-min-score").value);
    const maxScore = Number(byId("threshold-max-score").value);
    const active = byId("threshold-active").checked;

    if (!LEVELS.includes(level)) {
      showFormAlert("Select a valid risk level.");
      return;
    }
    if (!Number.isInteger(minScore) || minScore < 0) {
      showFormAlert("Minimum score must be a whole number >= 0.");
      return;
    }
    if (!Number.isInteger(maxScore) || maxScore < 0) {
      showFormAlert("Maximum score must be a whole number >= 0.");
      return;
    }
    if (minScore > maxScore) {
      showFormAlert("Minimum score cannot be greater than maximum score.");
      return;
    }

    const payload = {
      risk_level: level,
      min_score: minScore,
      max_score: maxScore,
      is_active: active,
    };

    const button = byId("save-threshold");
    state.saving = true;
    setBusy(button, true, "Saving…");
    try {
      if (state.editingId) {
        await api.request(
          "/api/v1/risk-scoring/thresholds/" + encodeURIComponent(state.editingId),
          { method: "PUT", body: payload }
        );
        showAlert("Risk-level threshold updated.", "success");
      } else {
        await api.request("/api/v1/risk-scoring/thresholds", {
          method: "POST",
          body: payload,
        });
        showAlert("Risk-level threshold created.", "success");
      }
      const modal = getModal();
      if (modal) modal.hide();
      await load();
    } catch (error) {
      showFormAlert(error.message || "The threshold could not be saved.");
    } finally {
      state.saving = false;
      setBusy(button, false);
    }
  }

  async function remove(row) {
    if (!window.confirm("Delete the " + row.risk_level + " threshold (" +
      row.min_score + "–" + row.max_score + ")? This cannot be undone.")) {
      return;
    }
    clearAlert();
    try {
      await api.request(
        "/api/v1/risk-scoring/thresholds/" + encodeURIComponent(row.id),
        { method: "DELETE" }
      );
      await load();
      showAlert("Risk-level threshold deleted.", "success");
    } catch (error) {
      showAlert(error.message || "The threshold could not be deleted.", "danger");
    }
  }

  function bind() {
    const add = byId("add-threshold");
    if (add) add.addEventListener("click", function () { openModal(null); });

    const form = byId("threshold-form");
    if (form) form.addEventListener("submit", save);

    const tenantRows = byId("threshold-tenant-rows");
    if (tenantRows) {
      tenantRows.addEventListener("click", function (event) {
        const button = event.target.closest(
          "button[data-threshold-edit], button[data-threshold-delete]"
        );
        if (!button) return;
        const id = button.dataset.thresholdEdit || button.dataset.thresholdDelete;
        const row = state.tenant.find(function (item) { return item.id === id; });
        if (!row) return;
        if (button.dataset.thresholdEdit) openModal(row);
        else remove(row);
      });
    }
  }

  function initialize() {
    if (state.initialized) return;
    const section = byId("risk-thresholds-section");
    if (!section) return;
    state.initialized = true;
    bind();
    load();
  }

  window.addEventListener("finpilot:settings-ready", initialize, { once: true });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      const workspace = byId("settings-workspace");
      if (workspace && !workspace.classList.contains("d-none")) initialize();
    });
  } else {
    const workspace = byId("settings-workspace");
    if (workspace && !workspace.classList.contains("d-none")) initialize();
  }
})();