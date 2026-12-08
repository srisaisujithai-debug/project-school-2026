import csv
import json
import os
import shutil
import subprocess
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import joblib
import pytest
from fastapi.testclient import TestClient
from sklearn.exceptions import InconsistentVersionWarning
from sqlalchemy.dialects import mysql

from app.database import (
    AssessmentStore, DEFAULT_DATABASE_URL, _assessment_update_lock_query, resolve_database_url,
)
from app.main import create_app


ROOT = Path(__file__).resolve().parents[1]
BUNDLE_PATH = ROOT / "models" / "model.pkl"
EXAMPLE_PATH = ROOT / "models" / "example_input.json"
CLIENT_TOKEN = "a" * 64


@pytest.fixture
def client(tmp_path):
    store = AssessmentStore("sqlite:///" + str(tmp_path / "credit-lens-test.sqlite"))
    store.create_tables()
    app = create_app(store=store, shared_records=True)
    with TestClient(app) as test_client:
        yield test_client
    store.close()


def example_profile():
    example = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    return example.get("input", example)


def test_mysql_demo_url_uses_loopback_pymysql_and_empty_app_password():
    expected = "mysql+pymysql://credit_lens_app:@127.0.0.1:3306/credit_lens?charset=utf8mb4"
    assert DEFAULT_DATABASE_URL == expected
    assert resolve_database_url("mysql://credit_lens_app:ignored@127.0.0.1:3306/credit_lens?charset=utf8mb4") == expected


def test_startup_rejects_incompatible_saved_model(monkeypatch):
    def load_incompatible_model(_path):
        warnings.warn(InconsistentVersionWarning(
            estimator_name="SimpleImputer",
            current_sklearn_version="1.9.1",
            original_sklearn_version="1.6.1",
        ))

    monkeypatch.setattr("app.main.joblib.load", load_incompatible_model)
    with pytest.raises(RuntimeError) as error:
        create_app(database_url="")

    message = str(error.value)
    assert "1.6.1" in message
    assert "1.9.1" in message
    assert "app/requirements.txt" in message
    assert "restart" in message.lower()


def create_record(client, profile=None):
    response = client.post(
        "/api/assessments",
        headers={"X-Client-Token": CLIENT_TOKEN},
        json={"inputs": profile or example_profile()},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_prediction_endpoint_accepts_simplified_and_full_profiles(client):
    example = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    profile = example.get("input", example)
    response = client.post("/predict", json=profile)
    assert response.status_code == 200, response.text
    result = response.json()
    assert set(result["probabilities"]) == {
        "approval_probability", "default_risk_probability", "repayment_likelihood",
    }
    assert result["probabilities"]["approval_probability"] == pytest.approx(
        example["expected"]["probabilities"]["approval_probability"], abs=1e-15,
    )
    assert result["probabilities"]["default_risk_probability"] == pytest.approx(
        example["expected"]["probabilities"]["default_risk_probability"], abs=1e-15,
    )

    core_response = client.post("/predict", json=example["core_input"])
    assert core_response.status_code == 200, core_response.text
    assert core_response.json()["probabilities"]["approval_probability"] == pytest.approx(
        example["core_expected"]["probabilities"]["approval_probability"], abs=1e-15,
    )
    assert core_response.json()["probabilities"]["default_risk_probability"] == pytest.approx(
        example["core_expected"]["probabilities"]["default_risk_probability"], abs=1e-15,
    )

    full_profile = {**profile, "open_acc": 8.0, "annual_inc_joint": 92000.0}
    response = client.post("/predict", json=full_profile)
    assert response.status_code == 200, response.text

    invalid_full_profile = {**profile, "open_acc": True}
    assert client.post("/predict", json=invalid_full_profile).status_code == 422


def test_saved_assessment_crud_and_revision_history(client):
    record = create_record(client, {**example_profile(), "open_acc": 8.0})
    assessment_id = record["id"]
    assert record["inputs"]["open_acc"] == 8.0

    listed = client.get("/api/assessments").json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == assessment_id

    fetched = client.get(f"/api/assessments/{assessment_id}")
    assert fetched.status_code == 200
    assert fetched.json()["inputs"]["open_acc"] == 8.0

    updated_inputs = {**record["inputs"], "annual_inc": 72000}
    updated = client.put(f"/api/assessments/{assessment_id}", json={"inputs": updated_inputs})
    assert updated.status_code == 200, updated.text
    assert updated.json()["inputs"]["annual_inc"] == 72000

    history = client.get(f"/api/assessments/{assessment_id}/revisions").json()["revisions"]
    assert [revision["revision_number"] for revision in history] == [2, 1]

    deleted = client.delete(f"/api/assessments/{assessment_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/assessments/{assessment_id}").status_code == 404


def test_concurrent_updates_allocate_unique_ordered_revisions(client):
    record = create_record(client)
    assessment_id = record["id"]

    def update(index):
        inputs = {**record["inputs"], "annual_inc": 65000 + index}
        response = client.put(f"/api/assessments/{assessment_id}", json={"inputs": inputs})
        assert response.status_code == 200, response.text

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(update, range(1, 9)))

    history = client.get(f"/api/assessments/{assessment_id}/revisions").json()["revisions"]
    numbers = [revision["revision_number"] for revision in history]
    assert numbers == list(range(9, 0, -1))
    assert len({revision["inputs"]["annual_inc"] for revision in history}) == 9


def test_revision_allocator_uses_a_mysql_row_lock():
    sql = str(_assessment_update_lock_query("test-id").compile(dialect=mysql.dialect()))
    assert "FOR UPDATE" in sql.upper()


def test_scenario_profiles_are_scored_independently(client):
    baseline = example_profile()
    scenarios = [
        {**baseline, "loan_amount": 12000},
        {**baseline, "annual_inc": 78000},
        {**baseline, "dti_percent": 18},
    ]
    results = [client.post("/predict", json=scenario) for scenario in scenarios]
    assert all(result.status_code == 200 for result in results)
    assert all(0 <= result.json()["probabilities"]["approval_probability"] <= 1
               for result in results)
    assert baseline["loan_amount"] == 8000


def test_repayment_planner_calculations():
    if not shutil.which("node"):
        pytest.skip("Node.js is required to exercise the browser repayment planner.")
    script = (
        "const planner=require('./frontend/repayment-planner.js');"
        "const loan=planner.calculateLoan({principal:1200,annualRate:0,months:12});"
        "const budget=planner.calculateBudget({takeHomeIncome:3000,existingDebt:500,livingCosts:1000},loan.monthlyPayment);"
        "process.stdout.write(JSON.stringify({loan,budget}));"
    )
    output = subprocess.run(
        ["node", "-e", script], cwd=ROOT, check=True, capture_output=True, text=True,
    )
    result = json.loads(output.stdout)
    assert result["loan"]["monthlyPayment"] == pytest.approx(100)
    assert result["loan"]["totalInterest"] == pytest.approx(0)
    assert result["loan"]["totalRepayment"] == pytest.approx(1200)
    assert result["budget"]["remaining"] == pytest.approx(1400)


def test_full_profile_import_keeps_hidden_fields_and_clears_visible_values():
    if not shutil.which("node"):
        pytest.skip("Node.js is required to exercise the browser profile import helper.")
    script = (
        "const helper=require('./frontend/profile-import.js');"
        "const fields=[{name:'loan_amount'},{name:'state'},{name:'open_acc'}];"
        "const imported=helper.knownInputs({loan_amount:8000,state:'CA',open_acc:9,ignored:1},fields);"
        "const payload=helper.payloadWithHiddenFields(fields,['loan_amount','state'],imported);"
        "process.stdout.write(JSON.stringify({imported,payload}));"
    )
    output = subprocess.run(
        ["node", "-e", script], cwd=ROOT, check=True, capture_output=True, text=True,
    )
    result = json.loads(output.stdout)
    assert result["imported"] == {"loan_amount": 8000, "state": "CA", "open_acc": 9}
    assert result["payload"] == {"loan_amount": None, "state": None, "open_acc": 9}


def test_training_script_writes_reproducible_evaluation_and_candidate(tmp_path):
    bundle = joblib.load(BUNDLE_PATH)
    fields = sorted({
        *bundle["approval"]["feature_names"], *bundle["approval"]["category_names"],
        *bundle["repayment_risk"]["feature_names"], *bundle["repayment_risk"]["category_names"],
    })
    dataset = tmp_path / "prepared.csv"
    with dataset.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields + ["application_outcome", "loan_status"])
        writer.writeheader()
        for index in range(200):
            accepted = index % 2 == 0
            row = {field: 10 + index for field in fields}
            row.update({
                "state": "CA", "home_ownership": "RENT", "purpose": "debt_consolidation",
                "application_type": "Individual",
                "application_outcome": "accepted" if accepted else "rejected",
                "loan_status": ("Fully Paid" if index % 4 == 0 else "Charged Off")
                if accepted else "Not Issued",
            })
            writer.writerow(row)

    output_dir = tmp_path / "training-output"
    result = subprocess.run(
        [sys.executable, str(ROOT / "models" / "train_and_evaluate.py"),
         "--csv", str(dataset), "--output-dir", str(output_dir), "--max-rows", "500",
         "--seed", "12"],
        cwd=ROOT, check=True, capture_output=True, text=True,
        env={**os.environ, "PYTHONHASHSEED": "0"},
    )
    report = json.loads((output_dir / "evaluation.json").read_text(encoding="utf-8"))
    repayment = report["results"]["repayment_risk"]
    assert "balanced_accuracy" in repayment["test"]
    assert "confusion_matrix" in repayment["test"]
    cost = repayment["false_negative_cost_analysis"]
    assert cost["model_test_cost"] == (
        report["cost_assumptions"]["missed_default_cost"] * repayment["test"]["fn"] +
        report["cost_assumptions"]["false_positive_cost"] * repayment["test"]["fp"]
    )
    assert "baseline_accuracy" in result.stdout
    assert (output_dir / "candidate_models.joblib").is_file()

    repeat_dir = tmp_path / "training-output-repeat"
    subprocess.run(
        [sys.executable, str(ROOT / "models" / "train_and_evaluate.py"),
         "--csv", str(dataset), "--output-dir", str(repeat_dir), "--max-rows", "500",
         "--seed", "12"],
        cwd=ROOT, check=True, capture_output=True, text=True,
        env={**os.environ, "PYTHONHASHSEED": "0"},
    )
    repeat = json.loads((repeat_dir / "evaluation.json").read_text(encoding="utf-8"))
    assert repeat == report
