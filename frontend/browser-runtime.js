"use strict";

(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.CreditLensBrowserRuntime = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const storageKey = "credit-lens-browser-assessments-v1";

  function createBrowserRuntime(model, storage = globalThis.localStorage) {
    if (!model?.metadata || typeof model.predict !== "function") {
      throw new TypeError("The exported Credit Lens browser model is required.");
    }
    const metadata = model.metadata;
    const contract = metadata.feature_contract;
    const fields = [...contract.numeric_fields, ...contract.categorical_fields];
    const fieldMap = new Map(fields.map(field => [field.name, field]));
    const numericNames = new Set(contract.numeric_fields.map(field => field.name));
    let writeTail = Promise.resolve();

    function withStorageLock(operation) {
      if (globalThis.navigator?.locks?.request) {
        return globalThis.navigator.locks.request(storageKey, operation);
      }
      const result = writeTail.then(operation, operation);
      writeTail = result.catch(() => {});
      return result;
    }

    function readDatabase() {
      try {
        const value = storage.getItem(storageKey);
        if (!value) return {records: {}, revisions: {}};
        const parsed = JSON.parse(value);
        return {
          records: parsed.records && typeof parsed.records === "object" ? parsed.records : {},
          revisions: parsed.revisions && typeof parsed.revisions === "object" ? parsed.revisions : {},
        };
      } catch (error) {
        throw new Error("Browser assessment storage is unavailable or unreadable: " + error.message);
      }
    }

    function writeDatabase(database) {
      try {
        storage.setItem(storageKey, JSON.stringify(database));
      } catch (error) {
        throw new Error("Could not save this assessment in browser storage: " + error.message);
      }
    }

    function validateInputs(candidate) {
      if (!candidate || Array.isArray(candidate) || typeof candidate !== "object") {
        throw new TypeError("Applicant inputs must be a JSON object.");
      }
      const unknown = Object.keys(candidate).filter(name => !fieldMap.has(name));
      if (unknown.length) throw new TypeError("Unknown applicant field(s): " + unknown.join(", "));
      const inputs = Object.fromEntries(fields.map(field => [field.name, candidate[field.name] ?? null]));
      for (const field of fields) {
        const value = inputs[field.name];
        if (value == null) {
          if (field.required || contract.required_fields?.includes(field.name)) {
            throw new TypeError(field.label + " is required.");
          }
          continue;
        }
        if (numericNames.has(field.name)) {
          if (typeof value !== "number" || !Number.isFinite(value)) {
            throw new TypeError(field.label + " must be a finite number.");
          }
          if (field.min != null && value < field.min) throw new RangeError(field.label + " must be at least " + field.min + ".");
          const maximum = field.max == null ? 1e9 : field.max;
          if (value > maximum) throw new RangeError(field.label + " must be at most " + maximum + ".");
          if (field.integer && !Number.isInteger(value)) throw new TypeError(field.label + " must be a whole number.");
        } else {
          if (typeof value !== "string") throw new TypeError(field.label + " must be a category.");
          const choices = field.choices ?? field.values ?? [];
          const normalized = value.trim().toLowerCase();
          const match = choices.find(choice => {
            const option = typeof choice === "object" ? choice.value : choice;
            return String(option).trim().toLowerCase() === normalized;
          });
          if (!match) throw new TypeError(field.label + " must match one of the listed choices.");
          inputs[field.name] = typeof match === "object" ? match.value : match;
        }
      }
      return inputs;
    }

    function conflict(message, status) {
      const error = new Error(message);
      error.status = status;
      return error;
    }

    function routeParts(path) {
      const parsed = new URL(path, "https://credit-lens.invalid");
      return {pathname: parsed.pathname, query: parsed.searchParams};
    }

    async function request(path, options = {}) {
      await model.ready;
      const method = (options.method ?? "GET").toUpperCase();
      if (!options.lockHeld && ["POST", "PUT", "DELETE"].includes(method)) {
        return withStorageLock(() => request(path, {...options, lockHeld: true}));
      }
      const {pathname, query} = routeParts(path);
      const body = options.body ? JSON.parse(options.body) : {};
      if (pathname === "/schema" && method === "GET") {
        return {...contract, model_id: metadata.model_id, source: metadata.source};
      }
      if (pathname === "/metrics" && method === "GET") {
        const metrics = structuredClone(metadata.metrics);
        metrics.model_id = metadata.model_id;
        metrics.model_artifact_sha256 = metadata.model_artifact_sha256;
        metrics.application_decision_policy = {
          id: "approval-required-for-repayment-v1", repayment_requires_approval: true,
        };
        metrics.metrics_scope = "Independent model decisions before the approval-dependent repayment rule. Accuracy of the combined application workflow has not been evaluated.";
        metrics.current_test_accuracy_percent = Object.fromEntries(
          Object.entries(metrics.current_test_accuracy_percent ?? {}).map(([name, value]) => [name, Number(value.toFixed(2))]),
        );
        const source = metadata.source;
        metrics.dataset = {
          source_name: source.dataset,
          cleaned_source_rows: source.cleaned_source_records,
          quarter_rows: source.quarter_approval_records,
          risk_resolved_rows: source.quarter_resolved_accepted_records,
          approval_fit_rows: metadata.metrics.current_models.approval.fit_rows,
          risk_fit_rows: metadata.metrics.current_models.repayment_risk.fit_rows,
          currency: "USD",
        };
        return metrics;
      }
      if (pathname === "/example" && method === "GET") {
        return metadata.example.input ?? metadata.example;
      }
      if (pathname === "/health" && method === "GET") {
        readDatabase();
        return {
          status: "ok",
          application_id: "credit-lens-static-browser",
          application_version: "browser-demo",
          models_loaded: ["approval", "repayment_risk"],
          algorithms: {approval: "Decision Tree", repayment_risk: "Random Forest"},
          model_id: metadata.model_id,
          model_artifact_sha256: metadata.model_artifact_sha256,
          persistence: {configured: true, available: true, backend: "localStorage"},
          application_decision_policy: {
            id: "approval-required-for-repayment-v1", repayment_requires_approval: true,
          },
          shared_records_management_enabled: true,
        };
      }
      if (pathname === "/predict" && method === "POST") {
        return model.predict(validateInputs(body));
      }
      if (pathname === "/api/assessments" && method === "POST") {
        const submitted = body.inputs;
        const validated = validateInputs(submitted);
        const prediction = await model.predict(validated);
        const id = body.assessment_id || globalThis.crypto.randomUUID();
        const database = readDatabase();
        const existing = database.records[id];
        if (existing) {
          if (JSON.stringify(existing.inputs) === JSON.stringify(submitted)) return existing;
          throw conflict("This assessment ID has already been used with different inputs.", 409);
        }
        const createdAt = new Date().toISOString();
        const record = {
          id, created_at: createdAt, inputs: submitted, validated_inputs: validated, prediction,
          model_id: metadata.model_id, model_artifact_sha256: metadata.model_artifact_sha256,
        };
        database.records[id] = record;
        database.revisions[id] = [{
          revision_number: 1, created_at: createdAt, inputs: submitted,
          validated_inputs: validated, prediction,
        }];
        writeDatabase(database);
        return record;
      }
      if (pathname === "/api/assessments" && method === "GET") {
        const database = readDatabase();
        const limit = Math.max(1, Math.min(100, Number(query.get("limit")) || 20));
        const offset = Math.max(0, Number(query.get("offset")) || 0);
        const items = Object.values(database.records)
          .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id))
          .map(record => {
            const input = record.inputs ?? {};
            const prediction = record.prediction ?? {};
            const decisions = prediction.decisions ?? {};
            return {
              id: record.id, created_at: record.created_at,
              model_id: record.model_id, model_artifact_sha256: record.model_artifact_sha256,
              loan_amount: input.loan_amount ?? null,
              annual_inc: input.annual_inc ?? null,
              state: input.state ?? null,
              decisions: {
                approval: decisions.approval,
                repayment: decisions.approval === "No" ? "No" : decisions.repayment,
              },
              probabilities: prediction.probabilities,
            };
          });
        return {items: items.slice(offset, offset + limit), total: items.length, limit, offset};
      }
      const recordMatch = pathname.match(/^\/api\/assessments\/([^/]+)(?:\/(revisions))?$/);
      if (recordMatch) {
        const id = decodeURIComponent(recordMatch[1]);
        if (recordMatch[2] && method === "GET") {
          const database = readDatabase();
          if (!database.records[id]) throw conflict("Assessment not found.", 404);
          return {assessment_id: id, revisions: [...(database.revisions[id] ?? [])].reverse()};
        }
        if (method === "GET") {
          const database = readDatabase();
          const record = database.records[id];
          if (!record) throw conflict("Assessment not found.", 404);
          return record;
        }
        if (method === "PUT") {
          const database = readDatabase();
          const current = database.records[id];
          if (!current) throw conflict("Assessment not found.", 404);
          const submitted = body.inputs;
          const validated = validateInputs(submitted);
          const prediction = await model.predict(validated);
          const revisions = database.revisions[id] ?? [];
          const revision = {
            revision_number: revisions.reduce((highest, item) => Math.max(highest, item.revision_number), 0) + 1,
            created_at: new Date().toISOString(),
            inputs: submitted, validated_inputs: validated, prediction,
          };
          database.revisions[id] = [...revisions, revision];
          database.records[id] = {
            ...current, inputs: submitted, validated_inputs: validated, prediction,
            model_id: metadata.model_id, model_artifact_sha256: metadata.model_artifact_sha256,
          };
          writeDatabase(database);
          return database.records[id];
        }
        if (method === "DELETE") {
          const database = readDatabase();
          if (!database.records[id]) throw conflict("Assessment not found.", 404);
          delete database.records[id];
          delete database.revisions[id];
          writeDatabase(database);
          return null;
        }
      }
      throw conflict("The browser demo does not implement " + method + " " + pathname + ".", 404);
    }

    async function exportRecords() {
      await model.ready;
      const database = readDatabase();
      return {
        format: "credit-lens-browser-records-v1",
        model_id: metadata.model_id,
        exported_at: new Date().toISOString(),
        records: Object.values(database.records),
        revisions: database.revisions,
      };
    }

    async function importRecords(payload) {
      await model.ready;
      return withStorageLock(async () => {
      if (!payload || payload.format !== "credit-lens-browser-records-v1" || !Array.isArray(payload.records)) {
        throw new TypeError("Choose a Credit Lens browser-records JSON export.");
      }
      const database = readDatabase();
      for (const imported of payload.records) {
        if (!imported || typeof imported.id !== "string" || !imported.id) {
          throw new TypeError("An imported record is missing its assessment ID.");
        }
        const history = payload.revisions?.[imported.id] ?? [{
          revision_number: 1, created_at: imported.created_at, inputs: imported.inputs,
        }];
        if (!Array.isArray(history) || history.length === 0) {
          throw new TypeError("Imported assessment " + imported.id + " has no revision history.");
        }
        const verified = [];
        for (const item of history) {
          if (!Number.isInteger(item.revision_number) || item.revision_number < 1) {
            throw new TypeError("Imported revision numbers must be positive integers.");
          }
          const validated = validateInputs(item.inputs);
          verified.push({
            revision_number: item.revision_number,
            created_at: item.created_at || imported.created_at || new Date().toISOString(),
            inputs: item.inputs, validated_inputs: validated,
            prediction: await model.predict(validated),
          });
        }
        verified.sort((a, b) => a.revision_number - b.revision_number);
        const latest = verified[verified.length - 1];
        database.revisions[imported.id] = verified;
        database.records[imported.id] = {
          id: imported.id,
          created_at: imported.created_at || verified[0].created_at,
          inputs: latest.inputs, validated_inputs: latest.validated_inputs,
          prediction: latest.prediction,
          model_id: metadata.model_id, model_artifact_sha256: metadata.model_artifact_sha256,
        };
      }
      writeDatabase(database);
      return payload.records.length;
      });
    }

    return {request, exportRecords, importRecords};
  }

  return {createBrowserRuntime, storageKey};
});
