"use strict";

const assert = require("node:assert/strict");
const {test} = require("node:test");
const model = require("../frontend/browser_model.js");
const {createBrowserRuntime} = require("../frontend/browser-runtime.js");

class MemoryStorage {
  constructor() {
    this.values = new Map();
  }
  getItem(key) {
    return this.values.get(key) ?? null;
  }
  setItem(key, value) {
    this.values.set(key, String(value));
  }
}

const example = model.metadata.example.input ?? model.metadata.example;
const visibleFields = new Set([
  "loan_amount", "annual_inc", "dti_percent", "fico_midpoint", "employment_years",
  "credit_history_years", "delinq_2yrs", "inq_last_6mths", "state",
  "home_ownership", "purpose", "application_type",
]);
const simplified = Object.fromEntries(Object.entries(example).filter(([name]) => visibleFields.has(name)));

test("browser model matches Python probabilities for full and simplified profiles", async () => {
  await model.ready;
  const full = await model.predict(example);
  const core = await model.predict(simplified);
  assert.ok(Math.abs(full.probabilities.approval_probability - 0.1494345718901454) < 1e-12);
  assert.ok(Math.abs(full.probabilities.default_risk_probability - 0.14441527613245536) < 1e-12);
  assert.ok(Math.abs(core.probabilities.approval_probability - 0.1494345718901454) < 1e-12);
  assert.ok(Math.abs(core.probabilities.default_risk_probability - 0.10713800654983187) < 1e-12);
  const importance = model.metadata.global_importance.repayment_risk;
  assert.ok(importance.length > 0);
  assert.ok(Math.abs(importance.reduce((sum, item) => sum + item.importance, 0) - 1) < 1e-10);
});

test("browser assessment CRUD allocates sequential revisions and round-trips backups", async () => {
  const storage = new MemoryStorage();
  const runtime = createBrowserRuntime(model, storage);
  const id = "assessment-browser-test";
  const created = await runtime.request("/api/assessments", {
    method: "POST",
    body: JSON.stringify({assessment_id: id, inputs: simplified}),
  });
  assert.equal(created.id, id);

  const alternativeA = {...simplified, loan_amount: simplified.loan_amount + 100};
  const alternativeB = {...simplified, loan_amount: simplified.loan_amount + 200};
  await Promise.all([
    runtime.request("/api/assessments/" + id, {method: "PUT", body: JSON.stringify({inputs: alternativeA})}),
    runtime.request("/api/assessments/" + id, {method: "PUT", body: JSON.stringify({inputs: alternativeB})}),
  ]);
  const history = await runtime.request("/api/assessments/" + id + "/revisions");
  assert.deepEqual(history.revisions.map(item => item.revision_number), [3, 2, 1]);

  const exported = await runtime.exportRecords();
  const otherRuntime = createBrowserRuntime(model, new MemoryStorage());
  assert.equal(await otherRuntime.importRecords(exported), 1);
  const imported = await otherRuntime.request("/api/assessments/" + id);
  assert.ok([alternativeA.loan_amount, alternativeB.loan_amount].includes(imported.inputs.loan_amount));
  assert.equal((await otherRuntime.request("/api/assessments/" + id + "/revisions")).revisions.length, 3);

  await otherRuntime.request("/api/assessments/" + id, {method: "DELETE"});
  assert.equal((await otherRuntime.request("/api/assessments")).total, 0);
});

test("browser storage validates profiles and rejects unknown backup formats", async () => {
  const runtime = createBrowserRuntime(model, new MemoryStorage());
  await assert.rejects(
    runtime.request("/predict", {method: "POST", body: JSON.stringify({...simplified, unexpected: 1})}),
    /Unknown applicant field/,
  );
  await assert.rejects(runtime.importRecords({records: []}), /Credit Lens browser-records JSON export/);
});
