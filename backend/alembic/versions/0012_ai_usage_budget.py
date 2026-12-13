"""AI usage ledger and monthly shared budget; additive migration."""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE ai_budget_periods (
        period_start DATE NOT NULL,
        starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
        ends_at TIMESTAMP WITH TIME ZONE NOT NULL,
        limit_usd NUMERIC(24,  12) NOT NULL,
        usage_charged_usd NUMERIC(24,  12) DEFAULT '0' NOT NULL,
        provisional_charged_usd NUMERIC(24,  12) DEFAULT '0' NOT NULL,
        reserved_usd NUMERIC(24,  12) DEFAULT '0' NOT NULL,
        accounting_anomaly BOOLEAN DEFAULT 'false' NOT NULL,
        anomaly_acknowledged_at TIMESTAMP WITH TIME ZONE,
        anomaly_acknowledged_by UUID,
        CONSTRAINT pk_ai_budget_periods PRIMARY KEY (period_start),
        CONSTRAINT ck_ai_budget_periods_ai_period_bounds CHECK (starts_at < ends_at AND
        extract(day from period_start)=1),
        CONSTRAINT ck_ai_budget_periods_ai_period_limit_valid CHECK (limit_usd >= 0 AND
        limit_usd <= 1000000),
        CONSTRAINT ck_ai_budget_periods_ai_period_usage_charged_usd_valid CHECK
        (usage_charged_usd >= 0 AND usage_charged_usd < 'Infinity'::numeric),
        CONSTRAINT ck_ai_budget_periods_ai_period_provisional_charged_usd_valid CHECK
        (provisional_charged_usd >= 0 AND provisional_charged_usd < 'Infinity'::numeric),
        CONSTRAINT ck_ai_budget_periods_ai_period_reserved_usd_valid CHECK (reserved_usd >= 0
        AND reserved_usd < 'Infinity'::numeric),
        CONSTRAINT fk_ai_budget_periods_anomaly_acknowledged_by_accounts FOREIGN
        KEY(anomaly_acknowledged_by) REFERENCES accounts (id) ON DELETE SET NULL
        )
        """)
    op.execute("""
        CREATE TABLE ai_price_revisions (
        id UUID NOT NULL,
        scope VARCHAR(16) NOT NULL,
        provider_key VARCHAR(64),
        requested_model VARCHAR(200),
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        created_by UUID,
        input_rate NUMERIC(18,  6) NOT NULL,
        cache_read_rate NUMERIC(18,  6) NOT NULL,
        cache_write_rate NUMERIC(18,  6) NOT NULL,
        output_rate NUMERIC(18,  6) NOT NULL,
        CONSTRAINT pk_ai_price_revisions PRIMARY KEY (id),
        CONSTRAINT ck_ai_price_revisions_input_rate_valid CHECK (input_rate >= 0 AND input_rate
        <= 1000000),
        CONSTRAINT ck_ai_price_revisions_cache_read_rate_valid CHECK (cache_read_rate >= 0 AND
        cache_read_rate <= 1000000),
        CONSTRAINT ck_ai_price_revisions_cache_write_rate_valid CHECK (cache_write_rate >= 0 AND
        cache_write_rate <= 1000000),
        CONSTRAINT ck_ai_price_revisions_output_rate_valid CHECK (output_rate >= 0 AND
        output_rate <= 1000000),
        CONSTRAINT ck_ai_price_revisions_ai_price_scope_valid CHECK ((scope='DEFAULT' AND
        provider_key IS NULL AND requested_model IS NULL) OR (scope='OVERRIDE' AND provider_key
        IS NOT NULL AND requested_model IS NOT NULL)),
        CONSTRAINT fk_ai_price_revisions_created_by_accounts FOREIGN KEY(created_by) REFERENCES
        accounts (id) ON DELETE SET NULL
        )
        """)
    op.execute("""
        CREATE TABLE ai_price_overrides (
        provider_key VARCHAR(64) NOT NULL,
        requested_model VARCHAR(200) NOT NULL,
        revision_id UUID NOT NULL,
        CONSTRAINT pk_ai_price_overrides PRIMARY KEY (provider_key,  requested_model),
        CONSTRAINT fk_ai_price_overrides_revision_id_ai_price_revisions FOREIGN KEY(revision_id)
        REFERENCES ai_price_revisions (id)
        )
        """)
    op.execute("""
        CREATE TABLE ai_usage_calls (
        id UUID NOT NULL,
        period_start DATE NOT NULL,
        started_at TIMESTAMP WITH TIME ZONE NOT NULL,
        dispatched_at TIMESTAMP WITH TIME ZONE,
        finished_at TIMESTAMP WITH TIME ZONE,
        lease_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
        operation VARCHAR(32) NOT NULL,
        execution_source VARCHAR(8) NOT NULL,
        actor_id UUID,
        provider_key VARCHAR(64) NOT NULL,
        provider_alias VARCHAR(64) NOT NULL,
        requested_model VARCHAR(200) NOT NULL,
        reported_model VARCHAR(200),
        price_revision_id UUID NOT NULL,
        input_ceiling BIGINT NOT NULL,
        output_cap BIGINT NOT NULL,
        reserved_usd NUMERIC(24,  12) NOT NULL,
        charged_usd NUMERIC(24,  12) DEFAULT '0' NOT NULL,
        input_tokens BIGINT,
        output_tokens BIGINT,
        ordinary_input_tokens BIGINT,
        cache_read_tokens BIGINT,
        cache_write_tokens BIGINT,
        cache_detail VARCHAR(16) DEFAULT 'UNKNOWN' NOT NULL,
        transport_status VARCHAR(16) NOT NULL,
        charge_basis VARCHAR(16) NOT NULL,
        duration_ms BIGINT,
        error_code VARCHAR(64),
        input_rate NUMERIC(18,  6) NOT NULL,
        cache_read_rate NUMERIC(18,  6) NOT NULL,
        cache_write_rate NUMERIC(18,  6) NOT NULL,
        output_rate NUMERIC(18,  6) NOT NULL,
        CONSTRAINT pk_ai_usage_calls PRIMARY KEY (id),
        CONSTRAINT ck_ai_usage_calls_input_rate_valid CHECK (input_rate >= 0 AND input_rate <=
        1000000),
        CONSTRAINT ck_ai_usage_calls_cache_read_rate_valid CHECK (cache_read_rate >= 0 AND
        cache_read_rate <= 1000000),
        CONSTRAINT ck_ai_usage_calls_cache_write_rate_valid CHECK (cache_write_rate >= 0 AND
        cache_write_rate <= 1000000),
        CONSTRAINT ck_ai_usage_calls_output_rate_valid CHECK (output_rate >= 0 AND output_rate
        <= 1000000),
        CONSTRAINT ck_ai_usage_calls_ai_call_operation CHECK (operation IN ('cv_parse',
        'cv_score', 'job_draft', 'candidate_compare', 'interview_questions',
        'reschedule_extract')),
        CONSTRAINT ck_ai_usage_calls_ai_call_source CHECK (execution_source IN ('API',
        'WORKER')),
        CONSTRAINT ck_ai_usage_calls_ai_call_status CHECK (transport_status IN ('RESERVED',
        'DISPATCHED', 'SUCCEEDED', 'FAILED', 'UNKNOWN', 'BLOCKED')),
        CONSTRAINT ck_ai_usage_calls_ai_call_basis CHECK (charge_basis IN ('RESERVED', 'USAGE',
        'PROVISIONAL', 'ZERO')),
        CONSTRAINT ck_ai_usage_calls_ai_call_cache_detail CHECK (cache_detail IN ('COMPLETE',
        'PARTIAL', 'UNKNOWN')),
        CONSTRAINT ck_ai_usage_calls_ai_call_money CHECK (reserved_usd >= 0 AND reserved_usd <
        'Infinity'::numeric AND charged_usd >= 0 AND charged_usd < 'Infinity'::numeric),
        CONSTRAINT ck_ai_usage_calls_ai_call_bounds CHECK (input_ceiling > 0 AND output_cap >
        0),
        CONSTRAINT ck_ai_usage_calls_ai_call_input_tokens_valid CHECK (input_tokens IS NULL OR
        input_tokens >= 0),
        CONSTRAINT ck_ai_usage_calls_ai_call_output_tokens_valid CHECK (output_tokens IS NULL OR
        output_tokens >= 0),
        CONSTRAINT ck_ai_usage_calls_ai_call_ordinary_input_tokens_valid CHECK
        (ordinary_input_tokens IS NULL OR ordinary_input_tokens >= 0),
        CONSTRAINT ck_ai_usage_calls_ai_call_cache_read_tokens_valid CHECK (cache_read_tokens IS
        NULL OR cache_read_tokens >= 0),
        CONSTRAINT ck_ai_usage_calls_ai_call_cache_write_tokens_valid CHECK (cache_write_tokens
        IS NULL OR cache_write_tokens >= 0),
        CONSTRAINT ck_ai_usage_calls_ai_call_duration_ms_valid CHECK (duration_ms IS NULL OR
        duration_ms >= 0),
        CONSTRAINT fk_ai_usage_calls_period_start_ai_budget_periods FOREIGN KEY(period_start)
        REFERENCES ai_budget_periods (period_start),
        CONSTRAINT fk_ai_usage_calls_actor_id_accounts FOREIGN KEY(actor_id) REFERENCES accounts
        (id) ON DELETE SET NULL,
        CONSTRAINT fk_ai_usage_calls_price_revision_id_ai_price_revisions FOREIGN
        KEY(price_revision_id) REFERENCES ai_price_revisions (id)
        )
        """)
    op.execute("""
        CREATE INDEX ix_ai_calls_actor_time ON ai_usage_calls (actor_id,  started_at)
        """)
    op.execute("""
        CREATE INDEX ix_ai_calls_model_time ON ai_usage_calls (provider_key,  requested_model,
        started_at)
        """)
    op.execute("""
        CREATE INDEX ix_ai_calls_operation_time ON ai_usage_calls (operation,  started_at)
        """)
    op.execute("""
        CREATE INDEX ix_ai_calls_period_basis ON ai_usage_calls (period_start,  charge_basis)
        """)
    op.execute("""
        CREATE INDEX ix_ai_calls_recovery ON ai_usage_calls (transport_status,
        lease_expires_at)
        """)
    op.execute("""
        CREATE INDEX ix_ai_calls_time ON ai_usage_calls (started_at,  id)
        """)
    op.execute("""
        CREATE TABLE ai_usage_policy (
        id SERIAL NOT NULL,
        currency VARCHAR(3) DEFAULT 'USD' NOT NULL,
        monthly_limit_usd NUMERIC(24,  12) NOT NULL,
        default_price_revision_id UUID NOT NULL,
        version INTEGER DEFAULT '1' NOT NULL,
        tracking_started_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        updated_by UUID,
        CONSTRAINT pk_ai_usage_policy PRIMARY KEY (id),
        CONSTRAINT ck_ai_usage_policy_ai_policy_singleton CHECK (id=1 AND currency='USD' AND
        version>0),
        CONSTRAINT ck_ai_usage_policy_ai_policy_limit_valid CHECK (monthly_limit_usd >= 0 AND
        monthly_limit_usd <= 1000000),
        CONSTRAINT fk_ai_usage_policy_default_price_revision_id_ai_price_revisions FOREIGN
        KEY(default_price_revision_id) REFERENCES ai_price_revisions (id),
        CONSTRAINT fk_ai_usage_policy_updated_by_accounts FOREIGN KEY(updated_by) REFERENCES
        accounts (id) ON DELETE SET NULL
        )
        """)
    op.execute("""
        ALTER TABLE applications ADD COLUMN ai_budget_waiting_since TIMESTAMPTZ
        """)
    op.execute("""
        INSERT INTO ai_price_revisions (id, scope, input_rate, cache_read_rate,
        cache_write_rate, output_rate) VALUES ('cfafafef-a433-42c1-b0c9-5640e2771a00',
        'DEFAULT', 0.30, 0.006, 0.30, 1.20)
        """)
    op.execute("""
        INSERT INTO ai_usage_policy (id, monthly_limit_usd, default_price_revision_id) VALUES
        (1, 100, 'cfafafef-a433-42c1-b0c9-5640e2771a00')
        """)


def downgrade():
    op.drop_column("applications", "ai_budget_waiting_since")
    op.drop_table("ai_usage_policy")
    op.drop_table("ai_usage_calls")
    op.drop_table("ai_price_overrides")
    op.drop_table("ai_price_revisions")
    op.drop_table("ai_budget_periods")
