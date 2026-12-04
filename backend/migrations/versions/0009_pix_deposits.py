"""Pix deposit settings on professionals and payment tracking on occupancies."""

from alembic import op

revision = "0009_pix_deposits"
down_revision = "0008_public_slugs"
branch_labels = depends_on = None

UPGRADE_SQL = """
ALTER TABLE levia.professionals
  ADD COLUMN deposit_percent integer NOT NULL DEFAULT 0,
  ADD COLUMN pix_key varchar(140),
  ADD COLUMN pix_holder_name varchar(100);
ALTER TABLE levia.professionals
  ADD CONSTRAINT professional_deposit_percent CHECK (deposit_percent BETWEEN 0 AND 100);
GRANT UPDATE(deposit_percent, pix_key, pix_holder_name) ON levia.professionals TO levia_app;

ALTER TABLE levia.occupancies
  ADD COLUMN deposit_percent integer NOT NULL DEFAULT 0,
  ADD COLUMN deposit_cents integer NOT NULL DEFAULT 0,
  ADD COLUMN payment_status varchar(20) NOT NULL DEFAULT 'not_required',
  ADD COLUMN paid_cents integer NOT NULL DEFAULT 0,
  ADD COLUMN paid_at timestamptz;
ALTER TABLE levia.occupancies
  ADD CONSTRAINT occupancy_deposit_percent CHECK (deposit_percent BETWEEN 0 AND 100),
  ADD CONSTRAINT occupancy_deposit_cents CHECK (deposit_cents >= 0),
  ADD CONSTRAINT occupancy_payment_status CHECK (
    payment_status IN ('not_required', 'awaiting_deposit', 'deposit_paid', 'paid')
  ),
  ADD CONSTRAINT occupancy_paid_cents CHECK (paid_cents >= 0);
GRANT UPDATE(payment_status, paid_cents, paid_at) ON levia.occupancies TO levia_app;
"""

DOWNGRADE_SQL = """
ALTER TABLE levia.occupancies
  DROP CONSTRAINT occupancy_paid_cents,
  DROP CONSTRAINT occupancy_payment_status,
  DROP CONSTRAINT occupancy_deposit_cents,
  DROP CONSTRAINT occupancy_deposit_percent,
  DROP COLUMN paid_at,
  DROP COLUMN paid_cents,
  DROP COLUMN payment_status,
  DROP COLUMN deposit_cents,
  DROP COLUMN deposit_percent;

ALTER TABLE levia.professionals
  DROP CONSTRAINT professional_deposit_percent,
  DROP COLUMN pix_holder_name,
  DROP COLUMN pix_key,
  DROP COLUMN deposit_percent;
"""


def upgrade():
    op.execute(UPGRADE_SQL)


def downgrade():
    op.execute(DOWNGRADE_SQL)
