"""Application decisions layered on top of the independent model outputs."""

from copy import deepcopy


POLICY_ID = 'approval-required-for-repayment-v1'


def decision_policy_metadata():
    return {'id': POLICY_ID, 'repayment_requires_approval': True}


def apply_decision_policy(prediction):
    """Require approval for repayment Yes, without changing model probabilities.

    The original model decisions stay available for evaluation and for reading
    historical records. Applying this function repeatedly has the same result.
    """
    result = deepcopy(prediction)
    model_decisions = deepcopy(result.get('model_decisions', result['decisions']))
    decisions = dict(model_decisions)
    rejected = decisions.get('approval') == 'No'
    if rejected:
        decisions['repayment'] = 'No'
    result['model_decisions'] = model_decisions
    result['decisions'] = decisions
    result['decision_policy'] = {
        **decision_policy_metadata(),
        'repayment_overridden': decisions.get('repayment') != model_decisions.get('repayment'),
        'reason': 'Loan approval is No.' if rejected else None,
    }
    return result
