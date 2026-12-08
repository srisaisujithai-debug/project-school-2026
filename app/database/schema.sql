-- Select your existing MySQL database before running this file.
-- The application also provides: python setup_database.py
-- All created_at values are UTC; application setup never creates users/databases.

CREATE TABLE IF NOT EXISTS credit_lens_assessments (
    id VARCHAR(36) NOT NULL,
    client_token_hash VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    model_id VARCHAR(80) NOT NULL,
    model_artifact_sha256 VARCHAR(64) NOT NULL,
    PRIMARY KEY (id),
    INDEX ix_credit_lens_assessments_owner_created (client_token_hash, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS credit_lens_assessment_inputs (
    assessment_id VARCHAR(36) NOT NULL,
    submitted_inputs JSON NOT NULL,
    validated_inputs JSON NOT NULL,
    loan_amount DOUBLE NULL,
    annual_inc DOUBLE NULL,
    state VARCHAR(2) NULL,
    PRIMARY KEY (assessment_id),
    FOREIGN KEY (assessment_id) REFERENCES credit_lens_assessments (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS credit_lens_assessment_outputs (
    assessment_id VARCHAR(36) NOT NULL,
    prediction JSON NOT NULL,
    approval_decision VARCHAR(3) NOT NULL,
    repayment_decision VARCHAR(3) NOT NULL,
    approval_probability DOUBLE NOT NULL,
    default_risk_probability DOUBLE NOT NULL,
    repayment_likelihood DOUBLE NOT NULL,
    PRIMARY KEY (assessment_id),
    FOREIGN KEY (assessment_id) REFERENCES credit_lens_assessments (id) ON DELETE CASCADE,
    INDEX ix_credit_lens_outputs_approval (approval_decision, approval_probability),
    INDEX ix_credit_lens_outputs_repayment (repayment_decision, default_risk_probability)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS credit_lens_assessment_revisions (
    assessment_id VARCHAR(36) NOT NULL,
    revision_number INT NOT NULL,
    created_at DATETIME(6) NOT NULL,
    submitted_inputs JSON NOT NULL,
    validated_inputs JSON NOT NULL,
    prediction JSON NOT NULL,
    PRIMARY KEY (assessment_id, revision_number),
    FOREIGN KEY (assessment_id) REFERENCES credit_lens_assessments (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
