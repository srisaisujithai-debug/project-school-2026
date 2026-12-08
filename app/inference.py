"""Scoring functions shared by the deployed and local Credit Lens services."""

import math

import numpy as np

if __package__:
    from .decision_policy import apply_decision_policy
else:
    from decision_policy import apply_decision_policy


def category_code(stage, name, value):
    labels = stage['category_labels'][name]
    normalized = '' if value is None else str(value).strip().casefold()
    for code, label in labels.items():
        if str(label).strip().casefold() == normalized:
            return int(code)
    return -1


def raw_vector(stage, values):
    numeric = [np.nan if values.get(name) is None else values[name]
               for name in stage['feature_names']]
    categories = [category_code(stage, name, values.get(name))
                  for name in stage['category_names']]
    return np.asarray([numeric + categories], dtype=np.float32)


def risk_values(stage, raw):
    parameters = stage['preprocessing']
    count = len(stage['feature_names'])
    numeric = raw[:, :count]
    missing = ~np.isfinite(numeric)
    numeric = np.where(missing, parameters['numeric_medians'], numeric)
    caps = np.asarray([np.inf if cap is None else cap
                       for cap in parameters['numeric_upper_caps']])
    numeric = np.minimum(numeric, caps).astype(np.float32)
    logs = np.asarray(parameters['log_columns'], dtype=bool)
    numeric[:, logs] = np.log1p(numeric[:, logs])
    pieces = [numeric, missing.astype(np.float32)]
    categories = raw[:, count:]
    encoded_categories = parameters['category_values'] if parameters['native_categories'] else parameters['one_hot_categories']
    for column, codes in zip(categories.T, encoded_categories):
        if parameters['native_categories']:
            encoded = np.full(len(column), np.nan, dtype=np.float32)
            for index, code in enumerate(codes):
                encoded[column == code] = index
            pieces.append(encoded[:, None])
        else:
            pieces.append(np.column_stack([column == code for code in codes]).astype(np.float32))
    prepared = np.column_stack(pieces)
    if 'scale_mean' in parameters:
        prepared -= parameters['scale_mean']
        prepared /= parameters['scale_std']
    return prepared


def score(bundle, values):
    approval = bundle['approval']
    repayment = bundle['repayment_risk']
    approval_probability = float(approval['estimator'].predict_proba(raw_vector(approval, values))[0, 1])
    risk_probability = float(repayment['estimator'].predict_proba(
        risk_values(repayment, raw_vector(repayment, values)))[0, 1])
    if not all(math.isfinite(value) and 0 <= value <= 1
               for value in (approval_probability, risk_probability)):
        raise RuntimeError('Model probabilities must be finite values from zero to one.')
    missing_fields = [name for name in repayment['feature_names'] + repayment['category_names']
                      if values.get(name) is None]
    parameters = repayment['preprocessing']
    outside = []
    for index, name in enumerate(repayment['feature_names']):
        value = values.get(name)
        low = parameters['training_min'][index]
        high = parameters['training_max'][index]
        if value is not None and low is not None and high is not None and not low <= value <= high:
            outside.append({'field':name, 'value':value, 'training_min':low, 'training_max':high})
    return apply_decision_policy({
        'model_id':bundle['model_id'],
        'decisions': {
            'approval':'Yes' if approval_probability >= approval['threshold'] else 'No',
            'repayment':'Yes' if risk_probability < repayment['threshold'] else 'No',
        },
        'probabilities': {
            'approval_probability':approval_probability,
            'default_risk_probability':risk_probability,
            'repayment_likelihood':1-risk_probability,
        },
        'thresholds': {'approval':approval['threshold'], 'default_risk':repayment['threshold']},
        'imputed_fields':missing_fields,
        'out_of_range':outside,
        'source':'Lending Club historical applications and resolved issued loans',
        'target_definition':bundle['metrics'].get('target_definition', 'Historical approval and loan-term Fully Paid versus Charged Off or Default'),
    })
