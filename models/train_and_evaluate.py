#!/usr/bin/env python3
"""Train reproducible candidate classifiers from a prepared Lending Club CSV."""

import argparse
import csv
import json
import math
import random
from pathlib import Path

import joblib
import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    average_precision_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.ensemble import RandomForestClassifier
from sklearn.tree import DecisionTreeClassifier


ROOT = Path(__file__).resolve().parent
DEFAULT_BUNDLE = ROOT / "model.pkl"
NULLS = {"", "na", "n/a", "nan", "null", "none"}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path,
                        help="Prepared CSV with application_outcome, loan_status and model feature columns.")
    parser.add_argument("--model-bundle", type=Path, default=DEFAULT_BUNDLE,
                        help="Bundle supplying the current Credit Lens feature schema.")
    parser.add_argument("--output-dir", type=Path, default=Path("training-output"),
                        help="Directory for metrics JSON and candidate model artifact.")
    parser.add_argument("--max-rows", type=int, default=20000,
                        help="Seeded reservoir-sample limit per target (default: 20000).")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--missed-default-cost", type=float, default=10000,
                        help="Illustrative cost per missed default, in the chosen currency units.")
    parser.add_argument("--false-positive-cost", type=float, default=500,
                        help="Illustrative cost per false default alert, in the same units.")
    args = parser.parse_args()
    if args.max_rows < 100:
        parser.error("--max-rows must be at least 100.")
    for name in ("missed_default_cost", "false_positive_cost"):
        value = getattr(args, name)
        if not math.isfinite(value) or value < 0:
            parser.error("--" + name.replace("_", "-") + " must be finite and non-negative.")
    return args


def application_label(value):
    normalized = str(value).strip().casefold()
    if normalized in {"1", "true", "yes", "accepted", "accept"}:
        return 1
    if normalized in {"0", "false", "no", "rejected", "reject"}:
        return 0
    return None


def repayment_label(value):
    normalized = str(value).strip().casefold()
    if normalized == "fully paid":
        return 0
    if normalized in {"charged off", "default"}:
        return 1
    return None


def feature_value(value, numeric):
    text = "" if value is None else str(value).strip()
    if text.casefold() in NULLS:
        return np.nan
    if not numeric:
        return text
    try:
        number = float(text.replace(",", ""))
    except ValueError as error:
        raise ValueError(f"Expected a numeric feature value, got {text!r}.") from error
    if not math.isfinite(number):
        return np.nan
    return number


def reservoir_add(samples, seen, item, limit, rng):
    seen += 1
    if len(samples) < limit:
        samples.append(item)
    else:
        index = rng.randrange(seen)
        if index < limit:
            samples[index] = item
    return seen


def load_samples(csv_path, bundle, limit, seed):
    approval_stage = bundle["approval"]
    risk_stage = bundle["repayment_risk"]
    numeric = set(bundle["feature_contract"]["numeric_fields"][i]["name"]
                  for i in range(len(bundle["feature_contract"]["numeric_fields"])))
    approval_fields = approval_stage["feature_names"] + approval_stage["category_names"]
    risk_fields = risk_stage["feature_names"] + risk_stage["category_names"]
    required = set(approval_fields + risk_fields + ["application_outcome", "loan_status"])
    rng = random.Random(seed)
    approval_samples, repayment_samples = [], []
    approval_seen = repayment_seen = 0

    with csv_path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError("CSV is missing required columns: " + ", ".join(sorted(missing)))
        for raw in reader:
            approved = application_label(raw.get("application_outcome"))
            if approved is not None:
                approval_row = {name: feature_value(raw.get(name), name in numeric)
                                for name in approval_fields}
                approval_seen = reservoir_add(approval_samples, approval_seen,
                                              (approval_row, approved), limit, rng)

            defaulted = repayment_label(raw.get("loan_status"))
            if approved == 1 and defaulted is not None:
                risk_row = {name: feature_value(raw.get(name), name in numeric)
                            for name in risk_fields}
                repayment_seen = reservoir_add(repayment_samples, repayment_seen,
                                               (risk_row, defaulted), limit, rng)

    return {
        "approval": (approval_samples, approval_seen, approval_fields, approval_stage["feature_names"],
                     approval_stage["category_names"]),
        "repayment_risk": (repayment_samples, repayment_seen, risk_fields, risk_stage["feature_names"],
                           risk_stage["category_names"]),
    }


def split_samples(samples, feature_fields, seed):
    if len(samples) < 100:
        raise ValueError("Each target needs at least 100 eligible rows after filtering.")
    features = np.asarray([
        [row[field] for field in feature_fields] for row, _label in samples
    ], dtype=object)
    labels = np.asarray([label for _row, label in samples], dtype=np.int8)
    counts = np.bincount(labels, minlength=2)
    if counts.min() < 10:
        raise ValueError("Each target needs at least 10 examples of both classes.")
    train_validation_x, test_x, train_validation_y, test_y = train_test_split(
        features, labels, test_size=0.2, random_state=seed, stratify=labels,
    )
    train_x, validation_x, train_y, validation_y = train_test_split(
        train_validation_x, train_validation_y, test_size=0.25,
        random_state=seed, stratify=train_validation_y,
    )
    return train_x, validation_x, test_x, train_y, validation_y, test_y


def build_pipeline(feature_fields, numeric_fields, categorical_fields, estimator):
    indices = {name: index for index, name in enumerate(feature_fields)}
    numeric_pipeline = Pipeline([
        ("impute", SimpleImputer(strategy="median", add_indicator=True)),
    ])
    categorical_pipeline = Pipeline([
        ("impute", SimpleImputer(strategy="most_frequent")),
        ("encode", OneHotEncoder(handle_unknown="ignore")),
    ])
    preprocess = ColumnTransformer([
        ("numeric", numeric_pipeline, [indices[name] for name in numeric_fields]),
        ("categorical", categorical_pipeline, [indices[name] for name in categorical_fields]),
    ])
    return Pipeline([("preprocess", preprocess), ("classifier", estimator)])


def metrics_at_threshold(labels, probabilities, threshold):
    predictions = (probabilities >= threshold).astype(np.int8)
    matrix = confusion_matrix(labels, predictions, labels=[0, 1])
    tn, fp, fn, tp = (int(value) for value in matrix.ravel())
    return {
        "threshold": float(threshold),
        "accuracy": float(accuracy_score(labels, predictions)),
        "balanced_accuracy": float(balanced_accuracy_score(labels, predictions)),
        "precision": float(precision_score(labels, predictions, zero_division=0)),
        "recall": float(recall_score(labels, predictions, zero_division=0)),
        "f1": float(f1_score(labels, predictions, zero_division=0)),
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "pr_auc": float(average_precision_score(labels, probabilities)),
        "confusion_matrix": [[tn, fp], [fn, tp]],
        "confusion_label_order": ["negative", "positive"],
        "tn": tn, "fp": fp, "fn": fn, "tp": tp,
    }


def select_cost_threshold(labels, probabilities, false_negative_cost, false_positive_cost):
    candidates = np.unique(np.concatenate(([0.0, 1.0], probabilities)))
    best_threshold = 0.5
    best_cost = float("inf")
    for threshold in candidates:
        predictions = probabilities >= threshold
        fn = int(np.count_nonzero((labels == 1) & ~predictions))
        fp = int(np.count_nonzero((labels == 0) & predictions))
        cost = fn * false_negative_cost + fp * false_positive_cost
        if cost < best_cost or (cost == best_cost and threshold > best_threshold):
            best_cost, best_threshold = cost, float(threshold)
    return best_threshold


def train_target(name, sample_data, seed, missed_default_cost, false_positive_cost):
    samples, source_rows, feature_fields, numeric_fields, categorical_fields = sample_data
    train_x, validation_x, test_x, train_y, validation_y, test_y = split_samples(
        samples, feature_fields, seed,
    )
    estimator = (
        DecisionTreeClassifier(max_depth=8, min_samples_leaf=5, random_state=seed)
        if name == "approval" else
        RandomForestClassifier(n_estimators=100, max_depth=12, min_samples_leaf=5,
                               random_state=seed, n_jobs=-1)
    )
    pipeline = build_pipeline(feature_fields, numeric_fields, categorical_fields, estimator)
    pipeline.fit(train_x, train_y)
    validation_probabilities = pipeline.predict_proba(validation_x)[:, 1]
    test_probabilities = pipeline.predict_proba(test_x)[:, 1]

    threshold = 0.5
    cost_analysis = None
    if name == "repayment_risk":
        threshold = select_cost_threshold(validation_y, validation_probabilities,
                                          missed_default_cost, false_positive_cost)
        model_metrics = metrics_at_threshold(test_y, test_probabilities, threshold)
        baseline_label = int(np.bincount(train_y, minlength=2).argmax())
        baseline_predictions = np.full(len(test_y), baseline_label, dtype=np.int8)
        baseline_matrix = confusion_matrix(test_y, baseline_predictions, labels=[0, 1])
        baseline_tn, baseline_fp, baseline_fn, baseline_tp = (
            int(value) for value in baseline_matrix.ravel()
        )
        cost_analysis = {
            "currency_units": "user-configured",
            "missed_default_cost_per_case": missed_default_cost,
            "false_positive_cost_per_case": false_positive_cost,
            "model_test_cost": model_metrics["fn"] * missed_default_cost + model_metrics["fp"] * false_positive_cost,
            "majority_baseline_test_cost": baseline_fn * missed_default_cost + baseline_fp * false_positive_cost,
            "model_missed_defaults": model_metrics["fn"],
            "baseline_missed_defaults": baseline_fn,
            "interpretation": "Illustrative sensitivity analysis; costs are assumptions, not observed loan losses.",
        }
    else:
        model_metrics = metrics_at_threshold(test_y, test_probabilities, threshold)
        baseline_label = int(np.bincount(train_y, minlength=2).argmax())
        baseline_predictions = np.full(len(test_y), baseline_label, dtype=np.int8)
        baseline_matrix = confusion_matrix(test_y, baseline_predictions, labels=[0, 1])
        baseline_tn, baseline_fp, baseline_fn, baseline_tp = (
            int(value) for value in baseline_matrix.ravel()
        )

    baseline_accuracy = float(accuracy_score(test_y, baseline_predictions))
    result = {
        "algorithm": estimator.__class__.__name__,
        "positive_class": "historical acceptance" if name == "approval" else "default",
        "sampled_source_rows": len(samples),
        "eligible_source_rows_seen": source_rows,
        "split_rows": {"train": len(train_y), "validation": len(validation_y), "test": len(test_y)},
        "test": model_metrics,
        "majority_baseline": {
            "predicted_class": baseline_label,
            "accuracy": baseline_accuracy,
            "confusion_matrix": [[baseline_tn, baseline_fp], [baseline_fn, baseline_tp]],
            "confusion_label_order": ["negative", "positive"],
        },
        "test_accuracy_delta_vs_baseline": model_metrics["accuracy"] - baseline_accuracy,
        "false_negative_cost_analysis": cost_analysis,
    }
    return pipeline, result


def main():
    args = parse_args()
    if not args.csv.is_file():
        raise SystemExit(f"Dataset not found: {args.csv}")
    if not args.model_bundle.is_file():
        raise SystemExit(f"Model feature schema not found: {args.model_bundle}")
    bundle = joblib.load(args.model_bundle)
    if not {"approval", "repayment_risk", "feature_contract"} <= bundle.keys():
        raise SystemExit("Model bundle is missing the current feature contract.")
    samples = load_samples(args.csv, bundle, args.max_rows, args.seed)
    trained, results = {}, {}
    for name, sample_data in samples.items():
        trained[name], results[name] = train_target(
            name, sample_data, args.seed, args.missed_default_cost, args.false_positive_cost,
        )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "dataset": str(args.csv),
        "seed": args.seed,
        "sampling": {"method": "seeded reservoir sampling", "max_rows_per_target": args.max_rows},
        "split": {"train": 0.6, "validation": 0.2, "test": 0.2, "stratified": True},
        "threshold_selection": {
            "approval": "fixed at 0.5",
            "repayment_risk": "minimum configured validation cost; test labels are not used to select the cutoff",
        },
        "cost_assumptions": {
            "missed_default_cost": args.missed_default_cost,
            "false_positive_cost": args.false_positive_cost,
            "units": "user-configured; illustrative, not observed loan losses",
        },
        "results": results,
    }
    (args.output_dir / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    joblib.dump({
        "candidate_models": trained,
        "thresholds": {name: results[name]["test"]["threshold"] for name in results},
        "training_config": {"seed": args.seed, "max_rows_per_target": args.max_rows},
    }, args.output_dir / "candidate_models.joblib")
    for name, result in results.items():
        test = result["test"]
        print(
            f"{name}: accuracy={test['accuracy']:.3f}, balanced_accuracy={test['balanced_accuracy']:.3f}, "
            f"precision={test['precision']:.3f}, recall={test['recall']:.3f}, "
            f"F1={test['f1']:.3f}, FN={test['fn']}, baseline_accuracy="
            f"{result['majority_baseline']['accuracy']:.3f}"
        )
        if result["false_negative_cost_analysis"]:
            cost = result["false_negative_cost_analysis"]
            print(f"  configured test cost: model={cost['model_test_cost']:.2f}, "
                  f"majority baseline={cost['majority_baseline_test_cost']:.2f} "
                  f"(assumed units; missed defaults={cost['model_missed_defaults']})")
    print(f"Wrote {args.output_dir / 'evaluation.json'} and candidate_models.joblib")


if __name__ == "__main__":
    main()
