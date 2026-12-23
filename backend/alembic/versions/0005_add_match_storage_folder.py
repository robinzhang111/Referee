"""Reserve readable match storage folders."""

from alembic import op
import sqlalchemy as sa


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("matches", sa.Column("storage_folder", sa.Text(), nullable=True))
    op.create_index("uq_matches_storage_folder", "matches", ["storage_folder"], unique=True)


def downgrade():
    op.drop_index("uq_matches_storage_folder", table_name="matches")
    op.drop_column("matches", "storage_folder")
