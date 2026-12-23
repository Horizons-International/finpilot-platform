(function () {
  "use strict";

  const api = window.FinPilotApi;
  if (!api) return;

  const state = {
    catalogue: [],
    catalogueByKey: {},
    rules: [],
    editingRuleId: null,
    ruleModal: null,
    detailsModal: null,
    initialized: false,
    savingRule: false,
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

  function findCatalogueEntry(factorKey) {
    return state.catalogueByKey[factorKey] || null;
  }

  function isLegacyFactor(factorKey) {
    const entry = findCatalogueEntry(factorKey);
    if (!entry) return true;
    return entry.deprecated === true || entry.selectable_for_new_rules === false;
  }

  function isLegacyRule(rule) {
    return isLegacyFactor(rule.factor_key);
  }

  function operatorNeedsValue(operator) {
    return operator !== "EXISTS" && operator !== "NOT_EXISTS";
  }

  function operatorIsList(operator) {
    return operator === "IN" || operator === "NOT_IN";
  }

  function operatorLabel(value) {
    const labels = {
      EQUALS: "Equals",
      NOT_EQUALS: "Not equals",
      IN: "In (list)",
      NOT_IN: "Not in (list)",
      GREATER_THAN: "Greater than",
      GREATER_THAN_OR_EQUAL: "Greater than or equal",
      LESS_THAN: "Less than",
      LESS_THAN_OR_EQUAL: "Less than or equal",
      EXISTS: "Exists",
      NOT_EXISTS: "Does not exist",
    };
    return labels[value] || value;
  }

  function displayExpectedValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (Array.isArray(value)) {
      return value.map(function (v) {
        return typeof v === "object" && v !== null ? JSON.stringify(v) : String(v);
      }).join(", ");
    }
    if (typeof value === "object") return JSON.stringify(value);
    if (typeof value === "boolean") return value ? "true" : "false";
    return String(value);
  }

  function expectedValueInputValue(rule) {
    if (!rule || rule.expected_value === null || rule.expected_value === undefined) return "";
    const v = rule.expected_value;
    if (Array.isArray(v)) {
      return v.map(function (item) {
        return typeof item === "object" && item !== null ? JSON.stringify(item) : String(item);
      }).join(", ");
    }
    if (typeof v === "object") return JSON.stringify(v);
    if (typeof v === "boolean") return v ? "true" : "false";
    return String(v);
  }

  function smartParseScalar(raw) {
    const text = String(raw).trim();
    if (text === "") return null;
    const lower = text.toLowerCase();
    if (lower === "true") return true;
    if (lower === "false") return false;
    if (text !== "" && !Number.isNaN(Number(text)) && String(Number(text)) === text) {
      return Number(text);
    }
    return text;
  }

  function parseExpectedValue(operator, rawValue, dataType, allowedValues) {
    if (!operatorNeedsValue(operator)) return null;

    const raw = String(rawValue === null || rawValue === undefined ? "" : rawValue).trim();
    if (!raw) {
      throw new Error("Expected value is required for this operator.");
    }

    if (operatorIsList(operator)) {
      if (raw.startsWith("[")) {
        let parsed;
        try {
          parsed = JSON.parse(raw);
        } catch (error) {
          throw new Error("Expected value is not valid JSON: " + error.message);
        }
        if (!Array.isArray(parsed)) {
          throw new Error("Expected value must be a JSON array for this operator.");
        }
        return parsed;
      }
      return raw.split(",").map(function (item) {
        return smartParseScalar(item);
      }).filter(function (item) { return item !== null; });
    }

    if (dataType === "boolean") {
      const lower = raw.toLowerCase();
      if (lower === "true") return true;
      if (lower === "false") return false;
      throw new Error("Expected value must be true or false.");
    }
    if (dataType === "integer") {
      const num = Number(raw);
      if (!Number.isInteger(num)) {
        throw new Error("Expected value must be an integer.");
      }
      return num;
    }
    if (allowedValues && allowedValues.length) {
      if (!allowedValues.includes(raw)) {
        throw new Error("Value is not one of the allowed values.");
      }
      return raw;
    }
    return raw;
  }

  function showPageAlert(message, kind) {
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

  function clearPageAlert() {
    const node = byId("settings-alert");
    if (!node) return;
    node.textContent = "";
    node.classList.add("d-none");
  }

  function showFormAlert(message) {
    const node = byId("risk-rule-form-alert");
    if (!node) return;
    node.textContent = message;
    node.classList.remove("d-none");
  }

  function clearFormAlert() {
    const node = byId("risk-rule-form-alert");
    if (!node) return;
    node.textContent = "";
    node.classList.add("d-none");
  }

  function renderBanner() {
    const banner = byId("risk-scoring-banner");
    if (!banner) return;
    const blocking = state.rules
      .filter(function (r) { return r.is_active && isLegacyRule(r); })
      .map(function (r) { return r.factor_key; });
    if (!blocking.length) {
      banner.classList.add("d-none");
      banner.textContent = "";
      return;
    }
    banner.classList.remove("d-none");
    banner.innerHTML =
      "<strong>Branch fast-track is blocked.</strong> " +
      "Active legacy rule(s) prevent branch fast-track: <code>" +
      escapeHtml(blocking.join(", ")) +
      "</code>. Deactivate them and replace with catalogue-based rules.";
  }

  function renderRules() {
    const tbody = byId("risk-rule-rows");
    const empty = byId("risk-rule-empty");
    const count = byId("risk-rule-count");
    const statePill = byId("risk-rules-state");
    if (!tbody) return;

    if (!state.rules.length) {
      tbody.innerHTML = "";
      if (empty) empty.classList.remove("d-none");
      if (count) count.textContent = "0 rules";
      if (statePill) {
        statePill.textContent = "No rules";
        statePill.className = "settings-state-pill is-disabled";
      }
      return;
    }

    if (empty) empty.classList.add("d-none");
    if (count) {
      count.textContent = state.rules.length + (state.rules.length === 1 ? " rule" : " rules");
    }
    if (statePill) {
      const activeCount = state.rules.filter(function (r) { return r.is_active; }).length;
      statePill.textContent = activeCount + " active";
      statePill.className = "settings-state-pill " + (activeCount > 0 ? "is-enabled" : "is-disabled");
    }

    const groups = new Map();
    state.rules.forEach(function (rule) {
      const key = rule.factor_key || "(unknown)";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(rule);
    });

    const sortedGroups = Array.from(groups.entries()).sort(function (a, b) {
      return String(a[0]).localeCompare(String(b[0]));
    });

    const html = sortedGroups.map(function (entry) {
      const factorKey = entry[0];
      const rules = entry[1];
      const legacy = isLegacyFactor(factorKey);

      const groupRow =
        '<tr class="risk-factor-group-row">' +
        '<td colspan="7">' +
        escapeHtml(factorKey) +
        (legacy ? ' <span class="risk-legacy-badge">Legacy</span>' : "") +
        ' <span class="text-secondary fw-normal">(' + rules.length + ')</span>' +
        '</td></tr>';

      const rows = rules.map(function (rule) {
        const active = Boolean(rule.is_active);
        const statusText = active ? "Active" : "Inactive";
        const canEdit = !legacy;
        const canActivate = !legacy || active;
        return (
          "<tr>" +
          "<td><span class=\"settings-key\">" + escapeHtml(rule.factor_key) + "</span>" +
            (rule.description ? '<span class="settings-description">' + escapeHtml(rule.description) + "</span>" : "") +
          "</td>" +
          "<td>" + escapeHtml(operatorLabel(rule.operator)) + "</td>" +
          "<td>" + escapeHtml(displayExpectedValue(rule.expected_value)) + "</td>" +
          '<td class="text-end">' + escapeHtml(rule.score_points) + "</td>" +
          '<td class="text-end">' + escapeHtml(rule.priority) + "</td>" +
          '<td><span class="settings-status ' + (active ? "active" : "inactive") + '">' + statusText + "</span></td>" +
          '<td><div class="settings-action-group">' +
            '<button class="btn btn-outline-secondary" type="button" data-risk-view="' + escapeHtml(rule.id) + '">View</button>' +
            '<button class="btn btn-outline-secondary" type="button" data-risk-edit="' + escapeHtml(rule.id) + '"' +
              (canEdit ? "" : " disabled title=\"Legacy rules cannot be edited for scoring\"") + '>Edit</button>' +
            '<button class="btn btn-outline-secondary" type="button" data-risk-status="' + escapeHtml(rule.id) +
              '" data-next-active="' + (!active) + '"' +
              (canActivate ? "" : " disabled title=\"Legacy rules cannot be reactivated\"") + '>' +
              (active ? "Deactivate" : "Activate") + '</button>' +
            '<button class="btn btn-outline-danger" type="button" data-risk-delete="' + escapeHtml(rule.id) + '">Delete</button>' +
          "</div></td>" +
          "</tr>"
        );
      }).join("");

      return groupRow + rows;
    }).join("");

    tbody.innerHTML = html;
  }

  async function loadCatalogue() {
    const data = await api.request("/api/v1/risk-scoring/factors/catalogue");
    const list = Array.isArray(data) ? data : [];
    state.catalogue = list;
    const byKey = {};
    list.forEach(function (entry) { byKey[entry.factor_key] = entry; });
    state.catalogueByKey = byKey;
  }

  async function loadRules() {
    const data = await api.request("/api/v1/risk-scoring/rules");
    state.rules = Array.isArray(data) ? data : [];
    renderBanner();
    renderRules();
  }

  async function loadAll() {
    const tbody = byId("risk-rule-rows");
    if (tbody) {
      tbody.innerHTML = '<tr><td colspan="7" class="settings-empty">Loading risk-scoring rules…</td></tr>';
    }
    try {
      await loadCatalogue();
      await loadRules();
    } catch (error) {
      if (tbody) {
        tbody.innerHTML = '<tr><td colspan="7" class="settings-empty text-danger">Could not load risk-scoring configuration.</td></tr>';
      }
      showPageAlert(error.message || "Could not load risk-scoring configuration.", "danger");
    }
  }

  function renderFactorOptions(selectedKey) {
    const select = byId("risk-rule-factor-key");
    if (!select) return;
    const selectable = state.catalogue.filter(function (entry) {
      return entry.selectable_for_new_rules === true && entry.deprecated !== true;
    });
    let html = selectable.map(function (entry) {
      return '<option value="' + escapeHtml(entry.factor_key) + '">' +
        escapeHtml(entry.label) + " (" + escapeHtml(entry.factor_key) + ")</option>";
    }).join("");
    if (selectedKey && !selectable.some(function (e) { return e.factor_key === selectedKey; })) {
      html = '<option value="' + escapeHtml(selectedKey) + '" selected disabled>' +
        escapeHtml(selectedKey) + " (legacy — not selectable)</option>" + html;
    }
    select.innerHTML = html;
    if (selectedKey && selectable.some(function (e) { return e.factor_key === selectedKey; })) {
      select.value = selectedKey;
    }
  }

  function renderOperatorOptions(factorKey, selectedOperator) {
    const select = byId("risk-rule-operator");
    if (!select) return;
    const entry = findCatalogueEntry(factorKey);
    const allowed = entry && entry.allowed_operators ? entry.allowed_operators : [];
    if (!allowed.length) {
      if (selectedOperator) {
        select.innerHTML = '<option value="' + escapeHtml(selectedOperator) + '" selected>' +
          escapeHtml(operatorLabel(selectedOperator)) + "</option>";
      } else {
        select.innerHTML = '<option value="">— select factor first —</option>';
      }
      select.disabled = true;
      return;
    }
    select.innerHTML = allowed.map(function (op) {
      return '<option value="' + escapeHtml(op) + '">' + escapeHtml(operatorLabel(op)) + "</option>";
    }).join("");
    select.disabled = false;
    if (selectedOperator && allowed.includes(selectedOperator)) {
      select.value = selectedOperator;
    } else {
      select.value = allowed[0];
    }
  }

  function renderExpectedValueControl(factorKey, operator, currentValue) {
    const wrapper = byId("risk-rule-expected-value-field");
    const container = byId("risk-rule-expected-value-container");
    const help = byId("risk-rule-expected-value-help");
    if (!wrapper || !container) return;

    if (!operatorNeedsValue(operator)) {
      wrapper.classList.add("d-none");
      container.innerHTML = "";
      if (help) help.textContent = "This operator does not use an expected value.";
      return;
    }

    wrapper.classList.remove("d-none");
    const entry = findCatalogueEntry(factorKey);
    const dataType = entry ? entry.data_type : "string";
    const allowedValues = entry && entry.allowed_values ? entry.allowed_values : [];

    if (operatorIsList(operator)) {
      container.innerHTML = '<input class="form-control" id="risk-rule-expected-value" ' +
        'placeholder="HIGH_RISK, MEDIUM_RISK" value="' + escapeHtml(currentValue || "") + '">';
      if (help) help.textContent = "Comma-separated list, or a JSON array such as [\"A\", \"B\"].";
      return;
    }

    if (dataType === "boolean") {
      container.innerHTML =
        '<select class="form-select" id="risk-rule-expected-value">' +
        '<option value="">— select —</option>' +
        '<option value="true">true</option>' +
        '<option value="false">false</option>' +
        '</select>';
      const select = byId("risk-rule-expected-value");
      const normalized = currentValue === true || currentValue === "true" ? "true"
        : currentValue === false || currentValue === "false" ? "false"
        : "";
      select.value = normalized;
      if (help) help.textContent = "Choose true or false.";
      return;
    }

    if (dataType === "integer") {
      container.innerHTML = '<input class="form-control" type="number" step="1" id="risk-rule-expected-value" ' +
        'value="' + escapeHtml(currentValue === null || currentValue === undefined ? "" : String(currentValue)) + '">';
      if (help) help.textContent = "Enter an integer value.";
      return;
    }

    if (allowedValues && allowedValues.length) {
      container.innerHTML =
        '<select class="form-select" id="risk-rule-expected-value">' +
        '<option value="">— select —</option>' +
        allowedValues.map(function (v) {
          return '<option value="' + escapeHtml(v) + '"' +
            (String(currentValue) === v ? " selected" : "") + '>' + escapeHtml(v) + "</option>";
        }).join("") +
        '</select>';
      if (help) help.textContent = "Choose one of the allowed values.";
      return;
    }

    container.innerHTML = '<input class="form-control" id="risk-rule-expected-value" ' +
      'value="' + escapeHtml(currentValue === null || currentValue === undefined ? "" : String(currentValue)) + '">';
    if (help) help.textContent = "Enter a non-empty string.";
  }

  function readExpectedValueFromForm() {
    const container = byId("risk-rule-expected-value-container");
    if (!container) return null;
    const input = container.querySelector("#risk-rule-expected-value");
    if (!input) return null;
    return input.value;
  }

  function getRuleModal() {
    if (state.ruleModal) return state.ruleModal;
    const el = byId("risk-rule-modal");
    if (!el || !window.bootstrap || !window.bootstrap.Modal) return null;
    state.ruleModal = window.bootstrap.Modal.getOrCreateInstance(el);
    return state.ruleModal;
  }

  function getDetailsModal() {
    if (state.detailsModal) return state.detailsModal;
    const el = byId("risk-rule-details-modal");
    if (!el || !window.bootstrap || !window.bootstrap.Modal) return null;
    state.detailsModal = window.bootstrap.Modal.getOrCreateInstance(el);
    return state.detailsModal;
  }

  function openCreateModal() {
    clearFormAlert();
    state.editingRuleId = null;
    const title = byId("risk-rule-modal-title");
    if (title) title.textContent = "Add risk-scoring rule";
    const saveButton = byId("save-risk-rule");
    if (saveButton) saveButton.textContent = "Create rule";

    const firstSelectable = state.catalogue.find(function (e) {
      return e.selectable_for_new_rules === true && e.deprecated !== true;
    });
    const defaultFactor = firstSelectable ? firstSelectable.factor_key : "";
    renderFactorOptions(defaultFactor);
    renderOperatorOptions(defaultFactor, null);
    const firstOp = byId("risk-rule-operator").value;
    renderExpectedValueControl(defaultFactor, firstOp, null);

    byId("risk-rule-score-points").value = "0";
    byId("risk-rule-priority").value = "0";
    byId("risk-rule-active").checked = true;
    byId("risk-rule-description").value = "";

    const factorSelect = byId("risk-rule-factor-key");
    factorSelect.disabled = false;
    byId("risk-rule-score-points").disabled = false;
    byId("risk-rule-active").disabled = false;

    const modal = getRuleModal();
    if (modal) modal.show();
  }

  function openEditModal(rule) {
    clearFormAlert();
    state.editingRuleId = rule.id;
    const legacy = isLegacyRule(rule);

    const title = byId("risk-rule-modal-title");
    if (title) title.textContent = legacy ? "Edit legacy rule" : "Edit risk-scoring rule";
    const saveButton = byId("save-risk-rule");
    if (saveButton) saveButton.textContent = legacy ? "Save description/priority" : "Save changes";

    renderFactorOptions(rule.factor_key);
    renderOperatorOptions(rule.factor_key, rule.operator);
    renderExpectedValueControl(rule.factor_key, rule.operator, expectedValueInputValue(rule));

    byId("risk-rule-score-points").value = String(rule.score_points);
    byId("risk-rule-priority").value = String(rule.priority);
    byId("risk-rule-active").checked = Boolean(rule.is_active);
    byId("risk-rule-description").value = rule.description || "";

    const factorSelect = byId("risk-rule-factor-key");
    const operatorSelect = byId("risk-rule-operator");
    const scorePoints = byId("risk-rule-score-points");
    const activeCheck = byId("risk-rule-active");
    const evContainer = byId("risk-rule-expected-value-container");
    const evInput = evContainer ? evContainer.querySelector("#risk-rule-expected-value") : null;

    if (legacy) {
      factorSelect.disabled = true;
      operatorSelect.disabled = true;
      scorePoints.disabled = true;
      activeCheck.disabled = true;
      if (evInput) evInput.disabled = true;
    } else {
      factorSelect.disabled = false;
      operatorSelect.disabled = false;
      scorePoints.disabled = false;
      activeCheck.disabled = false;
      if (evInput) evInput.disabled = false;
    }

    const modal = getRuleModal();
    if (modal) modal.show();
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

  async function saveRule(event) {
    event.preventDefault();
    if (state.savingRule) return;
    clearFormAlert();
    clearPageAlert();

    const button = byId("save-risk-rule");

    if (state.editingRuleId) {
      const existing = state.rules.find(function (r) { return r.id === state.editingRuleId; });
      if (existing && isLegacyRule(existing)) {
        const payload = {
          description: byId("risk-rule-description").value.trim() || null,
          priority: Number(byId("risk-rule-priority").value || 0),
        };
        if (!Number.isInteger(payload.priority)) {
          showFormAlert("Priority must be a whole number.");
          return;
        }
        state.savingRule = true;
        setBusy(button, true, "Saving…");
        try {
          await api.request(
            "/api/v1/risk-scoring/rules/" + encodeURIComponent(state.editingRuleId),
            { method: "PUT", body: payload }
          );
          showPageAlert("Risk-scoring rule updated.", "success");
          const modal = getRuleModal();
          if (modal) modal.hide();
          await loadRules();
        } catch (error) {
          showFormAlert(error.message || "Could not save rule.");
        } finally {
          state.savingRule = false;
          setBusy(button, false);
        }
        return;
      }
    }

    const factorKey = byId("risk-rule-factor-key").value;
    const operator = byId("risk-rule-operator").value;
    const scorePointsRaw = byId("risk-rule-score-points").value;
    const priority = Number(byId("risk-rule-priority").value || 0);
    const description = byId("risk-rule-description").value.trim();
    const isActive = byId("risk-rule-active").checked;

    if (!factorKey) {
      showFormAlert("Select a factor.");
      return;
    }
    if (!operator) {
      showFormAlert("Select an operator.");
      return;
    }
    if (scorePointsRaw === "") {
      showFormAlert("Score points is required.");
      return;
    }
    const scorePoints = Number(scorePointsRaw);
    if (!Number.isInteger(scorePoints) || scorePoints < 0) {
      showFormAlert("Score points must be a whole number >= 0.");
      return;
    }
    if (!Number.isInteger(priority)) {
      showFormAlert("Priority must be a whole number.");
      return;
    }

    const entry = findCatalogueEntry(factorKey);
    const dataType = entry ? entry.data_type : "string";
    const allowedValues = entry && entry.allowed_values ? entry.allowed_values : [];

    let expectedValue;
    try {
      expectedValue = parseExpectedValue(
        operator,
        readExpectedValueFromForm(),
        dataType,
        allowedValues
      );
    } catch (error) {
      showFormAlert(error.message);
      return;
    }

    const payload = {
      factor_key: factorKey,
      operator: operator,
      expected_value: expectedValue,
      score_points: scorePoints,
      description: description || null,
      priority: priority,
      is_active: isActive,
    };

    state.savingRule = true;
    setBusy(button, true, "Saving…");
    try {
      if (state.editingRuleId) {
        await api.request(
          "/api/v1/risk-scoring/rules/" + encodeURIComponent(state.editingRuleId),
          { method: "PUT", body: payload }
        );
        showPageAlert("Risk-scoring rule updated.", "success");
      } else {
        await api.request("/api/v1/risk-scoring/rules", {
          method: "POST",
          body: payload,
        });
        showPageAlert("Risk-scoring rule created.", "success");
      }
      const modal = getRuleModal();
      if (modal) modal.hide();
      await loadRules();
    } catch (error) {
      showFormAlert(error.message || "Could not save rule.");
    } finally {
      state.savingRule = false;
      setBusy(button, false);
    }
  }

  async function toggleStatus(rule, nextActive) {
    const verb = nextActive ? "activate" : "deactivate";
    if (!window.confirm("Are you sure you want to " + verb + " the rule for '" + rule.factor_key + "'?")) {
      return;
    }
    clearPageAlert();
    try {
      await api.request(
        "/api/v1/risk-scoring/rules/" + encodeURIComponent(rule.id) + "/status",
        { method: "PATCH", body: { is_active: nextActive } }
      );
      await loadRules();
      showPageAlert("Rule " + verb + "d.", "success");
    } catch (error) {
      showPageAlert(error.message || "Could not change rule status.", "danger");
    }
  }

  async function deleteRule(rule) {
    if (!window.confirm("Delete the rule for '" + rule.factor_key + "'? This cannot be undone.")) {
      return;
    }
    clearPageAlert();
    try {
      await api.request(
        "/api/v1/risk-scoring/rules/" + encodeURIComponent(rule.id),
        { method: "DELETE" }
      );
      await loadRules();
      showPageAlert("Rule deleted.", "success");
    } catch (error) {
      showPageAlert(error.message || "Could not delete rule.", "danger");
    }
  }

  function showDetails(rule) {
    const body = byId("risk-rule-details-body");
    const key = byId("risk-rule-details-key");
    if (!body) return;
    if (key) key.textContent = rule.factor_key || "";
    const entry = findCatalogueEntry(rule.factor_key);
    const rows = [
      ["Factor key", rule.factor_key],
      ["Catalogue label", entry ? entry.label : "—"],
      ["Data type", entry ? entry.data_type : "—"],
      ["Source", entry ? entry.source : "—"],
      ["Operator", operatorLabel(rule.operator)],
      ["Expected value", displayExpectedValue(rule.expected_value)],
      ["Score points", rule.score_points],
      ["Priority", rule.priority],
      ["Status", rule.is_active ? "Active" : "Inactive"],
      ["Description", rule.description || "—"],
    ];
    body.innerHTML = rows.map(function (pair) {
      return '<dt class="col-sm-4 text-secondary">' + escapeHtml(pair[0]) + "</dt>" +
        '<dd class="col-sm-8">' + escapeHtml(pair[1]) + "</dd>";
    }).join("");
    const modal = getDetailsModal();
    if (modal) modal.show();
  }

  function bindEvents() {
    const addButton = byId("add-risk-rule");
    if (addButton) addButton.addEventListener("click", openCreateModal);

    const form = byId("risk-rule-form");
    if (form) form.addEventListener("submit", saveRule);

    const factorSelect = byId("risk-rule-factor-key");
    if (factorSelect) {
      factorSelect.addEventListener("change", function () {
        const factorKey = factorSelect.value;
        renderOperatorOptions(factorKey, null);
        const op = byId("risk-rule-operator").value;
        renderExpectedValueControl(factorKey, op, null);
      });
    }

    const operatorSelect = byId("risk-rule-operator");
    if (operatorSelect) {
      operatorSelect.addEventListener("change", function () {
        const factorKey = byId("risk-rule-factor-key").value;
        renderExpectedValueControl(factorKey, operatorSelect.value, null);
      });
    }

    const tbody = byId("risk-rule-rows");
    if (tbody) {
      tbody.addEventListener("click", function (event) {
        const btn = event.target.closest(
          "button[data-risk-view], button[data-risk-edit], button[data-risk-status], button[data-risk-delete]"
        );
        if (!btn || btn.disabled) return;
        const id = btn.dataset.riskView || btn.dataset.riskEdit || btn.dataset.riskStatus || btn.dataset.riskDelete;
        const rule = state.rules.find(function (r) { return r.id === id; });
        if (!rule) return;
        if (btn.dataset.riskView) showDetails(rule);
        else if (btn.dataset.riskEdit) openEditModal(rule);
        else if (btn.dataset.riskStatus) toggleStatus(rule, btn.dataset.nextActive === "true");
        else if (btn.dataset.riskDelete) deleteRule(rule);
      });
    }
  }

  function initialize() {
    if (state.initialized) return;
    const section = byId("risk-scoring-section");
    if (!section) return;
    state.initialized = true;
    bindEvents();
    loadAll();
  }

  window.addEventListener("finpilot:settings-ready", initialize, { once: true });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      const workspace = byId("settings-workspace");
      if (workspace && !workspace.classList.contains("d-none")) {
        initialize();
      }
    });
  } else {
    const workspace = byId("settings-workspace");
    if (workspace && !workspace.classList.contains("d-none")) {
      initialize();
    }
  }
})();