"use strict";

(() => {
  const get = id => document.getElementById(id);
  const escaped = value => String(value).replace(/[&<>"']/g, character => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[character]);
  const percentage = value => Number.isFinite(Number(value)) && value != null
    ? (100 * Number(value)).toFixed(2) + "%" : "—";
  const count = value => Number.isFinite(Number(value)) && value != null
    ? new Intl.NumberFormat("en-US").format(value) : "—";
  const readable = name => name.replaceAll("_", " ").replace(/^\w/, character => character.toUpperCase());
  const pages = {assessment: "Assessment", compare: "Compare scenarios", planner: "Repayment planner", history: "Saved assessments", about: "About"};
  const aboutSections = new Set(["overview", "metrics", "dataset", "methodology"]);
  let currentPage = null;
  let currentRoute = null;
  const loanFields = ["loan_amount", "annual_inc", "dti_percent"];
  const creditFields = ["fico_midpoint", "employment_years", "credit_history_years", "delinq_2yrs", "inq_last_6mths"];
  const applicationFields = ["state", "home_ownership", "purpose", "application_type"];
  const visibleFieldNames = new Set([...loanFields, ...creditFields, ...applicationFields]);
  const fieldCopy = globalThis.CreditLensFieldCopy ?? {};
  const labels = {
    loan_amount: "Requested loan amount (USD)", annual_inc: "Annual income (USD)",
    dti_percent: "Debt-to-income (%)", fico_midpoint: "FICO midpoint",
    employment_years: "Employment length (years)", credit_history_years: "Credit history (years)",
    delinq_2yrs: "Delinquencies in the last 2 years", inq_last_6mths: "Credit inquiries in the last 6 months",
    state: "US state", home_ownership: "Home ownership", purpose: "Loan purpose", application_type: "Application type",
    ...fieldCopy.labels
  };
  const fieldHelp = fieldCopy.help ?? {};
  const optionLabels = fieldCopy.options ?? {};
  const state = {schema: null, metrics: null, example: null, result: null, payload: null, record: null,
    profileInputs: {},
    generation: 0, dirty: false, persistence: null, sharedRecords: false, browserMode: false, editingId: null,
    submitting: false, pending: null,
    historyOffset: 0, historyLimit: 20, historyTotal: 0, historyGeneration: 0};
  const identities = new Map();
  let browserRuntime = null;
  const comparison = {baseline: null, run: 0, controller: null, busy: false, profiles: [], cache: new Map()};
  const scenarioFields = {amount: "loan_amount", income: "annual_inc", dti: "dti_percent"};
  const dollars = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 2});
  const localWorkspace = "http://127.0.0.1:8001/";
  const vercelApi = "https://credit-lens-ml-api.vercel.app";
  const localStartupMessage = "Start Credit Lens.command from SDCPROJECT on your Desktop, then open " + localWorkspace;
  const filePage = location.protocol === "file:";
  const localHost = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
  let apiBase = filePage ? localWorkspace.replace(/\/$/, "") : localHost ? location.origin : vercelApi;

  function localApi(base = apiBase) {
    try { return ["127.0.0.1", "localhost", "[::1]"].includes(new URL(base).hostname); }
    catch (_) { return false; }
  }

  function showLocalWorkspaceLink(show) {
    let link = get("open-local-workspace");
    if (!show) {
      link?.remove();
      return;
    }
    if (!link) {
      link = document.createElement("a");
      link.id = "open-local-workspace";
      link.className = "text-button";
      link.textContent = "Open local workspace";
      link.href = localWorkspace;
      get("storage-status").after(link);
    }
  }

  function randomBytes(length) {
    if (!globalThis.crypto?.getRandomValues) throw new Error("This browser cannot create a secure assessment access key.");
    return crypto.getRandomValues(new Uint8Array(length));
  }

  function clientIdentity(base = apiBase) {
    if (identities.has(base)) return identities.get(base);
    const key = "credit-lens-client-token-v1:" + base;
    let token;
    let persistent = true;
    try {
      token = localStorage.getItem(key);
      if (!/^[0-9a-f]{64}$/.test(token ?? "")) {
        token = [...randomBytes(32)].map(value => value.toString(16).padStart(2, "0")).join("");
        localStorage.setItem(key, token);
      }
    } catch (_) {
      token = [...randomBytes(32)].map(value => value.toString(16).padStart(2, "0")).join("");
      persistent = false;
    }
    const identity = {token, persistent};
    identities.set(base, identity);
    return identity;
  }

  function assessmentId() {
    const bytes = randomBytes(16);
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = [...bytes].map(value => value.toString(16).padStart(2, "0")).join("");
    return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
  }

  function storageHeaders(base = apiBase) {
    return {"Content-Type": "application/json", "X-Client-Token": clientIdentity(base).token};
  }

  function savedDate(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value ?? "—") : date.toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
  }

  function canSave() {
    return Boolean(state.schema && state.persistence?.configured && state.persistence?.available);
  }

  function updateSubmitButton() {
    const button = get("submit-assessment");
    button.disabled = state.submitting || !state.schema || Boolean(state.editingId && !canSave());
    if (state.submitting) {
      button.textContent = state.editingId ? "Updating assessment…" : canSave() ? "Saving assessment…" : "Predicting…";
    } else {
      button.textContent = state.editingId ? "Update and save" : canSave() ? "Predict and save" : "Predict (not saved)";
    }
  }

  function setStatus(id, text, error = false) {
    const element = get(id);
    element.textContent = text;
    element.dataset.error = String(error);
  }

  function connection(status, text) {
    const element = get("connection-status");
    element.dataset.status = status;
    element.replaceChildren(document.createElement("i"), document.createTextNode(text));
  }

  function apiError(data, status) {
    if (Array.isArray(data?.detail)) {
      return data.detail.map(item => {
        const parts = item.loc?.filter(part => part !== "body") ?? [];
        const name = labels[parts[parts.length - 1]] ?? readable(parts.join(" · "));
        return (name ? name + " — " : "") + item.msg;
      }).join(". ");
    }
    return typeof data?.detail === "string" ? data.detail :
      typeof data?.message === "string" ? data.message : "The assessment service returned HTTP " + status + ".";
  }

  async function request(path, options = {}, base = apiBase) {
    if (state.browserMode) {
      return browserRuntime.request(path, options);
    }
    const controller = new AbortController();
    const cancel = () => controller.abort();
    if (options.signal?.aborted) cancel();
    options.signal?.addEventListener("abort", cancel, {once: true});
    const timeout = setTimeout(() => controller.abort(), 45000);
    try {
      const response = await fetch(base + path, {...options, signal: controller.signal});
      if (response.status === 204) return null;
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        const error = new Error(apiError(data, response.status));
        error.status = response.status;
        throw error;
      }
      if (data == null) throw new Error("The assessment service returned an unreadable response.");
      return data;
    } catch (error) {
      if (error.name === "AbortError") throw new Error(localApi(base) ? localStartupMessage : "The assessment took too long to complete. Try again.");
      if (error instanceof TypeError) throw new Error(localApi(base) ? localStartupMessage : "The assessment service could not be reached. Check the connection in About.");
      throw error;
    } finally {
      clearTimeout(timeout);
      options.signal?.removeEventListener("abort", cancel);
    }
  }

  function route() {
    const requested = location.hash.slice(1);
    if (requested === "main") {
      currentRoute = requested;
      get("main").focus();
      return;
    }
    const page = aboutSections.has(requested) ? "about" : pages[requested] ? requested : "assessment";
    const moveFocus = currentPage !== null && currentRoute !== requested;
    for (const view of document.querySelectorAll("[data-view]")) view.hidden = view.dataset.view !== page;
    for (const link of document.querySelectorAll("[data-route]")) {
      if (link.dataset.route === page) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    get("breadcrumb").textContent = pages[page];
    if (!aboutSections.has(requested) && page !== currentPage) {
      window.scrollTo({top: 0, behavior: "instant"});
    }
    currentPage = page;
    currentRoute = requested;
    if (moveFocus || aboutSections.has(requested)) {
      requestAnimationFrame(() => {
        const section = aboutSections.has(requested) ? get(requested) : get(page);
        if (aboutSections.has(requested)) section?.scrollIntoView({block: "start"});
        if (moveFocus) {
          const heading = section?.querySelector("h1, h2") ?? get("main");
          heading.setAttribute("tabindex", "-1");
          heading.focus({preventScroll: true});
        }
      });
    }
    if (page === "history" && canSave()) loadHistory(state.historyOffset);
  }

  function fieldLabel(wrapper, label, required) {
    const title = document.createElement("span");
    title.className = "field-label";
    title.append(document.createTextNode(label));
    if (required) {
      const indicator = document.createElement("span");
      indicator.className = "required-indicator";
      indicator.textContent = "Required";
      // Native required semantics already expose this state to assistive tools.
      indicator.setAttribute("aria-hidden", "true");
      title.append(indicator);
    }
    wrapper.append(title);
  }

  function numericField(field) {
    const wrapper = document.createElement("label");
    const label = labels[field.name] ?? field.label ?? readable(field.name);
    const input = document.createElement("input");
    input.type = "number";
    input.id = "input-" + field.name;
    input.name = field.name;
    input.setAttribute("aria-label", label);
    input.step = field.integer ? "1" : "any";
    input.required = Boolean(field.required || state.schema.required_fields?.includes(field.name));
    fieldLabel(wrapper, label, input.required);
    if (field.min != null) input.min = field.min;
    if (field.max != null) input.max = field.max;
    if (!input.required) input.placeholder = "Optional";
    if (field.name === "fico_midpoint") input.placeholder = "e.g. 720";
    wrapper.append(input);
    addFieldHelp(wrapper, input, field.name);
    return wrapper;
  }

  function categoryField(field) {
    const wrapper = document.createElement("label");
    const label = labels[field.name] ?? field.label ?? readable(field.name);
    const select = document.createElement("select");
    select.name = field.name;
    select.id = "input-" + field.name;
    select.setAttribute("aria-label", label);
    select.required = Boolean(field.required || state.schema.required_fields?.includes(field.name));
    fieldLabel(wrapper, label, select.required);
    select.append(new Option(select.required ? "Choose an option" : "Optional", ""));
    const choices = Array.isArray(field.choices) ? field.choices : Object.values(field.choices ?? {});
    for (const choice of choices) {
      const value = typeof choice === "object" ? choice.value : choice;
      const label = optionLabels[field.name]?.[value] ?? (typeof choice === "object" ? choice.label ?? choice.value :
        field.name === "state" ? choice : readable(String(choice).toLowerCase()));
      if (value !== "") select.append(new Option(label, value));
    }
    wrapper.append(select);
    addFieldHelp(wrapper, select, field.name);
    return wrapper;
  }

  function addFieldHelp(wrapper, input, name) {
    if (!fieldHelp[name]) return;
    const hint = document.createElement("small");
    hint.className = "field-help";
    hint.id = "help-" + name;
    hint.textContent = fieldHelp[name];
    input.setAttribute("aria-describedby", hint.id);
    wrapper.append(hint);
  }

  function buildForm() {
    const numeric = state.schema.numeric_fields;
    const byName = new Map(numeric.map(field => [field.name, field]));
    get("loan-fields").replaceChildren(...loanFields.filter(name => byName.has(name)).map(name => numericField(byName.get(name))));
    get("credit-fields").replaceChildren(...creditFields.filter(name => byName.has(name)).map(name => numericField(byName.get(name))));
    get("category-fields").replaceChildren(...state.schema.categorical_fields.filter(field => visibleFieldNames.has(field.name)).map(categoryField));
    updateSubmitButton();
    updateComparisonControls();
  }

  function knownFields() {
    return [...state.schema.numeric_fields, ...state.schema.categorical_fields];
  }

  function visibleFields() {
    return knownFields().filter(field => visibleFieldNames.has(field.name));
  }

  function visibleInputs(inputs = {}) {
    return Object.fromEntries(Object.entries(inputs).filter(([name]) => visibleFieldNames.has(name)));
  }

  function knownInputs(inputs = {}) {
    return globalThis.CreditLensProfileImport.knownInputs(inputs, knownFields());
  }

  function updateProfileImportSummary() {
    const summary = get("profile-import-summary");
    if (!summary || !state.schema) return;
    const additional = knownFields().filter(field => !visibleFieldNames.has(field.name));
    const provided = additional.filter(field => {
      const value = state.profileInputs[field.name];
      return value != null && value !== "";
    });
    if (!provided.length) {
      summary.textContent = "Simplified profile: no additional bureau fields supplied. Missing optional values use the model’s training-time preprocessing.";
      return;
    }
    summary.textContent = "Full profile: " + provided.length + " additional field" +
      (provided.length === 1 ? "" : "s") + " retained (" +
      provided.map(field => labels[field.name] ?? field.label ?? readable(field.name)).join(", ") +
      "). Missing optional values use the model’s training-time preprocessing.";
  }

  function renderProfileImportFields() {
    const note = get("profile-import-fields");
    if (!note || !state.schema) return;
    const additional = knownFields().filter(field => !visibleFieldNames.has(field.name));
    note.textContent = additional.length
      ? "Additional fields accepted in a full profile: " + additional.map(field =>
        field.label ?? readable(field.name)).join(", ") + "."
      : "This service has no additional fields beyond the visible form.";
  }

  function visiblePrediction(prediction) {
    const result = {...prediction};
    if (Array.isArray(result.imputed_fields)) {
      result.imputed_fields = result.imputed_fields.filter(name => visibleFieldNames.has(name));
    }
    for (const key of ["out_of_range", "warnings"]) {
      if (Array.isArray(result[key])) {
        result[key] = result[key].filter(warning => !warning?.field || visibleFieldNames.has(warning.field));
      }
    }
    return result;
  }

  function exportRecord(record) {
    const result = {...record, inputs: knownInputs(record.inputs), prediction: record.prediction};
    if (record.validated_inputs) result.validated_inputs = knownInputs(record.validated_inputs);
    return result;
  }

  function dirtyResult() {
    resetComparison("Assessment changed. Use the current assessment again to start a new comparison.");
    if (!state.result) return;
    state.dirty = true;
    get("download-result").hidden = true;
    const note = get("stale-result");
    if (note) note.hidden = false;
  }

  function populate(profile) {
    state.profileInputs = knownInputs(profile);
    const inputs = visibleInputs(state.profileInputs);
    for (const field of visibleFields()) {
      get("input-" + field.name).value = inputs[field.name] ?? "";
    }
    get("profile-json").value = JSON.stringify(state.profileInputs, null, 2);
    setStatus("json-status", "");
    updateProfileImportSummary();
    dirtyResult();
  }

  function payloadFromForm() {
    // Null uses the backend's existing missing-value handling and saved model
    // preprocessing. Hidden fields never inherit example or imported values.
    const payload = globalThis.CreditLensProfileImport.payloadWithHiddenFields(
      knownFields(), visibleFieldNames, state.profileInputs,
    );
    for (const field of state.schema.numeric_fields.filter(field => visibleFieldNames.has(field.name))) {
      const input = get("input-" + field.name);
      if (input.value === "") continue;
      const value = input.valueAsNumber;
      if (!Number.isFinite(value)) throw new Error("Enter a valid number for " + (labels[field.name] ?? field.label ?? readable(field.name)) + ".");
      payload[field.name] = value;
    }
    for (const field of state.schema.categorical_fields.filter(field => visibleFieldNames.has(field.name))) {
      const value = get("input-" + field.name).value;
      if (value) payload[field.name] = value;
    }
    return payload;
  }

  function updateComparisonControls() {
    get("comparison-use-profile").disabled = !state.schema;
    get("comparison-fields").disabled = !comparison.baseline;
    get("comparison-run").disabled = !comparison.baseline || comparison.busy;
    get("comparison-run").textContent = comparison.busy ? "Comparing…" : "Compare scenarios";
    get("comparison-results").setAttribute("aria-busy", String(comparison.busy));
  }

  function invalidateComparison(message) {
    comparison.run++;
    comparison.controller?.abort();
    comparison.controller = null;
    comparison.busy = false;
    comparison.profiles = [];
    get("comparison-results").innerHTML = '<div class="tool-empty"><h2>See the differences side by side</h2><p>Compare your alternatives to see current decisions and model score changes here.</p></div>';
    setStatus("comparison-status", message);
    updateComparisonControls();
  }

  function resetComparison(message) {
    comparison.baseline = null;
    get("comparison-baseline").innerHTML = '<p>No profile selected yet. Complete the required assessment fields or load an example.</p>';
    invalidateComparison(state.schema ? message : "Connect to the service and choose your starting profile.");
  }

  function useComparisonProfile() {
    if (!state.schema) return;
    const form = get("assessment-form");
    if (!form.checkValidity()) {
      location.hash = "assessment";
      route();
      form.reportValidity();
      setStatus("form-status", "Complete the required fields before comparing scenarios.", true);
      return;
    }
    try {
      const profile = payloadFromForm();
      invalidateComparison("Starting profile selected. Review the alternatives, then compare.");
      comparison.baseline = {...profile};
      const region = optionLabels.state?.[profile.state] ?? profile.state;
      get("comparison-baseline").innerHTML = `<dl class="baseline-values">
        <div><dt>Requested amount</dt><dd>${escaped(dollars.format(profile.loan_amount))}</dd></div>
        <div><dt>Yearly income</dt><dd>${escaped(dollars.format(profile.annual_inc))}</dd></div>
        <div><dt>Debt-to-income</dt><dd>${escaped(Number(profile.dti_percent).toFixed(2))}%</dd></div>
        <div><dt>Application region</dt><dd>${escaped(region)}</dd></div></dl><p class="field-note">Other credit and application details stay the same across these scenarios.</p>`;
      for (const variant of ["a", "b"]) {
        for (const [shortName, fieldName] of Object.entries(scenarioFields)) {
          const input = get("scenario-" + variant + "-" + shortName);
          const field = state.schema.numeric_fields.find(item => item.name === fieldName);
          input.min = field.min ?? 0;
          input.max = field.max ?? 1e9;
          input.step = field.integer ? "1" : "any";
          const factor = variant === "a" ? 0.8 : 0.6;
          input.value = fieldName === "loan_amount"
            ? Math.max(Number(input.min), Math.round(profile.loan_amount * factor * 100) / 100)
            : profile[fieldName];
        }
      }
      updateComparisonControls();
    } catch (error) {
      setStatus("comparison-status", error.message, true);
    }
  }

  function scenarioProfile(variant) {
    const profile = {...comparison.baseline};
    for (const [shortName, fieldName] of Object.entries(scenarioFields)) {
      const input = get("scenario-" + variant + "-" + shortName);
      const value = input.valueAsNumber;
      if (!input.checkValidity() || !Number.isFinite(value)) {
        throw new Error("Enter a valid value for " + (labels[fieldName] ?? readable(fieldName)) + ".");
      }
      profile[fieldName] = value;
    }
    return profile;
  }

  function scoreChange(value, baseline) {
    const points = (value - baseline) * 100;
    if (Math.abs(points) < 0.005) return "No change";
    return (points > 0 ? "+" : "−") + Math.abs(points).toFixed(2) + " percentage points";
  }

  function renderComparison(profiles, results) {
    const baseline = profiles[0];
    const baselineScores = results[0].probabilities;
    const fieldNames = Object.values(scenarioFields);
    const titles = ["Current profile", "Alternative A", "Alternative B"];
    const cards = profiles.map((profile, index) => {
      const result = results[index];
      const decisions = finalDecisions(result.decisions);
      const scores = result.probabilities;
      const changed = fieldNames.filter(name => profile[name] !== baseline[name]);
      const numberValue = name => name === "dti_percent" ? Number(profile[name]).toFixed(2) + "%" : dollars.format(profile[name]);
      const notices = visiblePrediction(result).out_of_range ?? [];
      return `<article class="surface comparison-card ${index === 0 ? "comparison-current" : ""}">
        <span class="tool-kicker">${index === 0 ? "STARTING POINT" : "HYPOTHETICAL"}</span><h3>${titles[index]}</h3>
        <dl class="comparison-profile">${fieldNames.map(name => `<div><dt>${escaped(name === "loan_amount" ? "Requested amount" : name === "annual_inc" ? "Yearly income" : "Debt-to-income")}${changed.includes(name) ? '<span class="changed-label">Changed</span>' : ""}</dt><dd>${escaped(numberValue(name))}</dd></div>`).join("")}</dl>
        <div class="scenario-decisions"><div><span>Approval</span><strong class="decision-pill ${decisions.approval === "Yes" ? "yes" : "no"}">${escaped(decisions.approval)}</strong></div><div><span>Repayment</span><strong class="decision-pill ${decisions.repayment === "Yes" ? "yes" : "no"}">${escaped(decisions.repayment)}</strong></div></div>
        <dl class="scenario-scores"><div><dt>Approval model score</dt><dd>${percentage(scores.approval_probability)}</dd></div><div><dt>Default-risk model score</dt><dd>${percentage(scores.default_risk_probability)}</dd></div></dl>
        ${index ? `<div class="scenario-deltas"><p><strong>Approval score:</strong> ${scoreChange(scores.approval_probability, baselineScores.approval_probability)}</p><p><strong>Default-risk score:</strong> ${scoreChange(scores.default_risk_probability, baselineScores.default_risk_probability)}</p></div><p class="field-note">${changed.length ? changed.length + (changed.length === 1 ? " input changed." : " inputs changed.") : "Inputs match the current profile."}</p><button type="button" class="secondary" data-use-scenario="${index}">Use this profile in Assessment</button>` : '<p class="field-note">This starting profile was scored with the same assumptions as the alternatives.</p>'}
        ${decisions.approval === "No" ? '<p class="field-note">Repayment is No because approval is No.</p>' : ""}
        ${notices.length ? `<p class="scenario-notice">Review inputs outside the model’s observed training ranges: ${notices.map(item => escaped(labels[item.field] ?? readable(item.field))).join(", ")}.</p>` : ""}
      </article>`;
    }).join("");
    get("comparison-results").innerHTML = `<div class="comparison-results-heading"><h2>Your scenario comparison</h2><p>Changes are relative to the current profile. A higher default-risk score indicates greater estimated risk.</p></div><div class="comparison-cards" data-count="${profiles.length}">${cards}</div>`;
  }

  async function compareScenarios(event) {
    event.preventDefault();
    if (!state.schema || !comparison.baseline || comparison.busy) return;
    if (!get("comparison-form").reportValidity()) return;
    let profiles;
    try {
      profiles = [{...comparison.baseline}, scenarioProfile("a")];
      if (get("comparison-include-b").checked) profiles.push(scenarioProfile("b"));
    } catch (error) {
      setStatus("comparison-status", error.message, true);
      return;
    }
    invalidateComparison("Scoring the current profile and alternatives…");
    const run = comparison.run;
    const generation = state.generation;
    const base = apiBase;
    const modelId = state.schema.model_id;
    const controller = new AbortController();
    comparison.controller = controller;
    comparison.busy = true;
    updateComparisonControls();
    const pending = new Map();
    try {
      const results = await Promise.all(profiles.map(profile => {
        const key = base + "\n" + modelId + "\n" + JSON.stringify(profile);
        if (comparison.cache.has(key)) return comparison.cache.get(key);
        if (!pending.has(key)) pending.set(key, request("/predict", {
          method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(profile), signal: controller.signal
        }, base).then(result => {
          const scores = result.probabilities;
          if (!scores || ![scores.approval_probability, scores.default_risk_probability].every(value => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1)
              || ![result.decisions?.approval, result.decisions?.repayment].every(value => ["Yes", "No"].includes(value))) {
            throw new Error("The service returned an incomplete scenario result. Please reconnect and try again.");
          }
          if (modelId && result.model_id !== modelId) throw new Error("The model changed. Reconnect to the service before comparing again.");
          if (!controller.signal.aborted) {
            comparison.cache.set(key, result);
            if (comparison.cache.size > 24) comparison.cache.delete(comparison.cache.keys().next().value);
          }
          return result;
        }));
        return pending.get(key);
      }));
      if (run !== comparison.run || generation !== state.generation) return;
      comparison.profiles = profiles;
      renderComparison(profiles, results);
      setStatus("comparison-status", "Comparison ready. Your saved assessments have not been changed.");
    } catch (error) {
      controller.abort();
      if (run === comparison.run && generation === state.generation) {
        setStatus("comparison-status", error.message, true);
      }
    } finally {
      if (run === comparison.run && generation === state.generation) {
        comparison.busy = false;
        comparison.controller = null;
        updateComparisonControls();
      }
    }
  }

  function testMetric(model, key) {
    const test = model?.test ?? {};
    if (key === "precision") return test.precision ?? test.approval_precision ?? test.default_precision;
    if (key === "recall") return test.recall ?? test.approval_recall ?? test.default_recall;
    if (key === "f1") return test.f1 ?? test.approval_f1 ?? test.default_f1;
    return test[key];
  }

  function finalDecisions(decisions = {}) {
    return {...decisions, repayment: decisions.approval === "No" ? "No" : decisions.repayment};
  }

  function renderPrediction(response, record) {
    const decisions = finalDecisions(response.decisions);
    const probabilities = response.probabilities ?? {};
    const approval = Number(probabilities.approval_probability);
    const defaultRisk = Number(probabilities.default_risk_probability);
    const repayment = probabilities.repayment_likelihood ?? (Number.isFinite(defaultRisk) ? 1 - defaultRisk : null);
    const visibleResponse = visiblePrediction(response);
    const drivers = globalThis.CreditLensBrowserModel?.metadata?.global_importance ?? {};
    const riskBand = defaultRisk < 0.15 ? "Low" : defaultRisk < 0.3 ? "Medium" : "High";
    const rangeWarnings = visibleResponse.out_of_range ?? visibleResponse.warnings ?? [];
    const warnings = Array.isArray(rangeWarnings) ? rangeWarnings : [rangeWarnings];
    const noticeText = warning => {
      if (typeof warning === "string") return warning;
      if (warning.field && warning.training_min != null && warning.training_max != null) {
        const field = state.schema.numeric_fields.find(item => item.name === warning.field);
        const formatter = new Intl.NumberFormat("en-US", field?.unit === "USD"
          ? {style: "currency", currency: "USD", maximumFractionDigits: 2}
          : {maximumFractionDigits: 2});
        const label = labels[warning.field] ?? field?.label ?? readable(warning.field);
        return "Review " + label.toLowerCase() + " (" + formatter.format(warning.value) + ") before using these results.";
      }
      return warning.message ?? JSON.stringify(warning);
    };
    const prediction = (label, decision, risk) => `
      <div class="prediction ${risk ? "risk" : ""} ${decision === "No" ? "decision-no" : ""}"><span class="prediction-label">${label}</span><strong>${escaped(decision ?? "—")}</strong></div>`;
    get("assessment-result").innerHTML = `
      <p id="stale-result" class="result-stale" hidden>Profile changed. Run the assessment to update these results.</p>
      <div class="live-risk-heading"><span class="eyebrow">LIVE RISK SCORE</span><strong class="risk-score">${percentage(defaultRisk)}</strong><span class="risk-band risk-band-${riskBand.toLowerCase()}">${riskBand} historical default risk</span></div>
      <div class="prediction-grid">
        ${prediction("Approval", decisions.approval, false)}
        ${prediction("Repayment", decisions.repayment, true)}
      </div>
      <div class="probability-cards">
        <div><span>Approval probability</span><strong>${percentage(approval)}</strong></div>
        <div><span>Repayment likelihood</span><strong>${percentage(Number(repayment))}</strong></div>
      </div>
      <section class="driver-card"><h3>Key model drivers</h3><p>Global model feature importance—not an individual explanation or causal effect.</p>
        <ul>${(drivers.repayment_risk ?? []).slice(0, 4).map(item =>
          `<li><span>${escaped(labels[item.name] ?? readable(item.name))}</span><b>${percentage(item.importance)}</b></li>`).join("")}</ul>
      </section>
      ${decisions.approval === "No" ? '<p class="result-note">Repayment is shown as No because the loan was not approved.</p>' : ""}
      <details class="probability-details"><summary>View probability details</summary>
        <dl class="probability-values">
          <div><dt>Approval probability</dt><dd>${percentage(approval)}</dd></div>
          <div><dt>Repayment likelihood</dt><dd>${percentage(Number(repayment))}</dd></div>
          <div><dt>Default risk</dt><dd>${percentage(defaultRisk)}</dd></div>
        </dl>
      </details>
      ${warnings.filter(Boolean).length ? `<div class="imputation"><strong>Input notices</strong>${warnings.filter(Boolean).map(warning => `<p>${escaped(noticeText(warning))}</p>`).join("")}</div>` : ""}
      ${record ? `<div class="saved-record"><strong>Assessment saved</strong><span>${escaped(savedDate(record.created_at))}</span><code>${escaped(record.id)}</code><a href="#history">View saved assessments</a></div>` : ""}`;
    get("download-result").hidden = false;
    if (record) updateDashboardRevisionTimeline(record.id);
  }

  async function updateDashboardRevisionTimeline(id) {
    const status = get("dashboard-revision-status");
    const list = get("dashboard-revision-list");
    if (!status || !list) return;
    list.replaceChildren();
    status.textContent = "Loading saved revisions…";
    try {
      const response = await request("/api/assessments/" + encodeURIComponent(id) + "/revisions",
        {headers: storageHeaders()});
      const revisions = response.revisions ?? [];
      status.textContent = revisions.length
        ? revisions.length + (revisions.length === 1 ? " saved revision." : " saved revisions.")
        : "No revisions are available.";
      for (const revision of revisions) {
        const item = document.createElement("li");
        item.innerHTML = `<strong>Revision ${Number(revision.revision_number)}</strong><time datetime="${escaped(revision.created_at)}">${escaped(savedDate(revision.created_at))}</time><span>Approval ${escaped(revision.prediction?.decisions?.approval ?? "—")} · ${percentage(revision.prediction?.probabilities?.approval_probability)}</span>`;
        list.append(item);
      }
    } catch (error) {
      status.textContent = error.message;
      status.dataset.error = "true";
    }
  }

  function recordInputValue(name, value) {
    if (value == null || value === "") return "Not provided";
    const option = optionLabels[name]?.[value];
    if (option != null) return option;
    if ((name === "loan_amount" || name === "annual_inc") && Number.isFinite(Number(value))) {
      return new Intl.NumberFormat("en-US", {
        style: "currency", currency: "USD", maximumFractionDigits: 2
      }).format(Number(value));
    }
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if (Array.isArray(value)) return value.join(", ");
    return typeof value === "object" ? JSON.stringify(value) : String(value);
  }

  function renderRecordPreview(record) {
    const prediction = record.prediction ?? {};
    const decisions = finalDecisions(prediction.decisions);
    const probabilities = prediction.probabilities ?? {};
    const inputs = record.inputs && typeof record.inputs === "object" && !Array.isArray(record.inputs)
      ? record.inputs : {};
    const fieldMarkup = names => names.filter(name => Object.hasOwn(inputs, name)).map(name => `
      <div><dt>${escaped(labels[name] ?? readable(name))}</dt><dd>${escaped(recordInputValue(name, inputs[name]))}</dd></div>
    `).join("");
    const fieldGroup = (title, names) => {
      const fields = names.filter(name => Object.hasOwn(inputs, name));
      if (!fields.length) return "";
      const list = `<dl class="record-field-list">${fieldMarkup(fields)}</dl>`;
      return `<section class="record-field-group"><h4>${escaped(title)}</h4>${list}</section>`;
    };
    const fieldGroups = [
      fieldGroup("Loan & income", loanFields),
      fieldGroup("Credit profile", creditFields),
      fieldGroup("Application details", applicationFields),
    ].join("");
    get("record-dialog-content").innerHTML = `
      <div class="record-preview-meta">
        <div><span>Saved</span><time datetime="${escaped(record.created_at)}">${escaped(savedDate(record.created_at))}</time></div>
        <code aria-label="Assessment ID">${escaped(record.id)}</code>
      </div>
      <section class="record-preview-outcome" aria-label="Saved assessment decisions">
        <div class="record-preview-section-heading"><p class="eyebrow">MODEL RESULT</p><h3>Decision summary</h3></div>
        <div class="prediction-grid">
          <div class="prediction ${decisions.approval === "No" ? "decision-no" : ""}"><span class="prediction-label">Approval</span><strong>${escaped(decisions.approval ?? "—")}</strong></div>
          <div class="prediction risk ${decisions.repayment === "No" ? "decision-no" : ""}"><span class="prediction-label">Repayment</span><strong>${escaped(decisions.repayment ?? "—")}</strong></div>
        </div>
        ${decisions.approval === "No" ? '<p class="result-note">Repayment is shown as No because the loan was not approved.</p>' : ""}
      </section>
      <details class="probability-details"><summary>View probability details</summary>
        <dl class="probability-values">
          <div><dt>Approval probability</dt><dd>${percentage(probabilities.approval_probability)}</dd></div>
          <div><dt>Repayment likelihood</dt><dd>${percentage(probabilities.repayment_likelihood)}</dd></div>
          <div><dt>Default risk</dt><dd>${percentage(probabilities.default_risk_probability)}</dd></div>
        </dl>
      </details>
      <section class="record-preview-inputs" aria-labelledby="record-preview-inputs-title">
        <div class="record-preview-section-heading"><p class="eyebrow">APPLICANT PROFILE</p><h3 id="record-preview-inputs-title">Submitted details</h3></div>
        ${fieldGroups ? `<div class="record-field-groups">${fieldGroups}</div>` : "<p>No submitted input details are available.</p>"}
      </section>
      <details class="record-revisions" id="record-revision-history">
        <summary>View revision history</summary>
        <p id="record-revision-status" role="status">Loading revisions…</p>
      </details>`;
  }

  async function loadRevisionHistory(id, base = apiBase) {
    const status = get("record-revision-status");
    try {
      const response = await request("/api/assessments/" + encodeURIComponent(id) + "/revisions",
        {headers: storageHeaders(base)}, base);
      if (!status) return;
      const revisions = response.revisions ?? [];
      status.textContent = revisions.length
        ? revisions.length + (revisions.length === 1 ? " saved revision." : " saved revisions.")
        : "No revisions are available.";
      if (!revisions.length) return;
      const list = document.createElement("ol");
      list.className = "revision-list";
      for (const revision of revisions) {
        const item = document.createElement("li");
        const probability = revision.prediction?.probabilities?.approval_probability;
        item.innerHTML = `<strong>Revision ${Number(revision.revision_number)}</strong><time datetime="${escaped(revision.created_at)}">${escaped(savedDate(revision.created_at))}</time><span>Approval: ${escaped(revision.prediction?.decisions?.approval ?? "—")}${Number.isFinite(Number(probability)) ? " · " + percentage(probability) : ""}</span>`;
        list.append(item);
      }
      status.replaceWith(list);
    } catch (error) {
      if (status) {
        status.textContent = error.message;
        status.dataset.error = "true";
      }
    }
  }

  function confusion(model) {
    const value = model?.test?.confusion_matrix;
    if (Array.isArray(value) && Array.isArray(value[0])) return {tn: value[0][0], fp: value[0][1], fn: value[1][0], tp: value[1][1]};
    if (value && typeof value === "object" && value.tp != null) return value;
    const test = model?.test;
    return test?.tp != null ? {tn: test.tn, fp: test.fp, fn: test.fn, tp: test.tp} : null;
  }

  function metricCard(model, approval) {
    if (!model) return '<section class="surface"><p>Model metrics are unavailable.</p></section>';
    const matrix = confusion(model);
    const values = [
      ["Test accuracy", testMetric(model, "accuracy")],
      ["Balanced accuracy", testMetric(model, "balanced_accuracy")],
      [approval ? "Approval precision" : "Default precision", testMetric(model, "precision")],
      [approval ? "Approval recall" : "Default recall", testMetric(model, "recall")],
    ];
    const positive = approval ? "Historically accepted" : "Observed default";
    const negative = approval ? "Historically rejected" : "Fully paid";
    const total = matrix ? Object.values(matrix).reduce((sum, value) => sum + value, 0) : model.test?.n;
    const baseline = matrix && total ? (matrix.tn + matrix.fp) / total : null;
    return `<section class="surface metric-card"><span class="model-label ${approval ? "" : "blue"}">${approval ? "HISTORICAL APPROVAL" : "REPAYMENT RISK"}</span>
      <h2>${escaped(model.algorithm ?? "Classifier")}</h2><p>${approval ? "Positive class · historical acceptance" : "Positive class · charged off or default"}</p>
      <div class="metric-values">${values.map(([label, value]) => `<div><strong>${percentage(value)}</strong><span>${label}</span></div>`).join("")}</div>
      <div class="metric-subhead"><span>Fixed validation cutoff</span><strong>${percentage(model.threshold)}</strong></div>
      ${model.threshold_selection ? `<p class="field-note">${escaped(model.threshold_selection)}</p>` : ""}
      <div class="metric-subhead"><span>ROC-AUC</span><strong>${Number.isFinite(Number(model.test?.roc_auc)) ? Number(model.test.roc_auc).toFixed(3) : "—"}</strong></div>
      <div class="metric-subhead"><span>F1 · positive class</span><strong>${percentage(testMetric(model, "f1"))}</strong></div>
      ${baseline != null ? `<div class="metric-subhead"><span>Always-${approval ? "reject" : "repaid"} accuracy</span><strong>${percentage(baseline)}</strong></div>` : ""}
      ${matrix ? `<div class="table-wrap" tabindex="0" role="region" aria-label="${approval ? "Approval" : "Default"} confusion matrix"><table><thead><tr><th>Actual / predicted</th><th>Positive</th><th>Negative</th></tr></thead><tbody><tr><th>${positive}</th><td>${count(matrix.tp)} TP</td><td>${count(matrix.fn)} FN</td></tr><tr><th>${negative}</th><td>${count(matrix.fp)} FP</td><td>${count(matrix.tn)} TN</td></tr></tbody></table></div>` : ""}
      <p class="field-note">${count(total)} held-out test records.</p></section>`;
  }

  function protocolText(metrics) {
    const protocol = metrics.evaluation_protocol;
    return typeof protocol === "string" ? protocol : protocol?.description ?? protocol?.name ??
      (protocol?.type ? protocol.type + (protocol.date_range ? " · " + protocol.date_range : "") :
        "Seeded stratified random split with validation-selected cutoffs.");
  }

  function renderMetrics() {
    const metrics = state.metrics;
    const models = metrics.current_models ?? {};
    const approval = models.approval;
    const risk = models.repayment_risk;
    const recall = testMetric(risk, "recall");
    const notes = Array.isArray(metrics.limitations) ? metrics.limitations : [];
    get("metrics-content").innerHTML = `<div class="metrics-grid">${metricCard(approval, true)}${metricCard(risk, false)}</div>
      ${recall != null ? `<p class="attention"><strong>Default detection at the current cutoff</strong> · ${percentage(recall)} of observed defaults were flagged in the test cohort. Read overall accuracy alongside this detection rate.</p>` : ""}
      <section class="surface data-section"><h2>Evaluation protocol</h2><p>${escaped(protocolText(metrics))}</p>
      ${metrics.evaluation_protocol?.holdout_reuse ? `<p>${escaped(metrics.evaluation_protocol.holdout_reuse)}</p>` : ""}
      ${notes.length ? `<ul class="details-list">${notes.map(note => `<li>${escaped(typeof note === "string" ? note : note.description ?? JSON.stringify(note))}</li>`).join("")}</ul>` : ""}</section>`;
    const benchmarkNote = get("benchmark-note");
    const holdoutReuse = metrics.evaluation_protocol?.holdout_reuse;
    benchmarkNote.textContent = typeof holdoutReuse === "string" ? holdoutReuse : "";
    benchmarkNote.hidden = !benchmarkNote.textContent;
    const accuracy = metrics.current_test_accuracy_percent ?? {};
    const approvedAccuracy = approval?.test?.accuracy ?? (accuracy.approval != null ? accuracy.approval / 100 : null);
    const riskAccuracy = risk?.test?.accuracy ?? (accuracy.repayment_risk != null ? accuracy.repayment_risk / 100 : null);
    get("summary-cards").innerHTML = [
      ["Approval test accuracy", percentage(approvedAccuracy), escaped(approval?.algorithm ?? "Current classifier")],
      ["Repayment test accuracy", percentage(riskAccuracy), escaped(risk?.algorithm ?? "Current classifier")],
      ["Training data", "Lending Club", "Real historical records · USD"],
    ].map(([label, value, note]) => `<div class="summary-card"><span>${label}</span><strong>${value}</strong><p>${note}</p></div>`).join("");
    const context = [];
    const approvalBalanced = testMetric(approval, "balanced_accuracy");
    const riskBalanced = testMetric(risk, "balanced_accuracy");
    if (approvalBalanced != null) context.push("Approval balanced accuracy: " + percentage(approvalBalanced) + ".");
    if (riskBalanced != null) context.push("Repayment balanced accuracy: " + percentage(riskBalanced) + ".");
    context.push("These scores evaluate each model independently, before the application’s approval-to-repayment rule. The percentages in an assessment are individual estimates.");
    get("performance-context").textContent = context.join(" ");
    renderDataset();
    if (aboutSections.has(location.hash.slice(1))) route();
  }

  function renderDataset() {
    const dataset = state.metrics?.dataset ?? {};
    const provenance = state.metrics?.source ?? {};
    const source = dataset.cleaned_source_rows ?? provenance.cleaned_source_records;
    const quarter = dataset.quarter_rows ?? provenance.quarter_approval_records;
    const resolved = dataset.risk_resolved_rows ?? provenance.quarter_resolved_accepted_records;
    const model = state.metrics?.current_models ?? {};
    const dataRows = [
      ["Source", dataset.source_name ?? provenance.dataset ?? "Lending Club accepted and rejected archives"],
      ["Currency", "US dollars (USD)"],
      ["Approval inputs", "Requested amount · debt-to-income · state"],
      ["Repayment inputs", state.schema ? state.schema.numeric_fields.length + " numeric + " + state.schema.categorical_fields.length + " categorical fields" : "Application-time credit and bureau fields"],
      ["Approval fitted rows", count(model.approval?.fit_rows ?? model.approval?.train_rows ?? dataset.approval_fit_rows)],
      ["Repayment fitted rows", count(model.repayment_risk?.fit_rows ?? model.repayment_risk?.train_rows ?? dataset.risk_fit_rows)],
    ];
    get("dataset-content").innerHTML = `<div class="data-cards">${[[source, "Cleaned source records"], [quarter, "Records in the quarter sample"], [resolved, "Resolved loans in the risk cohort"]].map(([value, label]) => `<div class="surface"><strong>${count(value)}</strong><p>${label}</p></div>`).join("")}</div>
      <section class="surface data-section"><h2>The current model datasets</h2><ul class="details-list">${dataRows.filter(([, value]) => value !== "—").map(([label, value]) => `<li><span>${label}</span><strong>${escaped(value)}</strong></li>`).join("")}</ul></section>
      <div class="method-grid"><section class="surface"><h2>Historical approval target</h2><p>Accepted records have approval label 1. Rejected applications have label 0. The original class mix is retained for the current assessment models.</p><p>Credit-score fields and employment length are excluded from the approval model because their measurement differs between the two archives.</p></section>
      <section class="surface"><h2>Repayment target</h2><p>Among accepted loans, Fully Paid maps to default 0. Charged Off and Default map to default 1. Unresolved statuses have no final outcome and are excluded from this target.</p><p>Repayment labels are available only for accepted loans.</p></section></div>`;
  }

  function configurePersistence(health) {
    state.persistence = health?.persistence ?? {configured: false, available: false};
    state.sharedRecords = Boolean(health?.shared_records_management_enabled);
    let identity;
    try {
      identity = clientIdentity();
    } catch (error) {
      state.persistence = {...state.persistence, available: false};
      get("storage-title").textContent = "Browser access unavailable";
      setStatus("storage-status", error.message, true);
      get("retry-storage").hidden = false;
      updateSubmitButton();
      return;
    }
    const available = state.persistence.configured && state.persistence.available;
    get("storage-title").textContent = available
      ? state.browserMode ? "Saved in this browser" : "Ready to save"
      : "Saving unavailable";
    setStatus("storage-status", available
      ? state.browserMode
        ? "Assessments and revision snapshots are stored in this browser only. Export a JSON backup to move them."
        : "Your profile and results will be saved with each assessment."
      : localApi() ? localStartupMessage : state.persistence.configured
        ? "The saving service could not be reached. Retry the connection to continue."
        : "Assessment storage is not configured. You can still predict, but results will not be saved.", !available);
    showLocalWorkspaceLink(!state.browserMode && !available && localApi());
    get("storage-status").closest(".storage-banner").dataset.available = String(available);
    get("retry-storage").hidden = Boolean(available);
    get("history-access-note").textContent = state.sharedRecords
      ? state.browserMode
        ? "These records are stored in this browser’s localStorage. Anyone using this browser profile can access them; use sample data only and export a JSON backup."
        : "All records in this local demo are shared with anyone using this computer. Use sample data only."
      : identity.persistent
        ? "This browser’s access key keeps its records separate. Clearing browser storage removes access to this history."
        : "Browser storage is blocked. Records are saved in MySQL, but you can reopen them here only while this page stays open. Download each record to keep a copy.";
    if (!available) {
      setStatus("history-status", "Assessment storage must be available before saved assessments can be loaded.", true);
      get("history-pagination").hidden = true;
    }
    updateSubmitButton();
  }

  async function loadHistory(offset = 0) {
    if (!canSave()) {
      setStatus("history-status", "Assessment storage must be available to view saved assessments.", true);
      return;
    }
    const generation = state.generation;
    const historyGeneration = ++state.historyGeneration;
    const base = apiBase;
    setStatus("history-status", "Loading saved assessments…");
    get("refresh-history").disabled = true;
    get("history-content").setAttribute("aria-busy", "true");
    try {
      const response = await request("/api/assessments?limit=" + state.historyLimit + "&offset=" + offset,
        {headers: storageHeaders(base)}, base);
      if (generation !== state.generation || historyGeneration !== state.historyGeneration) return;
      if (!Array.isArray(response.items)) throw new Error("The API returned an unreadable assessment history.");
      // Also apply the workflow rule to records returned by older services.
      response.items = response.items.map(item => ({...item, decisions: finalDecisions(item.decisions)}));
      state.historyOffset = offset;
      state.historyTotal = Number(response.total) || 0;
      get("history-total").textContent = count(state.historyTotal) + (state.historyTotal === 1 ? " record" : " records");
      get("history-content").innerHTML = response.items.length ? `<div class="table-wrap history-table" tabindex="0" role="region" aria-label="Saved assessment records"><table><thead><tr><th>Saved</th><th>Requested amount</th><th>State</th><th>Approval</th><th>Repayment</th><th>Actions</th></tr></thead><tbody>${response.items.map(item => `<tr><td data-label="Saved"><time datetime="${escaped(item.created_at)}">${escaped(savedDate(item.created_at))}</time><small>${escaped(item.id)}</small></td><td data-label="Requested amount">${Number.isFinite(Number(item.loan_amount)) && item.loan_amount != null ? escaped(new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 2}).format(item.loan_amount)) : "—"}</td><td data-label="State">${escaped(item.state ?? "—")}</td><td data-label="Approval"><span class="decision-pill ${item.decisions?.approval === "Yes" ? "yes" : "no"}">${escaped(item.decisions?.approval ?? "—")}</span></td><td data-label="Repayment"><span class="decision-pill ${item.decisions?.repayment === "Yes" ? "yes" : "no"}">${escaped(item.decisions?.repayment ?? "—")}</span></td><td data-label="Actions"><div class="record-actions"><button type="button" class="secondary" data-record-action="read" data-record-id="${escaped(item.id)}">Read</button><button type="button" class="secondary" data-record-action="edit" data-record-id="${escaped(item.id)}">Edit</button><button type="button" class="secondary delete-record" data-record-action="delete" data-record-id="${escaped(item.id)}">Delete</button></div></td></tr>`).join("")}</tbody></table></div>` : '<div class="empty-history"><h3>No saved assessments yet</h3><p>Create an assessment to add the first record to browser storage.</p><a href="#assessment">Create an assessment</a></div>';
      setStatus("history-status", response.items.length
        ? "Showing " + (offset + 1) + "–" + (offset + response.items.length) + " of " + count(state.historyTotal) + " records."
        : "Your saved records will appear here.");
      get("history-pagination").hidden = state.historyTotal <= state.historyLimit;
      get("history-previous").disabled = offset === 0;
      get("history-next").disabled = offset + state.historyLimit >= state.historyTotal;
      get("history-page").textContent = "Page " + (Math.floor(offset / state.historyLimit) + 1) + " of " + Math.max(1, Math.ceil(state.historyTotal / state.historyLimit));
    } catch (error) {
      if (generation === state.generation && historyGeneration === state.historyGeneration) {
        setStatus("history-status", error.message, true);
        get("history-pagination").hidden = true;
      }
    } finally {
      if (generation === state.generation && historyGeneration === state.historyGeneration) {
        get("refresh-history").disabled = false;
        get("history-content").removeAttribute("aria-busy");
      }
    }
  }

  async function readRecord(id, button) {
    const generation = state.generation;
    const base = apiBase;
    button.disabled = true;
    setStatus("history-status", "Loading saved assessment details…");
    try {
      const record = await request("/api/assessments/" + encodeURIComponent(id), {headers: storageHeaders(base)}, base);
      if (generation !== state.generation) return;
      renderRecordPreview(record);
      const dialog = get("record-dialog");
      if (!dialog.open) dialog.showModal();
      loadRevisionHistory(id, base);
      updateDashboardRevisionTimeline(id);
      setStatus("history-status", "Assessment details opened.");
    } catch (error) {
      if (generation === state.generation) setStatus("history-status", error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function editRecord(id, button) {
    const generation = state.generation;
    const base = apiBase;
    button.disabled = true;
    setStatus("history-status", "Loading assessment for editing…");
    try {
      const record = await request("/api/assessments/" + encodeURIComponent(id), {headers: storageHeaders(base)}, base);
      if (generation !== state.generation) return;
      populate(record.inputs);
      state.record = record;
      state.result = record.prediction;
      state.payload = record.inputs;
      state.dirty = false;
      state.pending = null;
      state.editingId = id;
      updateSubmitButton();
      renderPrediction(record.prediction, record);
      setStatus("form-status", "Editing this saved assessment. Update and save replaces this record; use Create assessment to add a new one.");
      location.hash = "assessment";
      get("assessment-result").scrollIntoView({behavior: "smooth", block: "start"});
    } catch (error) {
      if (generation === state.generation) setStatus("history-status", error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function connect(base, {browserDemo = false} = {}) {
    const generation = ++state.generation;
    apiBase = base.replace(/\/+$/, "");
    state.browserMode = browserDemo;
    if (browserDemo) {
      if (!globalThis.CreditLensBrowserModel || !globalThis.CreditLensBrowserRuntime) {
        throw new Error("The generated browser model or local-storage adapter did not load.");
      }
      browserRuntime = globalThis.CreditLensBrowserRuntime.createBrowserRuntime(globalThis.CreditLensBrowserModel);
    } else {
      browserRuntime = null;
    }
    get("history-data-actions").hidden = !browserDemo;
    state.schema = null;
    state.persistence = null;
    state.sharedRecords = false;
    state.editingId = null;
    state.submitting = false;
    state.pending = null;
    state.historyOffset = 0;
    state.historyTotal = 0;
    state.historyGeneration++;
    comparison.cache.clear();
    get("history-content").replaceChildren();
    get("history-total").textContent = "";
    get("history-pagination").hidden = true;
    dirtyResult();
    get("api-docs").href = (browserDemo ? vercelApi : apiBase) + "/docs";
    connection("loading", "Connecting…");
    get("submit-assessment").disabled = true;
    const results = await Promise.allSettled([
      request("/schema", {}, apiBase), request("/metrics", {}, apiBase), request("/example", {}, apiBase), request("/health", {}, apiBase)
    ]);
    if (generation !== state.generation) return;
    const [schema, metrics, example, health] = results;
    if (schema.status === "fulfilled" && Array.isArray(schema.value.numeric_fields) && Array.isArray(schema.value.categorical_fields)) {
      state.schema = schema.value;
      buildForm();
      renderProfileImportFields();
      updateProfileImportSummary();
      connection("connected", browserDemo ? "Browser Demo Mode" : localApi(apiBase) ? "Live Local API" : "Live API");
      setStatus("form-status", "");
      state.example = example.status === "fulfilled" ? example.value.inputs ?? example.value : null;
      if (state.example) {
        populate(state.example);
        setStatus("form-status", "Example profile loaded. Review the values and run the assessment.");
      }
      configurePersistence(health.status === "fulfilled" ? health.value : null);
      if (location.hash === "#history" && canSave()) loadHistory(0);
    } else {
      const message = schema.status === "rejected" ? schema.reason.message : "The connected API does not expose the expected input schema.";
      connection("error", "Service unavailable");
      setStatus("form-status", message, true);
      configurePersistence(null);
    }
    if (metrics.status === "fulfilled") {
      state.metrics = metrics.value;
      renderMetrics();
    } else {
      get("metrics-content").innerHTML = `<section class="surface"><p class="error-message">${escaped(metrics.reason.message)}</p></section>`;
      get("dataset-content").innerHTML = '<section class="surface"><p>Dataset details are unavailable until the model API connects.</p></section>';
      get("performance-context").textContent = "Performance information is unavailable until the service reconnects.";
    }
  }

  get("assessment-form").addEventListener("input", dirtyResult);
  get("assessment-form").addEventListener("change", dirtyResult);
  get("assessment-form").onsubmit = async event => {
    event.preventDefault();
    if (!state.schema || state.submitting) return;
    const saveAssessment = canSave();
    if (state.editingId && !saveAssessment) {
      setStatus("form-status", "Assessment storage is unavailable, so this saved record cannot be updated.", true);
      return;
    }
    state.submitting = true;
    updateSubmitButton();
    const generation = state.generation;
    const base = apiBase;
    const editingId = state.editingId;
    setStatus("form-status", editingId
      ? "Updating and rescoring this saved assessment…"
      : saveAssessment ? "Assessing the profile and saving your results…" : "Getting a prediction from the API…");
    try {
      const payload = payloadFromForm();
      const key = base + "\n" + JSON.stringify(payload);
      if (saveAssessment && state.pending?.key !== key) state.pending = {key, id: assessmentId()};
      const response = editingId
        ? await request("/api/assessments/" + encodeURIComponent(editingId), {
          method: "PUT", headers: storageHeaders(base), body: JSON.stringify({inputs: payload})
        }, base)
        : saveAssessment ? await request("/api/assessments", {
          method: "POST", headers: storageHeaders(base),
          body: JSON.stringify({assessment_id: state.pending.id, inputs: payload})
        }, base) : await request("/predict", {
          method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
        }, base);
      if (generation !== state.generation) return;
      if (saveAssessment && (!response.id || !response.prediction)) {
        throw new Error("The API did not confirm a saved assessment. Retry to check the same record.");
      }
      const prediction = saveAssessment ? response.prediction : response;
      state.record = saveAssessment ? response : null;
      state.result = prediction;
      state.payload = saveAssessment ? response.inputs : payload;
      state.pending = null;
      state.editingId = null;
      state.dirty = false;
      updateSubmitButton();
      renderPrediction(prediction, saveAssessment ? response : null);
      try {
        if (JSON.stringify(payloadFromForm()) !== JSON.stringify(payload)) dirtyResult();
      } catch (_) {
        dirtyResult();
      }
      setStatus("form-status", editingId
        ? "Existing assessment updated and rescored."
        : saveAssessment
          ? "Assessment complete. Your profile and results have been saved."
          : "Prediction complete. Assessment storage is unavailable, so this result was not saved.");
      if (location.hash === "#history") loadHistory(0);
    } catch (error) {
      if (generation === state.generation) {
        setStatus("form-status", error.message, true);
        if (error.status === 503) configurePersistence({persistence: {...state.persistence, available: false}});
      }
    } finally {
      if (generation === state.generation) {
        state.submitting = false;
        updateSubmitButton();
      }
    }
  };
  get("load-example").onclick = async () => {
    try {
      if (!state.schema) throw new Error("Connect to the assessment service before loading an example.");
      if (!state.example) state.example = await request("/example").then(value => value.inputs ?? value);
      populate(state.example);
      setStatus("form-status", "Example profile loaded. Review the values and run the assessment.");
    } catch (error) {
      setStatus("form-status", error.message, true);
    }
  };
  get("clear-form").onclick = () => {
    if (!state.schema) return;
    for (const field of visibleFields()) get("input-" + field.name).value = "";
    state.profileInputs = {};
    get("profile-json").value = "";
    updateProfileImportSummary();
    setStatus("form-status", state.editingId
      ? "Editing this saved assessment. Fill its required fields, then Update and save; use Create assessment for a separate record."
      : "Profile cleared. Complete the required fields or load an example.");
    setStatus("json-status", "");
    dirtyResult();
    get("input-loan_amount").focus();
  };
  get("apply-json").onclick = () => {
    try {
      if (!state.schema) throw new Error("Connect to the assessment service before loading a profile.");
      const value = JSON.parse(get("profile-json").value);
      if (!value || Array.isArray(value) || typeof value !== "object") throw new Error("Use one JSON object containing the applicant fields.");
      const names = new Set(knownFields().map(field => field.name));
      const unknown = Object.keys(value).filter(name => !names.has(name));
      if (unknown.length) throw new Error("Unknown fields · " + unknown.join(", "));
      for (const field of state.schema.numeric_fields) {
        if (value[field.name] != null && (typeof value[field.name] !== "number" || !Number.isFinite(value[field.name]))) {
          throw new Error("Use a number for " + (labels[field.name] ?? readable(field.name)) + ".");
        }
        if (value[field.name] != null &&
            ((field.min != null && value[field.name] < field.min) ||
             (field.max != null && value[field.name] > field.max) ||
             (field.integer && !Number.isInteger(value[field.name])))) {
          throw new Error("Enter a value within the allowed range for " +
            (labels[field.name] ?? field.label ?? readable(field.name)) + ".");
        }
      }
      for (const field of state.schema.categorical_fields) {
        const choices = Array.isArray(field.choices) ? field.choices : Object.values(field.choices ?? {});
        if (value[field.name] != null) {
          const match = choices.find(choice => {
            const candidate = typeof choice === "object" ? choice.value : choice;
            return typeof value[field.name] === "string" &&
              String(candidate).trim().toLowerCase() === value[field.name].trim().toLowerCase();
          });
          if (!match) throw new Error("Choose a valid value for " + (labels[field.name] ?? readable(field.name)) + ".");
          value[field.name] = typeof match === "object" ? match.value : match;
        }
      }
      populate(value);
      setStatus("json-status", "Profile applied. Review the visible fields before running the assessment.");
    } catch (error) {
      setStatus("json-status", error instanceof SyntaxError ? "Enter valid JSON with double-quoted field names." : error.message, true);
    }
  };
  get("retry-storage").onclick = async () => {
    const generation = state.generation;
    get("retry-storage").disabled = true;
    setStatus("storage-status", "Checking the saving connection…");
    try {
      if (!state.schema) {
        await connect(apiBase);
        return;
      }
      const health = await request("/health");
      if (generation !== state.generation) return;
      configurePersistence(health);
      if (canSave() && location.hash === "#history") loadHistory(0);
    } catch (error) {
      if (generation === state.generation) setStatus("storage-status", error.message, true);
    } finally {
      get("retry-storage").disabled = false;
    }
  };
  get("refresh-history").onclick = () => loadHistory(0);
  get("export-browser-records").onclick = async () => {
    try {
      if (!browserRuntime) throw new Error("Export is available in Browser Demo Mode.");
      const backup = await browserRuntime.exportRecords();
      const url = URL.createObjectURL(new Blob([JSON.stringify(backup, null, 2)], {type: "application/json"}));
      const link = document.createElement("a");
      link.href = url;
      link.download = "credit-lens-browser-records.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setStatus("history-status", "Browser records and revision history exported.");
    } catch (error) {
      setStatus("history-status", error.message, true);
    }
  };
  get("import-browser-records").onchange = async event => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      if (!browserRuntime) throw new Error("Import is available in Browser Demo Mode.");
      const count = await browserRuntime.importRecords(JSON.parse(await file.text()));
      setStatus("history-status", count + (count === 1 ? " assessment imported." : " assessments imported."));
      await loadHistory(0);
    } catch (error) {
      setStatus("history-status", error instanceof SyntaxError
        ? "The selected file is not valid JSON."
        : error.message, true);
    } finally {
      event.target.value = "";
    }
  };
  get("load-preset-small").onclick = () => loadIllustrativePreset("small");
  get("load-preset-large").onclick = () => loadIllustrativePreset("large");
  async function loadIllustrativePreset(kind) {
    if (!state.schema) {
      setStatus("form-status", "Connect to the assessment service before loading a preset.", true);
      return;
    }
    try {
      if (!state.example) state.example = await request("/example").then(value => value.inputs ?? value);
    } catch (error) {
      setStatus("form-status", error.message, true);
      return;
    }
    const profile = {...state.example};
    const dtiField = knownFields().find(field => /^dti(?:_|$)/i.test(field.name));
    if (kind === "small") {
      profile.loan_amount = 5000;
      profile.annual_inc = 72000;
    } else {
      profile.loan_amount = 20000;
      profile.annual_inc = 120000;
    }
    if (dtiField) profile[dtiField.name] = kind === "small" ? 12 : 18;
    populate(profile);
    setStatus("form-status", "Illustrative preset loaded. Review the values before assessment.");
  }
  get("mini-planner-form").onsubmit = event => {
    event.preventDefault();
    const amount = get("mini-planner-amount").valueAsNumber;
    const rate = get("mini-planner-rate").valueAsNumber / 1200;
    const months = get("mini-planner-term").valueAsNumber;
    if (![amount, rate, months].every(Number.isFinite) || amount <= 0 || months < 1) {
      setStatus("mini-planner-result", "Enter a positive amount, a valid rate and a term in months.", true);
      return;
    }
    const monthly = rate === 0 ? amount / months : amount * rate / (1 - (1 + rate) ** -months);
    setStatus("mini-planner-result", "Estimated payment: " + new Intl.NumberFormat("en-US", {
      style: "currency", currency: "USD", maximumFractionDigits: 2,
    }).format(monthly) + " per month. Fixed-rate estimate; excludes fees and other charges.");
  };
  get("project-map-open").onclick = () => get("project-map-dialog").showModal();
  get("project-map-close").onclick = () => get("project-map-dialog").close();
  get("project-map-dialog").addEventListener("click", event => {
    if (event.target === get("project-map-dialog")) get("project-map-dialog").close();
  });
  get("create-assessment").onclick = () => {
    state.editingId = null;
    state.record = null;
    state.result = null;
    state.payload = null;
    state.pending = null;
    state.dirty = false;
    resetComparison("Choose a starting profile for a new comparison.");
    get("assessment-form").reset();
    get("profile-json").value = "";
    get("assessment-result").innerHTML = '<div class="empty-result"><span aria-hidden="true">CL</span><h3>Start with a profile.</h3><p>Enter applicant details or load an example, then select Predict and save.</p></div>';
    get("download-result").hidden = true;
    updateSubmitButton();
    setStatus("form-status", "Enter a new applicant profile to create an assessment.");
    location.hash = "assessment";
  };
  get("history-previous").onclick = () => loadHistory(Math.max(0, state.historyOffset - state.historyLimit));
  get("history-next").onclick = () => loadHistory(state.historyOffset + state.historyLimit);
  get("history-content").onclick = event => {
    const button = event.target.closest("button[data-record-action][data-record-id]");
    if (!button) return;
    const {recordId, recordAction} = button.dataset;
    if (recordAction === "delete") {
      if (!window.confirm("Permanently delete this saved assessment?")) return;
      button.disabled = true;
      setStatus("history-status", "Deleting assessment…");
      request("/api/assessments/" + encodeURIComponent(recordId), {
        method: "DELETE", headers: storageHeaders()
      }).then(() => {
        if (state.record?.id === recordId) {
          state.record = null;
          state.editingId = null;
        }
        setStatus("history-status", "Assessment deleted.");
        loadHistory(0);
      }).catch(error => {
        setStatus("history-status", error.message, true);
        button.disabled = false;
      });
      return;
    }
    if (recordAction === "read") {
      readRecord(recordId, button);
      return;
    }
    if (recordAction === "edit") editRecord(recordId, button);
  };
  get("close-record-dialog").onclick = () => get("record-dialog").close();
  get("record-dialog").addEventListener("click", event => {
    if (event.target === get("record-dialog")) get("record-dialog").close();
  });
  get("download-result").onclick = () => {
    if (!state.result || state.dirty) return;
    const record = exportRecord(state.record ?? {inputs: state.payload, prediction: state.result});
    const url = URL.createObjectURL(new Blob([JSON.stringify(record, null, 2)], {type: "application/json"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = "credit-lens-assessment-" + (state.record?.id ?? "result") + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  get("comparison-use-profile").onclick = useComparisonProfile;
  get("comparison-form").onsubmit = compareScenarios;
  get("comparison-form").addEventListener("input", () => {
    invalidateComparison("Alternatives changed. Compare again to update the results.");
  });
  get("comparison-include-b").onchange = () => {
    const included = get("comparison-include-b").checked;
    get("scenario-b-fields").hidden = !included;
    get("scenario-b-fields").disabled = !included;
    get("scenario-input-grid").dataset.count = included ? "2" : "1";
  };
  get("comparison-results").onclick = event => {
    const button = event.target.closest("button[data-use-scenario]");
    if (!button) return;
    const profile = comparison.profiles[Number(button.dataset.useScenario)];
    if (!profile) return;
    const inputs = visibleInputs(profile);
    get("create-assessment").onclick();
    populate(inputs);
    setStatus("form-status", "Alternative loaded as a new assessment. Review the profile, then Predict and save to create a record.");
    get("input-loan_amount").focus();
  };
  globalThis.CreditLensPlanner.mount({getAssessmentAmount: () => {
    const input = get("input-loan_amount");
    return input?.checkValidity() && input.value !== "" ? input.valueAsNumber : null;
  }});
  addEventListener("hashchange", route);
  route();
  async function probeApi(base = localWorkspace) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 1500);
    try {
      const response = await fetch(base.replace(/\/+$/, "") + "/health", {signal: controller.signal});
      if (!response.ok) return false;
      const health = await response.json();
      return health?.status === "ok" && Array.isArray(health.models_loaded);
    } catch (_) {
      return false;
    } finally {
      clearTimeout(timeout);
    }
  }

  async function initializeConnection() {
    if (filePage) {
      await connect(localWorkspace, {browserDemo: true});
      return;
    }
    if (localHost) {
      connection("loading", "Checking local API…");
      if (await probeApi(localWorkspace)) {
        await connect(localWorkspace);
      } else if (localHost && location.origin !== localWorkspace && await probeApi(location.origin)) {
        await connect(location.origin);
      } else {
        await connect(location.origin, {browserDemo: true});
      }
      return;
    }
    connection("loading", "Connecting to Credit Lens API…");
    if (await probeApi(apiBase)) {
      await connect(apiBase);
    } else {
      await connect(location.origin, {browserDemo: true});
    }
  }

  initializeConnection().catch(error => {
    connection("error", "Connection failed");
    setStatus("storage-status", error.message, true);
  });
})();
