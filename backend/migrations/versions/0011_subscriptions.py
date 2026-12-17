"""14-day free trial (trial_inicio, trial_fim, isenta_trial, assinatura_ativa) and Asaas plans."""

from alembic import op

revision = "0011_subscriptions"
down_revision = "0010_google_ical"
branch_labels = depends_on = None

UPGRADE_SQL = """
ALTER TABLE levia.professionals
  ADD COLUMN trial_inicio timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN trial_fim timestamptz,
  ADD COLUMN isenta_trial boolean NOT NULL DEFAULT false,
  ADD COLUMN assinatura_ativa boolean NOT NULL DEFAULT false,
  ADD COLUMN subscription_status varchar(20) NOT NULL DEFAULT 'trial',
  ADD COLUMN plan_code varchar(30) NOT NULL DEFAULT 'trial',
  ADD COLUMN locked_monthly_cents integer,
  ADD COLUMN current_period_end timestamptz,
  ADD COLUMN is_founder boolean NOT NULL DEFAULT false,
  ADD COLUMN asaas_customer_id varchar(64),
  ADD COLUMN asaas_subscription_id varchar(64),
  ADD COLUMN asaas_payment_id varchar(64),
  ADD COLUMN last_invoice_url varchar(500);

UPDATE levia.professionals
SET trial_inicio = COALESCE(created_at, now()),
    trial_fim = COALESCE(created_at, now()) + interval '14 days';

ALTER TABLE levia.professionals
  ALTER COLUMN trial_fim SET NOT NULL,
  ALTER COLUMN trial_fim SET DEFAULT (now() + interval '14 days'),
  ADD CONSTRAINT professional_subscription_status CHECK (
    subscription_status IN ('trial', 'active', 'past_due', 'canceled')
  ),
  ADD CONSTRAINT professional_plan_code CHECK (
    plan_code IN ('trial', 'founder_monthly', 'monthly', 'annual_card', 'annual_pix')
  );

GRANT UPDATE(
  trial_inicio, trial_fim, isenta_trial, assinatura_ativa,
  subscription_status, plan_code, locked_monthly_cents,
  current_period_end, is_founder, asaas_customer_id, asaas_subscription_id,
  asaas_payment_id, last_invoice_url
) ON levia.professionals TO levia_app;

CREATE POLICY billing_webhook_lookup ON levia.professionals FOR SELECT TO levia_app
  USING (
    id = nullif(current_setting('levia.billing_tenant', true), '')::uuid
    OR asaas_subscription_id = nullif(current_setting('levia.billing_sub_id', true), '')
    OR asaas_payment_id = nullif(current_setting('levia.billing_pay_id', true), '')
  );
"""

DOWNGRADE_SQL = """
DROP POLICY IF EXISTS billing_webhook_lookup ON levia.professionals;
ALTER TABLE levia.professionals
  DROP CONSTRAINT IF EXISTS professional_plan_code,
  DROP CONSTRAINT IF EXISTS professional_subscription_status,
  DROP COLUMN IF EXISTS last_invoice_url,
  DROP COLUMN IF EXISTS asaas_payment_id,
  DROP COLUMN IF EXISTS asaas_subscription_id,
  DROP COLUMN IF EXISTS asaas_customer_id,
  DROP COLUMN IF EXISTS is_founder,
  DROP COLUMN IF EXISTS current_period_end,
  DROP COLUMN IF EXISTS locked_monthly_cents,
  DROP COLUMN IF EXISTS plan_code,
  DROP COLUMN IF EXISTS subscription_status,
  DROP COLUMN IF EXISTS assinatura_ativa,
  DROP COLUMN IF EXISTS isenta_trial,
  DROP COLUMN IF EXISTS trial_fim,
  DROP COLUMN IF EXISTS trial_inicio;
"""


def upgrade():
    op.execute(UPGRADE_SQL)


def downgrade():
    op.execute(DOWNGRADE_SQL)
