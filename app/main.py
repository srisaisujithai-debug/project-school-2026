"""Serve the current Lending Club Decision Tree and Random Forest models."""

from copy import deepcopy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional
from uuid import UUID, uuid4
import warnings

import joblib
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model, model_validator
from sklearn.exceptions import InconsistentVersionWarning
from starlette.responses import JSONResponse, RedirectResponse, Response

if __package__:
    from .decision_policy import decision_policy_metadata
    from .database import AssessmentConflict, AssessmentStore, StorageUnavailable
    from .inference import score
else:
    from decision_policy import decision_policy_metadata
    from database import AssessmentConflict, AssessmentStore, StorageUnavailable
    from inference import score

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / '.env', override=False)


class AssessmentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    assessment_id: UUID = Field(default_factory=uuid4, description='Reuse this UUID when retrying the same assessment.')
    inputs: Dict[str, Any]


class AssessmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    inputs: Dict[str, Any]


def browser_token(x_client_token: Optional[str] = Header(default=None, alias='X-Client-Token')):
    if not x_client_token or not re.fullmatch(r'[0-9a-f]{64}', x_client_token):
        raise HTTPException(status_code=401, detail='A valid browser access key is required for saved assessments.')
    return x_client_token


class FiniteInput(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

    @model_validator(mode='before')
    @classmethod
    def reject_boolean_numbers(cls, values):
        if isinstance(values, dict):
            for name, value in values.items():
                if isinstance(value, bool):
                    raise ValueError(f'{name} must contain a number or category.')
        return values


def validation_details(errors, prefix=()):
    """Keep useful field errors without echoing non-JSON input or exceptions.

    Pydantic's error ``input`` can contain numeric NaN/Infinity, while ``ctx``
    can contain a ValueError. Neither belongs in a strict JSON response.
    """
    return [
        {'type': item['type'], 'loc': [*prefix, *item.get('loc', ())],
         'msg': item['msg']}
        for item in errors
    ]


def create_input_model(contract):
    fields = {}
    for item in contract['numeric_fields']:
        required = item.get('required', False)
        fields[item['name']] = (
            (int if item.get('integer') else float) if required else
            (Optional[int] if item.get('integer') else Optional[float]),
            Field(... if required else None, ge=item.get('min', 0), le=item.get('max') if item.get('max') is not None else 1e9,
                  description=item['label'] + (f" ({item['unit']})" if item.get('unit') else '')),
        )
    for item in contract['categorical_fields']:
        fields[item['name']] = (
            str if item.get('required') else Optional[str],
            Field(... if item.get('required') else None, description=item['label'] + '. Values: ' + ', '.join(item['choices'])),
        )
    return create_model('ApplicantInput', __base__=FiniteInput, **fields)


def create_app(bundle_path=None, static_directory=None, database_url=None, store=None, shared_records=None):
    path = Path(bundle_path or ROOT.parent / 'models' / 'model.pkl')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', InconsistentVersionWarning)
            bundle = joblib.load(path)
    except InconsistentVersionWarning as error:
        raise RuntimeError(
            f'The saved model requires scikit-learn {error.original_sklearn_version}; '
            f'this process is using {error.current_sklearn_version}. '
            "Install app/requirements.txt with the server's Python interpreter "
            'and restart the service.'
        ) from error
    if not {'model_id', 'feature_contract', 'approval', 'repayment_risk', 'metrics'} <= bundle.keys():
        raise RuntimeError('The model artifact is missing the Lending Club scoring contract.')
    contract = deepcopy(bundle['feature_contract'])
    for field in contract['categorical_fields']:
        field['choices'] = field.get('choices', field.get('values', []))
    contract['required_fields'] = [field['name'] for field in
                                   contract['numeric_fields'] + contract['categorical_fields']
                                   if field.get('required')]
    Input = create_input_model(contract)
    example_path = path.parent / 'example_input.json'
    example = json.loads(example_path.read_text()) if example_path.exists() else {}
    if 'input' in example and isinstance(example['input'], dict):
        example = example['input']
    public_metrics = deepcopy(bundle['metrics'])
    model_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    public_metrics['model_id'] = bundle['model_id']
    public_metrics['model_artifact_sha256'] = model_sha256
    public_metrics['application_decision_policy'] = decision_policy_metadata()
    public_metrics['metrics_scope'] = ('Independent model decisions before the approval-dependent repayment rule. '
                                      'Accuracy of the combined application workflow has not been evaluated.')
    public_metrics['current_test_accuracy_percent'] = {
        name:round(value, 2) for name,value in public_metrics['current_test_accuracy_percent'].items()
    }
    source = bundle['source']
    public_metrics['dataset'] = {
        'source_name':source['dataset'],
        'cleaned_source_rows':source['cleaned_source_records'],
        'quarter_rows':source['quarter_approval_records'],
        'risk_resolved_rows':source['quarter_resolved_accepted_records'],
        'approval_fit_rows':bundle['approval']['fit_rows'],
        'risk_fit_rows':bundle['repayment_risk']['fit_rows'],
        'currency':'USD',
    }
    app = FastAPI(
        title='Credit Lens Loan Classification API',
        description='Decision Tree historical approval and Random Forest loan-term repayment classification from Lending Club data. Yes/No decisions include reference probabilities. Metrics describe the recorded validation and test cohorts.',
        version='5.5.0',
    )
    shared_records_enabled = (
        os.environ.get('CREDIT_LENS_SHARED_RECORDS') == 'local-demo'
        if shared_records is None else shared_records
    )
    allowed_origins = (
        [os.environ.get('CREDIT_LENS_LOCAL_ORIGIN', 'http://127.0.0.1:8001')]
        if shared_records_enabled else ['*']
    )
    app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_credentials=False,
                       allow_methods=['GET','POST','PUT','DELETE'],
                       allow_headers=['Content-Type', 'X-Client-Token'])
    app.state.bundle = bundle
    app.state.input_model = Input
    app.state.store = store if store is not None else AssessmentStore(database_url)
    app.state.shared_records_enabled = shared_records_enabled

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(_request, error):
        return JSONResponse(status_code=422,
                            content={'detail': validation_details(error.errors())})

    @app.middleware('http')
    async def private_assessment_responses(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith('/api/assessments'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(StorageUnavailable)
    async def storage_unavailable(_request, _error):
        detail = ('MySQL storage is unavailable. Check the database connection and run setup_database.py.'
                  if app.state.store.configured else
                  'MySQL storage is not configured. Set CREDIT_LENS_DATABASE_URL on the server and run setup_database.py.')
        return JSONResponse(status_code=503, content={'detail':detail})

    @app.exception_handler(AssessmentConflict)
    async def assessment_conflict(_request, _error):
        return JSONResponse(status_code=409, content={
            'detail':'This assessment ID is already in use. Use a new ID for a different assessment.'})

    def validate_categories(values):
        for item in contract['categorical_fields']:
            name = item['name']
            value = values.get(name)
            if value is None:
                continue
            choices = {choice.casefold():choice for choice in item['choices']}
            normalized = str(value).strip().casefold()
            if normalized not in choices:
                raise HTTPException(status_code=422, detail=f"{name} must be one of {', '.join(item['choices'])}.")
            values[name] = choices[normalized]
        return values

    app.state.validate_categories = validate_categories

    @app.get('/', include_in_schema=False)
    def home():
        return RedirectResponse('/dashboard/', status_code=307)

    @app.get('/health')
    def health():
        return {'status':'ok', 'application_id':'credit-lens-sdcfinal', 'application_version':app.version,
                'models_loaded':['approval','repayment_risk'],
                'algorithms':{'approval':'Decision Tree','repayment_risk':'Random Forest'},
                'model_id':bundle['model_id'], 'model_artifact_sha256':model_sha256,
                'persistence':app.state.store.status(),
                'application_decision_policy':decision_policy_metadata(),
                'shared_records_management_enabled':app.state.shared_records_enabled}

    @app.get('/metrics')
    def metrics():
        return public_metrics

    @app.get('/schema')
    def schema():
        return {**contract, 'model_id':bundle['model_id'], 'source':bundle.get('source')}

    @app.get('/example')
    def example_input():
        return example

    @app.post('/predict')
    def predict(applicant: Input):
        values = validate_categories(applicant.model_dump())
        return score(bundle, values)

    @app.post('/api/assessments', status_code=201, summary='Predict and save an assessment')
    def create_assessment(request: AssessmentRequest, token: str = Depends(browser_token)):
        try:
            applicant = Input.model_validate(request.inputs)
        except ValidationError as error:
            details = validation_details(error.errors(), prefix=('body', 'inputs'))
            raise HTTPException(status_code=422, detail=details) from error
        values = validate_categories(applicant.model_dump())
        prediction = score(bundle, values)
        return app.state.store.save(
            assessment_id=str(request.assessment_id), client_token=token,
            submitted_inputs=request.inputs, validated_inputs=values,
            prediction=prediction, model_sha256=model_sha256,
        )

    @app.get('/api/assessments', summary='List saved assessments')
    def list_assessments(limit: int = Query(default=20, ge=1, le=100),
                         offset: int = Query(default=0, ge=0),
                         token: Optional[str] = Header(default=None, alias='X-Client-Token')):
        if app.state.shared_records_enabled:
            return app.state.store.list_all(limit=limit, offset=offset)
        return app.state.store.list(client_token=browser_token(token), limit=limit, offset=offset)

    @app.get('/api/assessments/{assessment_id}', summary='Open a saved assessment')
    def get_assessment(assessment_id: UUID,
                       token: Optional[str] = Header(default=None, alias='X-Client-Token')):
        if app.state.shared_records_enabled:
            record = app.state.store.get_any(str(assessment_id))
        else:
            record = app.state.store.get(str(assessment_id), browser_token(token))
        if record is None:
            raise HTTPException(status_code=404, detail='Assessment not found.')
        return record

    @app.get('/api/assessments/{assessment_id}/revisions',
             summary='Read an assessment revision history')
    def get_assessment_revisions(assessment_id: UUID,
                                 token: Optional[str] = Header(default=None, alias='X-Client-Token')):
        if app.state.shared_records_enabled:
            revisions = app.state.store.get_revisions(str(assessment_id))
        else:
            revisions = app.state.store.get_revisions(str(assessment_id), browser_token(token))
        if revisions is None:
            raise HTTPException(status_code=404, detail='Assessment not found.')
        return {'assessment_id': str(assessment_id), 'revisions': revisions}

    @app.put('/api/assessments/{assessment_id}', summary='Update and rescore a saved assessment')
    def update_assessment(assessment_id: UUID, request: AssessmentUpdateRequest,
                          token: Optional[str] = Header(default=None, alias='X-Client-Token')):
        try:
            applicant = Input.model_validate(request.inputs)
        except ValidationError as error:
            details = validation_details(error.errors(), prefix=('body', 'inputs'))
            raise HTTPException(status_code=422, detail=details) from error
        values = validate_categories(applicant.model_dump())
        prediction = score(bundle, values)
        owner_token = None if app.state.shared_records_enabled else browser_token(token)
        record = app.state.store.update(
            assessment_id=str(assessment_id), submitted_inputs=request.inputs,
            validated_inputs=values, prediction=prediction, model_sha256=model_sha256,
            client_token=owner_token,
        )
        if record is None:
            raise HTTPException(status_code=404, detail='Assessment not found.')
        return record

    @app.delete('/api/assessments/{assessment_id}', status_code=204, summary='Delete a saved assessment')
    def delete_assessment(assessment_id: UUID,
                          token: Optional[str] = Header(default=None, alias='X-Client-Token')):
        deleted = (app.state.store.delete_any(str(assessment_id))
                   if app.state.shared_records_enabled else
                   app.state.store.delete(str(assessment_id), browser_token(token)))
        if not deleted:
            raise HTTPException(status_code=404, detail='Assessment not found.')
        return Response(status_code=204)

    # Load the verified example directly in Swagger's request-body editor.
    def openapi():
        if app.openapi_schema is None:
            from fastapi.openapi.utils import get_openapi
            document = get_openapi(title=app.title, version=app.version,
                                   description=app.description, routes=app.routes)
            body = document['paths']['/predict']['post']['requestBody']['content']['application/json']
            body['example'] = example
            app.openapi_schema = document
        return app.openapi_schema

    app.openapi = openapi
    static_path = Path(static_directory) if static_directory else ROOT.parent / 'frontend'
    if not static_path.exists():
        static_path = ROOT.parent / 'dist'
    if static_path.exists():
        app.mount('/dashboard', StaticFiles(directory=static_path, html=True), name='dashboard')
    else:
        # Vercel serves frontend/ through its CDN outside the Python function.
        @app.get('/dashboard', include_in_schema=False)
        @app.get('/dashboard/', include_in_schema=False)
        def dashboard():
            return RedirectResponse('/index.html', status_code=307)
    return app


app = create_app()
