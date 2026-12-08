"""Transactional, owner-scoped storage for Credit Lens assessments.

Schema creation is an explicit setup step. Importing this module or constructing
the store never connects to the database or creates tables.
"""

from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from threading import RLock
from typing import Any, Optional
import uuid

from sqlalchemy import (
    Column, DateTime, Double, ForeignKey, Index, Integer, JSON, MetaData, String, Table,
    create_engine, event, false, func, select,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.pool import StaticPool

if __package__:
    from .decision_policy import apply_decision_policy
else:
    from decision_policy import apply_decision_policy


class StorageUnavailable(Exception):
    """The connection, schema or write failed; contains no connection details."""


class AssessmentConflict(Exception):
    """An assessment ID was already used for a different request or owner."""


metadata = MetaData()
assessments = Table(
    "credit_lens_assessments", metadata,
    Column("id", String(36), primary_key=True),
    Column("client_token_hash", String(64), nullable=False),
    Column("created_at", DateTime().with_variant(DATETIME(fsp=6), "mysql"), nullable=False),
    Column("model_id", String(80), nullable=False),
    Column("model_artifact_sha256", String(64), nullable=False),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
)
Index("ix_credit_lens_assessments_owner_created", assessments.c.client_token_hash, assessments.c.created_at)

assessment_inputs = Table(
    "credit_lens_assessment_inputs", metadata,
    Column("assessment_id", String(36), ForeignKey(assessments.c.id, ondelete="CASCADE"), primary_key=True),
    Column("submitted_inputs", JSON, nullable=False),
    Column("validated_inputs", JSON, nullable=False),
    Column("loan_amount", Double),
    Column("annual_inc", Double),
    Column("state", String(2)),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
)

assessment_outputs = Table(
    "credit_lens_assessment_outputs", metadata,
    Column("assessment_id", String(36), ForeignKey(assessments.c.id, ondelete="CASCADE"), primary_key=True),
    Column("prediction", JSON, nullable=False),
    Column("approval_decision", String(3), nullable=False),
    Column("repayment_decision", String(3), nullable=False),
    Column("approval_probability", Double, nullable=False),
    Column("default_risk_probability", Double, nullable=False),
    Column("repayment_likelihood", Double, nullable=False),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
)
Index("ix_credit_lens_outputs_approval", assessment_outputs.c.approval_decision, assessment_outputs.c.approval_probability)
Index("ix_credit_lens_outputs_repayment", assessment_outputs.c.repayment_decision, assessment_outputs.c.default_risk_probability)

assessment_revisions = Table(
    "credit_lens_assessment_revisions", metadata,
    Column("assessment_id", String(36), ForeignKey(assessments.c.id, ondelete="CASCADE"),
           primary_key=True),
    Column("revision_number", Integer, primary_key=True),
    Column("created_at", DateTime().with_variant(DATETIME(fsp=6), "mysql"), nullable=False),
    Column("submitted_inputs", JSON, nullable=False),
    Column("validated_inputs", JSON, nullable=False),
    Column("prediction", JSON, nullable=False),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
)

TABLE_NAMES = tuple(table.name for table in metadata.sorted_tables)
_UNAVAILABLE = "Assessment storage is unavailable. Check the database connection and initialized tables."
_CONFLICT = "This assessment ID has already been used. Start a new assessment."
_JOINED = assessments.join(assessment_inputs).join(assessment_outputs)
DEFAULT_DATABASE_URL = 'mysql+pymysql://credit_lens_app:@127.0.0.1:3306/credit_lens?charset=utf8mb4'


def resolve_database_url(database_url: Optional[str] = None) -> str:
    """Resolve local demo storage using PyMySQL and an empty MySQL password.

    An explicit empty URL disables storage for tests or prediction-only use.
    SQLite URLs remain usable for isolated tests. Passwordless MySQL is limited
    to loopback hosts; it is not a remote deployment configuration. PyMySQL
    supports MySQL 8+ ``caching_sha2_password`` authentication.
    """
    configured = (database_url if database_url is not None else
                  os.environ.get('CREDIT_LENS_DATABASE_URL', DEFAULT_DATABASE_URL))
    if not configured:
        return ''
    url = make_url(configured)
    if url.get_backend_name() == 'mysql':
        if (url.host or '').lower() not in {'localhost', '127.0.0.1', '::1'}:
            raise ValueError('Passwordless MySQL must use a loopback host.')
        url = url.set(drivername='mysql+pymysql', password='')
        url = url.difference_update_query(
            [key for key in url.query if key.lower() in {'password', 'passwd', 'pass'}])
    return url.render_as_string(hide_password=False)


def _json_copy(value: Any) -> Any:
    return json.loads(json.dumps(value, allow_nan=False))


def _same_inputs(first: dict, second: dict) -> bool:
    # JSON comparison distinguishes booleans, numbers and strings, and ignores
    # object-key ordering when an interrupted request is retried.
    options = {"sort_keys": True, "separators": (",", ":"), "allow_nan": False}
    return json.dumps(first, **options) == json.dumps(second, **options)


def _owner_hash(client_token: str) -> str:
    if not isinstance(client_token, str) or not client_token:
        raise ValueError("An assessment client token is required.")
    return hashlib.sha256(client_token.encode("utf-8")).hexdigest()


def _assessment_update_lock_query(assessment_id: str, owner_hash: Optional[str] = None):
    """Lock the parent row while this assessment's revision is allocated."""
    query = select(assessments.c.id).where(assessments.c.id == assessment_id)
    if owner_hash is not None:
        query = query.where(assessments.c.client_token_hash == owner_hash)
    return query.with_for_update()


def _iso_utc(value: datetime) -> str:
    # MySQL DATETIME and SQLite store UTC without a timezone offset.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _record(row) -> dict:
    return {
        "id": row["id"],
        "created_at": _iso_utc(row["created_at"]),
        "inputs": row["submitted_inputs"],
        "validated_inputs": row["validated_inputs"],
        "prediction": apply_decision_policy(row["prediction"]),
        "model_id": row["model_id"],
        "model_artifact_sha256": row["model_artifact_sha256"],
    }


def _summary(row) -> dict:
    return {
        "id": row["id"], "created_at": _iso_utc(row["created_at"]),
        "model_id": row["model_id"], "model_artifact_sha256": row["model_artifact_sha256"],
        "loan_amount": row["loan_amount"], "annual_inc": row["annual_inc"], "state": row["state"],
        "decisions": {"approval": row["approval_decision"],
                      "repayment": "No" if row["approval_decision"] == "No" else row["repayment_decision"]},
        "probabilities": {
            "approval_probability": row["approval_probability"],
            "default_risk_probability": row["default_risk_probability"],
            "repayment_likelihood": row["repayment_likelihood"],
        },
    }


class AssessmentStore:
    def __init__(self, database_url: Optional[str] = None):
        configured_url = (database_url if database_url is not None else
                          os.environ.get("CREDIT_LENS_DATABASE_URL", DEFAULT_DATABASE_URL))
        self.configured = bool(configured_url)
        self.backend = None
        self.available = False
        self.engine = None
        self._sqlite_lock = None
        if not self.configured:
            return
        try:
            url = make_url(resolve_database_url(configured_url))
            self.backend = url.get_backend_name()
            if self.backend not in {"mysql", "sqlite"}:
                self.backend = None
                return
            if url.drivername == "mysql":
                url = url.set(drivername="mysql+pymysql")
            options = {
                "pool_pre_ping": True, "hide_parameters": True,
                "json_serializer": lambda value: json.dumps(value, allow_nan=False),
            }
            if self.backend == "sqlite":
                options["connect_args"] = {"check_same_thread": False, "timeout": 5}
                if url.database in {None, "", ":memory:"}:
                    options["poolclass"] = StaticPool
                self._sqlite_lock = RLock()
            else:
                options.update(pool_size=2, max_overflow=1, pool_timeout=5, pool_recycle=300)
                if url.drivername == "mysql+mysqlconnector":
                    options["connect_args"] = {"connection_timeout": 5}
                else:
                    options["connect_args"] = {"connect_timeout": 5}
                    if url.drivername == "mysql+pymysql":
                        options["connect_args"].update(read_timeout=10, write_timeout=10)
            self.engine = create_engine(url, **options)
            if self.backend == "sqlite":
                @event.listens_for(self.engine, "connect")
                def enable_foreign_keys(connection, _record):
                    cursor = connection.cursor()
                    cursor.execute("PRAGMA foreign_keys=ON")
                    cursor.close()
        except (SQLAlchemyError, ImportError, TypeError, ValueError):
            # A malformed URL or missing driver must not expose its contents or
            # prevent the prediction-only API from loading.
            self.engine = None

    def _guard(self):
        return self._sqlite_lock or nullcontext()

    def _require_engine(self):
        if self.engine is None:
            raise StorageUnavailable(_UNAVAILABLE)
        return self.engine

    def status(self) -> dict:
        """Probe the connection and all required columns, without changing schema."""
        self.available = False
        if self.engine is not None:
            try:
                with self._guard(), self.engine.connect() as connection:
                    connection.execute(select(*assessments.c, *assessment_inputs.c, *assessment_outputs.c)
                                       .select_from(_JOINED).where(false()).limit(1))
                    connection.execute(select(*assessment_revisions.c).where(false()).limit(1))
                self.available = True
            except SQLAlchemyError:
                pass
        return {"configured": self.configured, "available": self.available, "backend": self.backend}

    def create_tables(self):
        """Explicit administrator/setup operation; normal requests never call it."""
        engine = self._require_engine()
        try:
            with self._guard():
                metadata.create_all(engine)
            self.available = True
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def get(self, assessment_id: str, client_token: str) -> Optional[dict]:
        owner = _owner_hash(client_token)
        engine = self._require_engine()
        try:
            with self._guard(), engine.connect() as connection:
                row = connection.execute(
                    select(assessments.c.id, assessments.c.created_at, assessments.c.model_id,
                           assessments.c.model_artifact_sha256, assessment_inputs.c.submitted_inputs,
                           assessment_inputs.c.validated_inputs, assessment_outputs.c.prediction)
                    .select_from(_JOINED)
                    .where(assessments.c.id == str(assessment_id), assessments.c.client_token_hash == owner)
                ).mappings().first()
            self.available = True
            return _record(row) if row is not None else None
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def list(self, client_token: str, limit: int = 20, offset: int = 0) -> dict:
        if isinstance(limit, bool) or isinstance(offset, bool) or not isinstance(limit, int) or not isinstance(offset, int):
            raise ValueError("Pagination requires integer values.")
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Limit must be between 1 and 100; offset must be zero or greater.")
        owner = _owner_hash(client_token)
        engine = self._require_engine()
        statement = select(
            assessments.c.id, assessments.c.created_at, assessments.c.model_id, assessments.c.model_artifact_sha256,
            assessment_inputs.c.loan_amount, assessment_inputs.c.annual_inc, assessment_inputs.c.state,
            assessment_outputs.c.approval_decision, assessment_outputs.c.repayment_decision,
            assessment_outputs.c.approval_probability, assessment_outputs.c.default_risk_probability,
            assessment_outputs.c.repayment_likelihood,
        ).select_from(_JOINED).where(assessments.c.client_token_hash == owner)
        try:
            with self._guard(), engine.begin() as connection:
                total = connection.execute(select(func.count()).select_from(_JOINED)
                                           .where(assessments.c.client_token_hash == owner)).scalar_one()
                rows = connection.execute(statement.order_by(assessments.c.created_at.desc(), assessments.c.id.desc())
                                          .limit(limit).offset(offset)).mappings().all()
            self.available = True
            return {"items": [_summary(row) for row in rows], "total": total, "limit": limit, "offset": offset}
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def list_all(self, limit: int = 20, offset: int = 0) -> dict:
        if isinstance(limit, bool) or isinstance(offset, bool) or not isinstance(limit, int) or not isinstance(offset, int):
            raise ValueError("Pagination requires integer values.")
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Limit must be between 1 and 100; offset must be zero or greater.")
        engine = self._require_engine()
        statement = select(
            assessments.c.id, assessments.c.created_at, assessments.c.model_id, assessments.c.model_artifact_sha256,
            assessment_inputs.c.loan_amount, assessment_inputs.c.annual_inc, assessment_inputs.c.state,
            assessment_outputs.c.approval_decision, assessment_outputs.c.repayment_decision,
            assessment_outputs.c.approval_probability, assessment_outputs.c.default_risk_probability,
            assessment_outputs.c.repayment_likelihood,
        ).select_from(_JOINED)
        try:
            with self._guard(), engine.begin() as connection:
                total = connection.execute(select(func.count()).select_from(_JOINED)).scalar_one()
                rows = connection.execute(statement.order_by(assessments.c.created_at.desc(), assessments.c.id.desc())
                                          .limit(limit).offset(offset)).mappings().all()
            self.available = True
            return {"items": [_summary(row) for row in rows], "total": total, "limit": limit, "offset": offset}
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def get_any(self, assessment_id: str) -> Optional[dict]:
        engine = self._require_engine()
        try:
            with self._guard(), engine.connect() as connection:
                row = connection.execute(
                    select(assessments.c.id, assessments.c.created_at, assessments.c.model_id,
                           assessments.c.model_artifact_sha256, assessment_inputs.c.submitted_inputs,
                           assessment_inputs.c.validated_inputs, assessment_outputs.c.prediction)
                    .select_from(_JOINED)
                    .where(assessments.c.id == str(assessment_id))
                ).mappings().first()
            self.available = True
            return _record(row) if row is not None else None
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def update(self, assessment_id: str, submitted_inputs: dict, validated_inputs: dict,
               prediction: dict, model_sha256: str, client_token: Optional[str] = None) -> Optional[dict]:
        assessment_id = str(uuid.UUID(str(assessment_id)))
        owner = _owner_hash(client_token) if client_token is not None else None
        submitted = _json_copy(submitted_inputs)
        validated = _json_copy(validated_inputs)
        output = _json_copy(apply_decision_policy(prediction))
        engine = self._require_engine()
        try:
            with self._guard(), engine.begin() as connection:
                exists = connection.execute(_assessment_update_lock_query(assessment_id, owner)).first()
                if exists is None:
                    return None
                revision_number = connection.execute(
                    select(func.max(assessment_revisions.c.revision_number))
                    .where(assessment_revisions.c.assessment_id == assessment_id)
                ).scalar_one() or 0
                revised_at = datetime.now(timezone.utc).replace(tzinfo=None)
                connection.execute(assessments.update().where(assessments.c.id == assessment_id).values(
                    model_id=output["model_id"], model_artifact_sha256=model_sha256,
                ))
                connection.execute(assessment_revisions.insert().values(
                    assessment_id=assessment_id, revision_number=revision_number + 1,
                    created_at=revised_at, submitted_inputs=submitted,
                    validated_inputs=validated, prediction=output,
                ))
                connection.execute(assessment_inputs.update()
                                   .where(assessment_inputs.c.assessment_id == assessment_id).values(
                    submitted_inputs=submitted, validated_inputs=validated,
                    loan_amount=validated.get("loan_amount"), annual_inc=validated.get("annual_inc"),
                    state=validated.get("state"),
                ))
                connection.execute(assessment_outputs.update()
                                   .where(assessment_outputs.c.assessment_id == assessment_id).values(
                    prediction=output, approval_decision=output["decisions"]["approval"],
                    repayment_decision=output["decisions"]["repayment"],
                    approval_probability=output["probabilities"]["approval_probability"],
                    default_risk_probability=output["probabilities"]["default_risk_probability"],
                    repayment_likelihood=output["probabilities"]["repayment_likelihood"],
                ))
            self.available = True
            return self.get(assessment_id, client_token) if client_token is not None else self.get_any(assessment_id)
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def get_revisions(self, assessment_id: str, client_token: Optional[str] = None) -> Optional[list]:
        engine = self._require_engine()
        owner = _owner_hash(client_token) if client_token is not None else None
        try:
            with self._guard(), engine.connect() as connection:
                query = select(assessments.c.id).where(assessments.c.id == assessment_id)
                if owner is not None:
                    query = query.where(assessments.c.client_token_hash == owner)
                exists = connection.execute(query).first()
                if exists is None:
                    return None
                rows = connection.execute(
                    select(assessment_revisions.c.revision_number,
                           assessment_revisions.c.created_at,
                           assessment_revisions.c.submitted_inputs,
                           assessment_revisions.c.validated_inputs,
                           assessment_revisions.c.prediction)
                    .where(assessment_revisions.c.assessment_id == assessment_id)
                    .order_by(assessment_revisions.c.revision_number.desc())
                ).mappings().all()
            self.available = True
            return [{
                "revision_number": row["revision_number"],
                "created_at": _iso_utc(row["created_at"]),
                "inputs": row["submitted_inputs"],
                "validated_inputs": row["validated_inputs"],
                "prediction": apply_decision_policy(row["prediction"]),
            } for row in rows]
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def delete_any(self, assessment_id: str) -> bool:
        assessment_id = str(uuid.UUID(str(assessment_id)))
        engine = self._require_engine()
        try:
            with self._guard(), engine.begin() as connection:
                result = connection.execute(assessments.delete().where(assessments.c.id == assessment_id))
            self.available = True
            return result.rowcount > 0
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def delete(self, assessment_id: str, client_token: str) -> bool:
        assessment_id = str(uuid.UUID(str(assessment_id)))
        owner = _owner_hash(client_token)
        engine = self._require_engine()
        try:
            with self._guard(), engine.begin() as connection:
                result = connection.execute(assessments.delete().where(
                    assessments.c.id == assessment_id,
                    assessments.c.client_token_hash == owner,
                ))
            self.available = True
            return result.rowcount > 0
        except SQLAlchemyError:
            self.available = False
            raise StorageUnavailable(_UNAVAILABLE) from None

    def save(self, assessment_id: str, client_token: str, submitted_inputs: dict,
             validated_inputs: dict, prediction: dict, model_sha256: str) -> dict:
        assessment_id = str(uuid.UUID(str(assessment_id)))
        owner = _owner_hash(client_token)
        submitted = _json_copy(submitted_inputs)
        validated = _json_copy(validated_inputs)
        output = _json_copy(apply_decision_policy(prediction))
        engine = self._require_engine()
        with self._guard():
            existing = self.get(assessment_id, client_token)
            if existing is not None:
                if _same_inputs(existing["inputs"], submitted):
                    return existing
                raise AssessmentConflict(_CONFLICT)
            created_at = datetime.now(timezone.utc).replace(tzinfo=None)
            try:
                with engine.begin() as connection:
                    connection.execute(assessments.insert().values(
                        id=assessment_id, client_token_hash=owner, created_at=created_at,
                        model_id=output["model_id"], model_artifact_sha256=model_sha256,
                    ))
                    connection.execute(assessment_revisions.insert().values(
                        assessment_id=assessment_id, revision_number=1,
                        created_at=created_at, submitted_inputs=submitted,
                        validated_inputs=validated, prediction=output,
                    ))
                    connection.execute(assessment_inputs.insert().values(
                        assessment_id=assessment_id, submitted_inputs=submitted, validated_inputs=validated,
                        loan_amount=validated.get("loan_amount"), annual_inc=validated.get("annual_inc"),
                        state=validated.get("state"),
                    ))
                    connection.execute(assessment_outputs.insert().values(
                        assessment_id=assessment_id, prediction=output,
                        approval_decision=output["decisions"]["approval"],
                        repayment_decision=output["decisions"]["repayment"],
                        approval_probability=output["probabilities"]["approval_probability"],
                        default_risk_probability=output["probabilities"]["default_risk_probability"],
                        repayment_likelihood=output["probabilities"]["repayment_likelihood"],
                    ))
            except IntegrityError:
                # Another request may have committed the same retry ID while
                # this transaction waited. Its transaction is now rolled back.
                existing = self.get(assessment_id, client_token)
                if existing is not None and _same_inputs(existing["inputs"], submitted):
                    return existing
                try:
                    with engine.connect() as connection:
                        occupied = connection.execute(select(assessments.c.id)
                                                      .where(assessments.c.id == assessment_id)).first()
                except SQLAlchemyError:
                    self.available = False
                    raise StorageUnavailable(_UNAVAILABLE) from None
                if occupied is not None:
                    raise AssessmentConflict(_CONFLICT) from None
                self.available = False
                raise StorageUnavailable(_UNAVAILABLE) from None
            except SQLAlchemyError:
                self.available = False
                raise StorageUnavailable(_UNAVAILABLE) from None
            self.available = True
            return {
                "id": assessment_id, "created_at": _iso_utc(created_at), "inputs": submitted,
                "validated_inputs": validated, "prediction": output, "model_id": output["model_id"],
                "model_artifact_sha256": model_sha256,
            }

    def close(self):
        if self.engine is not None:
            self.engine.dispose()
        self.available = False
