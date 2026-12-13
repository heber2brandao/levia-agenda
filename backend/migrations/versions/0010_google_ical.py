"""Google Calendar iCal (.ics) URL on professionals and external_uid on occupancies."""

from alembic import op

revision = "0010_google_ical"
down_revision = "0009_pix_deposits"
branch_labels = depends_on = None

UPGRADE_SQL = """
ALTER TABLE levia.professionals
  ADD COLUMN google_ical_url varchar(500),
  ADD COLUMN google_ical_synced_at timestamptz;
GRANT UPDATE(google_ical_url, google_ical_synced_at) ON levia.professionals TO levia_app;

ALTER TABLE levia.occupancies
  ADD COLUMN external_uid varchar(255),
  ADD COLUMN external_summary varchar(120);
CREATE INDEX ix_occupancy_external_uid ON levia.occupancies (tenant_id, external_uid)
  WHERE external_uid IS NOT NULL;
GRANT UPDATE(external_uid, external_summary) ON levia.occupancies TO levia_app;
"""

DOWNGRADE_SQL = """
DROP INDEX IF EXISTS levia.ix_occupancy_external_uid;
ALTER TABLE levia.occupancies
  DROP COLUMN external_summary,
  DROP COLUMN external_uid;

ALTER TABLE levia.professionals
  DROP COLUMN google_ical_synced_at,
  DROP COLUMN google_ical_url;
"""


def upgrade():
    op.execute(UPGRADE_SQL)


def downgrade():
    op.execute(DOWNGRADE_SQL)
