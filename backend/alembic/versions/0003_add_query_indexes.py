"""Index frequently filtered and ordered review queries."""

from alembic import op


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_whistle_events_media_time", "whistle_events", ["media_id", "whistle_time_sec"]),
    ("ix_clips_match_status", "clips", ["match_id", "status"]),
    ("ix_clips_media_event", "clips", ["media_id", "whistle_event_id"]),
    ("ix_clip_tags_tag_id", "clip_tags", ["tag_id"]),
    ("ix_reviews_status_call", "reviews", ["review_status", "call_result"]),
    ("ix_analysis_runs_media_created", "analysis_runs", ["media_id", "created_at"]),
)


def upgrade():
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns)


def downgrade():
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
