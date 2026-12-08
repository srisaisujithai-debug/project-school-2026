# Project School 2026 — Credit Lens

## Live Demo

[Open Credit Lens on GitHub Pages](https://srisaisujithai-debug.github.io/project-school-2026/)

Credit Lens is an educational credit-risk demo with a browser interface, a FastAPI API, and bundled prediction models. The hosted page is static; the API is a separate service. Use sample data only, not real applicant information.

## Choose how to run it

| Mode | What it needs | What it does |
|---|---|---|
| [Hosted demo](#github-pages-and-api) | A web browser | Uses the hosted API when available; otherwise uses the browser model and this browser's storage. |
| [Local API](#run-the-local-api) | Python 3.12 and MySQL | Runs the API and saves assessments in the local database. |
| [Browser only](#run-browser-only) | Python 3 for a local web server | Runs the frontend and bundled model without the API or database. |

## Run the local API

From the repository root, initialize the local MySQL database and demo account:

```sh
mysql -u root < app/database/setup_passwordless.sql
```

Then configure and start the API:

```sh
cd app
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
.venv/bin/python run_local.py
```

The API starts at http://127.0.0.1:8002/. The SQL script creates the `credit_lens` database and a local-only demo account. Run it with an existing MySQL administrator account if your setup differs. This configuration is for local demonstration only; do not expose it on a public network or use real applicant information.

Set `CREDIT_LENS_DATABASE_URL` in `app/.env` to use a different MySQL connection. The API initializes its tables on startup. The root `.gitignore` excludes `.env` files except `.env.example`; never commit real credentials.

## Run browser only

From the repository root, serve the frontend:
```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory frontend
```

Open http://127.0.0.1:8000/. This mode uses the bundled browser model and keeps saved assessments in that browser profile's `localStorage`; it does not send assessment data to the API. Export records from **Saved assessments** for a portable backup. Keep the terminal running while you use the page and press Control-C to stop it.

## Training and evaluation

Raw Lending Club CSV archives are not included. The reproducible candidate-training workflow, required prepared-CSV schema, metrics and missed-default cost analysis are documented in [ML training](docs/ML_TRAINING.md). The script uses a seeded bounded sample; the command below writes candidate outputs to `/tmp` (its default `training-output/` directory is ignored by Git):

```sh
python3.12 models/train_and_evaluate.py --csv /path/to/prepared_lending_club.csv \
  --output-dir /tmp/credit-lens-training
```

Candidate artifacts are research outputs and are not drop-in replacements for the bundled serving model. See [the technical overview](docs/ARCHITECTURE.md) for architecture, persistence relationships, the end-to-end flow, an evaluation template and the prioritized roadmap.

## Tests

Install the API and test dependencies into the local app environment, then run the Python tests from the repository root:

```sh
app/.venv/bin/python -m pip install -r app/requirements.txt pytest
app/.venv/bin/python -m pytest -q
```

The Python suite checks the API and SQLite-backed assessment flows; it does not require MySQL. To test the browser model, storage, revisions, backup, and input validation, run:

```sh
node --test tests/browser-runtime.test.js
```

## GitHub Pages and API

The GitHub Actions workflow in `.github/workflows/pages.yml` publishes only `frontend/` to [GitHub Pages](https://srisaisujithai-debug.github.io/project-school-2026/) after pushes to `main`; it also supports manual runs from the Actions tab. Pages hosts the static interface, not the FastAPI backend.

The hosted frontend uses the existing API at [credit-lens-ml-api.vercel.app](https://credit-lens-ml-api.vercel.app/docs) for predictions, metrics, and server-side assessments. If the API is unavailable, the app falls back to the bundled browser model and browser `localStorage`. In browser mode, records have no server backup; export them from **Saved assessments → Export records JSON**. In API mode, profile data is sent to the configured API and may be stored in its database. Use sample data only.

Vercel is an optional alternative for hosting the static frontend. Its `vercel.json` also publishes `frontend/`; the API remains a separate service.

## How the files connect

```mermaid
flowchart TD
    Push["Push to main"] --> PagesWorkflow[".github/workflows/pages.yml"]
    PagesWorkflow --> StaticSite["GitHub Pages serves frontend/"]
    StaticSite --> HTML["frontend/index.html"]
    HTML --> AppJS["frontend/lending-club-app.js"]
    AppJS --> Helpers["field-copy.js · profile-import.js"]
    AppJS --> Planner["repayment-planner.js"]
    AppJS --> HostedAPI["Hosted FastAPI API"]
    AppJS --> LocalAPI["Local app/main.py"]
    HostedAPI --> Inference["app/inference.py"]
    LocalAPI --> Inference
    Inference --> Policy["app/decision_policy.py"]
    Inference --> Model["models/model.pkl"]
    LocalAPI --> Store["app/database.py"]
    Store --> MySQL[("MySQL, optional")]
    AppJS --> BrowserMode["browser_model.js + browser-runtime.js"]
    BrowserMode --> LocalStorage[("This browser's localStorage")]
    Train["models/train_and_evaluate.py"] --> Candidates["Candidate training outputs"]
    Model --> Export["models/export_browser_model.py"]
    Export --> BrowserModel["frontend/browser_model.js"]
```

**In short:** `index.html` loads the browser app; the app can call the hosted or local API. The API uses `inference.py`, the decision policy, and the bundled model, with optional database storage. If browser mode is used, `browser-runtime.js` and `browser_model.js` keep the app's assessments in the current browser instead.

## Project structure

The main folders are:

```text
project-school-2026/
├── .github/
│   └── workflows/
│       └── pages.yml
├── app/
│   ├── .env.example
│   ├── database.py
│   ├── database/
│   │   ├── schema.sql
│   │   └── setup_passwordless.sql
│   ├── decision_policy.py
│   ├── inference.py
│   ├── main.py
│   ├── requirements.txt
│   ├── run_local.py
│   └── setup_database.py
├── docs/
│   ├── ARCHITECTURE.md
│   └── ML_TRAINING.md
├── frontend/
│   ├── assets/
│   │   └── workplace.jpg
│   ├── browser-runtime.js
│   ├── browser_model.js
│   ├── field-copy.js
│   ├── index.html
│   ├── lending-club-app.js
│   ├── lending-club.css
│   ├── profile-import.js
│   └── repayment-planner.js
├── models/
│   ├── example_input.json
│   ├── export_browser_model.py
│   ├── model.pkl
│   ├── requirements.txt
│   └── train_and_evaluate.py
├── project_navigator/
│   ├── Credit_Lens_Complete_Project_Navigator.pdf
│   ├── Credit_Lens_Quick_Reference.pdf
│   ├── Credit_Lens_Project_Navigator_Source/
│   │   ├── README.md
│   │   ├── generate_navigator.py
│   │   └── requirements.txt
│   ├── generate_navigator.py
│   ├── navigator_audit_report.md
│   └── source_manifest.json
├── tests/
│   ├── browser-runtime.test.js
│   └── test_integration.py
├── .gitignore
├── CreditLens_G1700_Project_Report.docx
├── README.md
├── vercel.json
└── .vercelignore
```

### Folder-by-folder breakdown

| Folder or file | Purpose |
|---|---|
| `.github/workflows/pages.yml` | Publishes the static frontend to GitHub Pages. |
| `frontend/` | Web interface, browser-mode model/runtime, form helpers, and repayment planner. |
| `app/` | FastAPI routes, inference, decision policy, persistence, and local startup scripts. |
| `models/` | Bundled model, browser-model exporter, and candidate-training workflow. |
| `tests/` | Python API tests and Node.js browser-runtime tests. |
| `docs/` | Architecture and model-training documentation. |
| `project_navigator/` | Generated project navigator and its source files. |
| `CreditLens_G1700_Project_Report.docx` | Project report included in the repository. |
| `.gitignore` | Excludes credentials, virtual environments, caches, databases, and local training data. |
