#!/usr/bin/env python3
"""Export the bundled estimators and their preprocessing for static browser inference."""

import argparse
import base64
import gzip
import hashlib
import json
import math
import struct
from pathlib import Path

import joblib
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = ROOT / "models" / "model.pkl"
DEFAULT_OUTPUT = ROOT / "frontend" / "browser_model.js"
NODE = struct.Struct("<iiiddd")


def json_safe(value):
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return json_safe(value.tolist())
    if isinstance(value, np.generic):
        return json_safe(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def append_tree(binary, estimator, tree_index):
    tree = estimator.tree_
    offset = len(binary) // NODE.size
    for node in range(tree.node_count):
        left = int(tree.children_left[node])
        right = int(tree.children_right[node])
        feature = int(tree.feature[node])
        threshold = float(tree.threshold[node])
        probabilities = tree.value[node, 0]
        total = float(probabilities.sum())
        positive = float(probabilities[1] / total) if total else 0.0
        binary.extend(NODE.pack(left, right, feature, threshold, positive, 0.0))
    return {"offset": offset, "nodes": int(tree.node_count), "tree": tree_index}


def aggregate_importance(values, numeric_names, category_names, categories, numeric_missing_flags):
    offset = len(numeric_names) * (2 if numeric_missing_flags else 1)
    result = []
    for index, name in enumerate(numeric_names):
        importance = float(values[index])
        if numeric_missing_flags:
            importance += float(values[len(numeric_names) + index])
        result.append({"name": name, "importance": importance})
    for category_index, name in enumerate(category_names):
        category_width = len(categories[category_index])
        category_importance = sum(float(value) for value in values[offset:offset + category_width])
        result.append({"name": name, "importance": category_importance})
        offset += category_width
    return sorted(result, key=lambda item: (-item["importance"], item["name"]))


def export(bundle_path=DEFAULT_BUNDLE, output_path=DEFAULT_OUTPUT):
    bundle_path = Path(bundle_path)
    output_path = Path(output_path)
    bundle = joblib.load(bundle_path)
    approval_stage = bundle["approval"]
    approval_pipeline = approval_stage["estimator"]
    approval_prep = approval_pipeline.named_steps["prepare"]
    approval_numeric = approval_prep.named_transformers_["numeric"]
    approval_imputer = approval_numeric.named_steps["fill"]
    approval_scaler = approval_numeric.named_steps["scale"]
    approval_encoder = approval_prep.named_transformers_["state"]
    approval_importance = aggregate_importance(
        approval_pipeline.named_steps["model"].feature_importances_,
        approval_stage["feature_names"], approval_stage["category_names"],
        [values.tolist() for values in approval_encoder.categories_], True,
    )

    binary = bytearray()
    approval_tree = append_tree(binary, approval_pipeline.named_steps["model"], 0)
    forest = bundle["repayment_risk"]["estimator"]
    risk_prep = bundle["repayment_risk"]["preprocessing"]
    risk_importance = aggregate_importance(
        forest.feature_importances_,
        bundle["repayment_risk"]["feature_names"],
        bundle["repayment_risk"]["category_names"],
        risk_prep["one_hot_categories"], risk_prep["append_numeric_missing_flags"],
    )
    forest_trees = [
        append_tree(binary, tree, index)
        for index, tree in enumerate(forest.estimators_)
    ]
    compressed = gzip.compress(bytes(binary), compresslevel=9, mtime=0)

    contract = json_safe(bundle["feature_contract"])
    for field in contract["categorical_fields"]:
        field["choices"] = field.get("choices", field.get("values", []))
    contract["required_fields"] = [
        field["name"] for field in contract["numeric_fields"] + contract["categorical_fields"]
        if field.get("required")
    ]
    example_path = bundle_path.parent / "example_input.json"
    example = json.loads(example_path.read_text(encoding="utf-8")) if example_path.exists() else {}
    metadata = {
        "model_id": bundle["model_id"],
        "model_artifact_sha256": hashlib.sha256(bundle_path.read_bytes()).hexdigest(),
        "feature_contract": contract,
        "source": json_safe(bundle.get("source", {})),
        "metrics": json_safe(bundle["metrics"]),
        "example": json_safe(example),
        "thresholds": {
            "approval": float(approval_stage["threshold"]),
            "repayment_risk": float(bundle["repayment_risk"]["threshold"]),
        },
        "global_importance": {
            "approval": approval_importance,
            "repayment_risk": risk_importance,
        },
        "approval": {
            "feature_names": approval_stage["feature_names"],
            "category_names": approval_stage["category_names"],
            "category_labels": json_safe(approval_stage["category_labels"]),
            "tree": approval_tree,
            "imputer_statistics": approval_imputer.statistics_.tolist(),
            "scaler_mean": approval_scaler.mean_.tolist(),
            "scaler_scale": approval_scaler.scale_.tolist(),
            "encoder_categories": [values.tolist() for values in approval_encoder.categories_],
        },
        "repayment_risk": {
            "feature_names": bundle["repayment_risk"]["feature_names"],
            "category_names": bundle["repayment_risk"]["category_names"],
            "category_labels": json_safe(bundle["repayment_risk"]["category_labels"]),
            "preprocessing": json_safe(bundle["repayment_risk"]["preprocessing"]),
            "trees": forest_trees,
        },
        "binary": {"record_bytes": NODE.size, "nodes": len(binary) // NODE.size},
    }

    payload = base64.b64encode(compressed).decode("ascii")
    source = f'''/* Generated by models/export_browser_model.py. Do not edit by hand. */
(function (root, factory) {{
  "use strict";
  const api = factory({json.dumps(metadata, separators=(",", ":"), ensure_ascii=True)}, {json.dumps(payload)});
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.CreditLensBrowserModel = api;
}})(typeof globalThis !== "undefined" ? globalThis : this, function (metadata, compressedModel) {{
  "use strict";
  const recordBytes = metadata.binary.record_bytes;
  let modelBytesPromise;
  function modelBytes() {{
    if (!modelBytesPromise) {{
      if (typeof DecompressionStream === "undefined") {{
        throw new Error("This browser does not support decompression for the bundled model.");
      }}
      const encoded = atob(compressedModel);
      const packed = Uint8Array.from(encoded, character => character.charCodeAt(0));
      const stream = new Blob([packed]).stream().pipeThrough(new DecompressionStream("gzip"));
      modelBytesPromise = new Response(stream).arrayBuffer();
    }}
    return modelBytesPromise;
  }}
  function categoryCode(stage, name, value) {{
    const labels = stage.category_labels[name] || {{}};
    const normalized = value == null ? "" : String(value).trim().toLowerCase();
    for (const [code, label] of Object.entries(labels)) {{
      if (String(label).trim().toLowerCase() === normalized) return Number(code);
    }}
    return -1;
  }}
  function walk(view, input, tree, baseOffset) {{
    let node = tree.offset;
    for (let steps = 0; steps <= tree.nodes; steps += 1) {{
      const offset = (baseOffset + node) * recordBytes;
      const left = view.getInt32(offset, true);
      const right = view.getInt32(offset + 4, true);
      const feature = view.getInt32(offset + 8, true);
      const threshold = view.getFloat64(offset + 12, true);
      const probability = view.getFloat64(offset + 20, true);
      if (left < 0 || right < 0 || feature < 0) return probability;
      node = tree.offset + (input[feature] <= threshold ? left : right);
    }}
    throw new Error("Bundled model tree traversal exceeded its node count.");
  }}
  function approvalInput(inputs) {{
    const stage = metadata.approval;
    const raw = stage.feature_names.map(name => {{
      const value = inputs[name];
      return value == null ? NaN : Math.fround(Number(value));
    }});
    const categoryCodes = stage.category_names.map(name => categoryCode(stage, name, inputs[name]));
    const numeric = raw.map((value, index) => {{
      const filled = Number.isFinite(value) ? value : stage.imputer_statistics[index];
      return Math.fround((filled - stage.scaler_mean[index]) / stage.scaler_scale[index]);
    }});
    const missing = raw.map((value, index) => {{
      const flag = Number.isFinite(value) ? 0 : 1;
      return Math.fround((flag - stage.scaler_mean[raw.length + index]) /
        stage.scaler_scale[raw.length + index]);
    }});
    const categories = [];
    for (let column = 0; column < categoryCodes.length; column += 1) {{
      for (const candidate of stage.encoder_categories[column]) {{
        categories.push(categoryCodes[column] === candidate ? 1 : 0);
      }}
    }}
    return Float32Array.from([...numeric, ...missing, ...categories]);
  }}
  function repaymentInput(inputs) {{
    const stage = metadata.repayment_risk;
    const prep = stage.preprocessing;
    const raw = stage.feature_names.map(name => {{
      const value = inputs[name];
      return value == null ? NaN : Math.fround(Number(value));
    }});
    const missing = raw.map(value => !Number.isFinite(value));
    const numeric = raw.map((value, index) => {{
      let prepared = missing[index] ? prep.numeric_medians[index] : value;
      const cap = prep.numeric_upper_caps[index];
      if (cap != null) prepared = Math.min(prepared, cap);
      prepared = Math.fround(prepared);
      if (prep.log_columns[index]) prepared = Math.fround(Math.log1p(prepared));
      return prepared;
    }});
    const categories = stage.category_names.map(name => categoryCode(stage, name, inputs[name]));
    const encoded = [];
    for (let column = 0; column < categories.length; column += 1) {{
      for (const candidate of prep.one_hot_categories[column]) {{
        encoded.push(categories[column] === candidate ? 1 : 0);
      }}
    }}
    return Float32Array.from([...numeric, ...missing.map(value => value ? 1 : 0), ...encoded]);
  }}
  async function predict(inputs) {{
    const buffer = await modelBytes();
    const view = new DataView(buffer);
    const approvalProbability = walk(view, approvalInput(inputs), metadata.approval.tree, 0);
    const riskInput = repaymentInput(inputs);
    let riskProbability = 0;
    for (const tree of metadata.repayment_risk.trees) {{
      riskProbability += walk(view, riskInput, tree, 0);
    }}
    riskProbability /= metadata.repayment_risk.trees.length;
    const approval = approvalProbability >= metadata.thresholds.approval ? "Yes" : "No";
    const modelRepayment = riskProbability < metadata.thresholds.repayment_risk ? "Yes" : "No";
    const repayment = approval === "No" ? "No" : modelRepayment;
    const missingFields = [...metadata.repayment_risk.feature_names, ...metadata.repayment_risk.category_names]
      .filter(name => inputs[name] == null);
    const outside = [];
    const prep = metadata.repayment_risk.preprocessing;
    for (let index = 0; index < metadata.repayment_risk.feature_names.length; index += 1) {{
      const name = metadata.repayment_risk.feature_names[index];
      const value = inputs[name];
      const low = prep.training_min[index];
      const high = prep.training_max[index];
      if (value != null && low != null && high != null && !(low <= value && value <= high)) {{
        outside.push({{field: name, value, training_min: low, training_max: high}});
      }}
    }}
    return {{
      model_id: metadata.model_id,
      model_decisions: {{approval, repayment: modelRepayment}},
      decisions: {{approval, repayment}},
      probabilities: {{
        approval_probability: approvalProbability,
        default_risk_probability: riskProbability,
        repayment_likelihood: 1 - riskProbability
      }},
      thresholds: metadata.thresholds,
      imputed_fields: missingFields,
      out_of_range: outside,
      source: "Lending Club historical applications and resolved issued loans",
      target_definition: metadata.metrics.target_definition,
      decision_policy: {{
        id: "approval-required-for-repayment-v1",
        repayment_requires_approval: true,
        repayment_overridden: repayment !== modelRepayment,
        reason: approval === "No" ? "Loan approval is No." : null
      }}
    }};
  }}
  return {{
    metadata,
    predict,
    prepare: {{
      approval: inputs => Array.from(approvalInput(inputs)),
      repayment_risk: inputs => Array.from(repaymentInput(inputs))
    }},
    ready: modelBytes().then(() => true)
  }};
}});
'''
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(source, encoding="utf-8")
    return output_path, len(binary), len(compressed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output, raw_size, packed_size = export(args.bundle, args.output)
    print(f"Exported {output} ({raw_size:,} tree bytes, {packed_size:,} gzip bytes).")


if __name__ == "__main__":
    main()
