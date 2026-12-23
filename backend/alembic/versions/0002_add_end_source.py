"""Record how a whistle event's end boundary was selected."""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    # SQLite can add an inline CHECK without rebuilding the table. Rebuilding
    # with foreign keys enabled would clear clips.whistle_event_id on DROP.
    with op.batch_alter_table("whistle_events", recreate="never") as batch:
        batch.add_column(sa.Column(
            "end_source", sa.Text(),
            sa.CheckConstraint("end_source IN ('ai_reporting','vlm_reporting','fallback','manual')",
                               name="ck_whistle_events_end_source"),
            nullable=False, server_default="fallback",
        ))


def downgrade():
    with op.batch_alter_table("whistle_events", recreate="never") as batch:
        batch.drop_column("end_source")
