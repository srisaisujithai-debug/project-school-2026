# Navigator audit report

- Generated: 2026-12-08
- Project root: `.`
- Git commit: `unavailable (project folder is not a Git checkout)`

## Pass 1 — technical/source audit

- Relevant paths inventoried: 29
- Text source files with line accounting: 26
- Source lines: 5350
- Section identifiers: 482
- Local `.env` content excluded; SQL demo credential values redacted; model pickle not dumped.
- Source ranges are produced from Python AST (including nested handlers), JavaScript function declarations, SQL statements, HTML block starts, and explicit gap coverage. Generated browser data is represented by source excerpts with very long literals abbreviated.
- No test suite was executed for this deliverable.

### File coverage

| File | Lines | Sections | SHA-256 |
|---|---:|---:|---|
| `README.md` | 149 | 4 | `196f3314423df33d…` |
| `app/.env.example` | 6 | 1 | `cfdd0dd427077a8b…` |
| `app/requirements.txt` | 9 | 1 | `ccab51259940f17b…` |
| `app/main.py` | 332 | 37 | `692f041f83c79681…` |
| `app/inference.py` | 94 | 8 | `df06539b5b6f99dd…` |
| `app/decision_policy.py` | 32 | 4 | `ef530c33b8503ed0…` |
| `app/database.py` | 496 | 51 | `008f84623b5f6025…` |
| `app/run_local.py` | 30 | 5 | `91db428a211aa49e…` |
| `app/setup_database.py` | 8 | 1 | `88d84c9ec2593b51…` |
| `app/database/schema.sql` | 49 | 8 | `1b4b1d9b90443ace…` |
| `app/database/setup_passwordless.sql` | 14 | 9 | `bc25628bba096d80…` |
| `frontend/index.html` | 230 | 80 | `d1a2abe6e5b19ced…` |
| `frontend/lending-club-app.js` | 1399 | 119 | `0b852c587271fbf4…` |
| `frontend/lending-club.css` | 391 | 10 | `401e933b587b947a…` |
| `frontend/browser-runtime.js` | 316 | 17 | `9ecd0bdef974fc48…` |
| `frontend/browser_model.js` | 151 | 17 | `9744f2901b3ed318…` |
| `frontend/field-copy.js` | 76 | 2 | `bab7652d2ba50258…` |
| `frontend/profile-import.js` | 22 | 7 | `04594647a6de813e…` |
| `frontend/repayment-planner.js` | 268 | 25 | `c32a83a6dfaeee87…` |
| `models/train_and_evaluate.py` | 338 | 25 | `2bbcf7c890fe333e…` |
| `models/export_browser_model.py` | 313 | 11 | `25dccdcd09e3d4a6…` |
| `models/example_input.json` | 109 | 3 | `0027bfa480e42406…` |
| `tests/test_integration.py` | 263 | 28 | `ecf17a513f6bc214…` |
| `tests/browser-runtime.test.js` | 78 | 3 | `0b95a61b1d866690…` |
| `docs/ARCHITECTURE.md` | 130 | 4 | `85fa794439852d4d…` |
| `docs/ML_TRAINING.md` | 47 | 2 | `393f455afd043029…` |
| `models/model.pkl` | binary/metadata | 0 | `446d7d961d84bbf7…` |
| `frontend/assets/workplace.jpg` | binary/metadata | 0 | `855ba2950b6d79f3…` |
| `app/.env` | binary/metadata | 0 | `omitted (local secret file)` |

### Intentionally excluded

- `.venv/`, caches and bytecode: installed dependencies or generated runtime caches, not project source.
- `app/.env`: local configuration values could contain secrets; metadata/hash only in manifest.
- `models/model.pkl`: serialized trusted model artifact not rendered as opaque bytes. The application loading contract and artifact digest/size are documented. Inspection could not run: the available Python 3.15 has no compatible scikit-learn/joblib, while bundled packages target Python 3.12 and that interpreter is absent.
- Long encoded estimator values in `frontend/browser_model.js`: generated payload is not useful to read line-by-line; source lines are still covered and hash is recorded.
- Raw training datasets are not present in this checkout.

### Confirmed documentation discrepancies

- Missing from current folder but referenced by project documentation: `index.html`.
- Missing from current folder but referenced by project documentation: `.gitignore`.
- Missing from current folder but referenced by project documentation: `docs/MYSQL_SETUP.md`.
- Missing from current folder but referenced by project documentation: `app/requirements-dev.txt`.
- Missing from current folder but referenced by project documentation: `.github/workflows/pages.yml`.
- Missing from current folder but referenced by project documentation: `models/metrics.json`.
- Missing from current folder but referenced by project documentation: `app/.python-version`.
- Missing from current folder but referenced by project documentation: `app/.gitignore`.
- Generated `frontend/browser_model.js` header names `scripts/export_browser_model.py`; the current exporter is `models/export_browser_model.py`.

## Pass 2 — PDF/navigation audit

- Complete PDF pages: 227
- Quick-reference PDF pages: 32
- Indexed keyword/alias terms: 949
- Internal link annotations: 4813
- Searchable text layer: checked with PyMuPDF for required terms, including Decision Tree, Random Forest, EMI, FastAPI, MySQL, localStorage, imputation, recall, scenario comparison, revision history, `calculateLoan`, `AssessmentStore`, `apply_decision_policy`, `/predict`, `/api/assessments`, and `app/inference.py`.
- Outlines/bookmarks: verified by reopening PDF and counting outline entries.
- Link destinations: internal link annotations were enumerated and every GOTO target page range-checked.
- Page references: section page numbers harvested from the built PDF and used in the index; no missing page placeholders remain.
- Representative cover, index and code pages were rendered and visually inspected.

## Unresolved limitations

- The directory is not a Git checkout, so commit identifier is unavailable.
- Exact dynamic JavaScript call graph links are approximate; source locations and names are indexed.
- `models/metrics.json` is absent; the project documentation’s confusion matrix and its arithmetic are presented, while serialized model metadata/hyperparameters were not loaded because a compatible Python/scikit-learn environment is unavailable.
