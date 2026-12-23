"""Add linked media after the existing match storage revision."""

from alembic import op
import sqlalchemy as sa


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("media_files", sa.Column(
        "source_mode", sa.Text(),
        sa.CheckConstraint("source_mode IN ('managed', 'linked')", name="ck_media_files_source_mode"),
        nullable=False, server_default="managed",
    ))
    op.add_column("media_files", sa.Column("external_path", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("media_files", "external_path")
    op.drop_column("media_files", "source_mode")
