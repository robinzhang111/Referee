"""Store clip keyframe annotations."""

from alembic import op
import sqlalchemy as sa


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "clip_keyframes",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("clip_id", sa.Text(), sa.ForeignKey("clips.id", ondelete="CASCADE"), nullable=False),
        sa.Column("frame_sec", sa.Float(), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=False, unique=True),
        sa.Column("caption", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("frame_sec >= 0", name="ck_clip_keyframes_frame_sec"),
    )
    op.create_index("ix_clip_keyframes_clip_id", "clip_keyframes", ["clip_id"])


def downgrade():
    op.drop_index("ix_clip_keyframes_clip_id", table_name="clip_keyframes")
    op.drop_table("clip_keyframes")
