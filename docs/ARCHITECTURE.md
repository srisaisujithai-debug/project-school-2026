# Credit Lens technical overview

## System boundary

Credit Lens is an educational, local-first application. It is not a lending decision service, and its historical US Lending Club estimates are not eligibility or financial advice. The browser sends the applicant profile to the FastAPI process; the server validates it, scores it with the bundled model, and optionally stores the request and result in MySQL. SQLite is supported for isolated tests. The browser repayment planner is a separate calculation and does not send its budget inputs to the API.

```mermaid
flowchart LR
  Browser["Browser UI<br/>frontend/"] -->|JSON profile| API["FastAPI<br/>app/main.py"]
  API --> Validate["Schema validation<br/>category normalization"]
  Validate --> Predict["Inference<br/>app/inference.py"]
  Predict --> Models["Bundled approval + repayment models<br/>models/model.pkl"]
  Predict --> Policy["Decision policy<br/>app/decision_policy.py"]
  Policy --> API
  API -->|optional saved assessment| Store["AssessmentStore<br/>app/database.py"]
  Store --> MySQL[("MySQL / InnoDB")]
  Store -. "isolated tests" .-> SQLite[("SQLite")]
  Browser -->|local-only arithmetic| Planner["Repayment planner<br/>frontend/repayment-planner.js"]
  API -->|metrics + schema| Browser
```

The application has no privileged-role activation interface. Shared-record management is a local-demo boundary configured by `CREDIT_LENS_SHARED_RECORDS`; browser-scoped assessment access uses a random client token, and only its SHA-256 hash is stored.

## End-to-end execution

1. `app/run_local.py` starts the API. `app/main.py` loads the model bundle and exposes its feature contract through `/schema`; `/health` reports model and persistence status.
2. The browser builds the simplified form from that contract. JSON import accepts known schema fields, including additional bureau attributes that are not rendered as controls. Unprovided optional fields are passed as null for the model's training-time imputation.
3. `/predict` validates and scores without persistence. `/api/assessments` repeats validation, scores, and atomically saves the submitted profile, normalized profile, and result.
4. The saved assessment is represented by a parent row and one-to-one input/output rows. Updates change the current profile/output and append a numbered immutable snapshot. The update transaction locks the assessment parent row before allocating `MAX(revision_number) + 1`, serializing concurrent writers for that assessment in MySQL/InnoDB.
5. Scenario comparisons send independent profiles through `/predict`; they do not save records. The repayment planner computes fixed-rate payment estimates in the browser and is independent of model output.
6. `/metrics` serves the recorded model evaluation. `models/train_and_evaluate.py` can train and evaluate candidate pipelines from a prepared CSV; generated candidates are not drop-in replacements for the deployed model artifact.

## Data model

```mermaid
erDiagram
  CREDIT_LENS_ASSESSMENTS ||--|| CREDIT_LENS_ASSESSMENT_INPUTS : has
  CREDIT_LENS_ASSESSMENTS ||--|| CREDIT_LENS_ASSESSMENT_OUTPUTS : has
  CREDIT_LENS_ASSESSMENTS ||--o{ CREDIT_LENS_ASSESSMENT_REVISIONS : records

  CREDIT_LENS_ASSESSMENTS {
    string id PK
    string client_token_hash
    datetime created_at
    string model_id
    string model_artifact_sha256
  }
  CREDIT_LENS_ASSESSMENT_INPUTS {
    string assessment_id PK, FK
    json submitted_inputs
    json validated_inputs
    float loan_amount
    float annual_inc
    string state
  }
  CREDIT_LENS_ASSESSMENT_OUTPUTS {
    string assessment_id PK, FK
    json prediction
    string approval_decision
    string repayment_decision
    float approval_probability
    float default_risk_probability
    float repayment_likelihood
  }
  CREDIT_LENS_ASSESSMENT_REVISIONS {
    string assessment_id PK, FK
    int revision_number PK
    datetime created_at
    json submitted_inputs
    json validated_inputs
    json prediction
  }
```

All child rows cascade on assessment deletion. Revision identity is the composite key `(assessment_id, revision_number)`. Owner-scoped reads filter on the stored token hash; shared-management endpoints are disabled unless explicitly enabled for a local demonstration.

## Component map

| Area | Responsibility |
|---|---|
| `app/main.py` | API routes, request validation, CORS and static frontend serving |
| `app/inference.py` | Feature preparation, estimator calls and probability validation |
| `app/decision_policy.py` | Approval-dependent repayment decision rule |
| `app/database.py` | SQLAlchemy schema, owner scoping, transactions and revision history |
| `frontend/lending-club-app.js` | Assessment form, import/export, comparison and saved-record UI |
| `frontend/repayment-planner.js` | Fixed-rate amortization and optional budget calculation |
| `models/model.pkl` | Versioned fitted estimator and feature contract |
| `models/metrics.json` | Recorded validation/test metrics, protocol and limitations |
| `models/train_and_evaluate.py` | Reproducible candidate training and held-out evaluation |

## Stakeholder and user evaluation summary template

Complete this from observed sessions; do not treat a planned or simulated demo as user evidence.

| Field | Record |
|---|---|
| Evaluation date, build and model artifact hash | |
| Stakeholder/user role and recruitment context (no identifying details) | |
| Tasks attempted (simplified profile, full JSON import, compare, planner, history) | |
| Completion and observed errors per task | |
| Comprehension of historical approval vs. repayment risk | |
| Comprehension of missing-field imputation and model limitations | |
| Accessibility/device/browser observations | |
| Participant feedback (de-identified, attributed only by role) | |
| Issues ranked by severity and evidence | |
| Actions, owner, and planned verification | |
| Consent/retention notes | |

## Prioritized future enhancements and scalability roadmap

### P0 — Model validity and reevaluation

- Rebuild the research pipeline from a versioned, licensed data snapshot and record hashes, date windows, exclusions, split identifiers and preprocessing.
- Select repayment thresholds using an agreed cost/utility function on validation data. Report recall, precision, F1, balanced accuracy, confusion matrix, calibration and missed-default cost sensitivity on a separate untouched test set.
- The current recorded repayment test recall is only 2.87% (384 defaults detected out of 13,386; 13,002 missed), barely above the always-no-default accuracy baseline. Do not claim lending usefulness or deploy for decisions without substantial independent validation.
- Measure subgroup performance, missingness effects, temporal drift and outcome-selection bias; document governance, review ownership and rollback criteria.

### P1 — Persistence and deployment boundaries

- Add versioned database migrations and validate schema upgrades against supported MySQL versions.
- Exercise row-locking and rollback behavior against a real MySQL service in CI; SQLite tests alone do not prove InnoDB locking semantics.
- Replace local-demo shared-record mode with authenticated, authorized server-side identity before any multi-user deployment. Add rate limiting, audit controls, key rotation and secret-management review.
- Define retention, deletion, backup, recovery and data-minimization requirements before storing real applicant data.

### P2 — Performance and reliability validation

- Benchmark API latency, model throughput, database connection use and concurrent updates using representative profile sizes and realistic load.
- Set SLOs and resource limits, then add load tests and observability for request errors, database saturation, model version and latency.
- Evaluate whether batched inference, bounded worker pools or database indexes are needed from measurements rather than assumptions.
- Verify browser compatibility, keyboard/screen-reader usability and large full-profile imports on supported devices.
