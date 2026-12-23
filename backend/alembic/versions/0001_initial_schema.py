"""Create the eleven core tables.

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "matches",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("match_format", sa.Text(), nullable=False, server_default="5v5"),
        sa.Column("match_date", sa.Text(), nullable=False),
        sa.Column("match_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("event_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("group_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("game_number", sa.Text(), nullable=False, server_default=""),
        sa.Column("home_team", sa.Text(), nullable=False),
        sa.Column("away_team", sa.Text(), nullable=False),
        sa.Column("score", sa.Text(), nullable=False, server_default=""),
        sa.Column("winner", sa.Text(), nullable=False, server_default=""),
        sa.Column("foul_counts", sa.Text(), nullable=False, server_default=""),
        sa.Column("tdu_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("special_incidents", sa.Text(), nullable=False, server_default=""),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("match_format IN ('5v5','3v3')", name="ck_matches_format"),
    )
    op.create_table(
        "referees",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.Column("level", sa.Text(), nullable=False, server_default=""),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "match_referees",
        sa.Column("match_id", sa.Text(), sa.ForeignKey("matches.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("referee_id", sa.Text(), sa.ForeignKey("referees.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("role", sa.Text(), primary_key=True),
        sa.CheckConstraint("role IN ('CC','U1','U2')", name="ck_match_referees_role"),
    )
    op.create_table(
        "media_files",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("match_id", sa.Text(), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=False, unique=True),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("duration_sec", sa.Float()),
        sa.Column("fps", sa.Float()),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("has_audio", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("waveform_path", sa.Text()),
        sa.Column("camera_label", sa.Text(), nullable=False, server_default=""),
        sa.Column("period_label", sa.Text(), nullable=False, server_default=""),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("media_type IN ('video','audio','scoresheet','doc')", name="ck_media_files_type"),
        sa.UniqueConstraint("match_id", "sha256", name="uq_media_match_sha256"),
    )
    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_type", sa.Text(), nullable=False),
        sa.Column("detector_name", sa.Text(), nullable=False),
        sa.Column("detector_version", sa.Text(), nullable=False),
        sa.Column("params_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
        sa.CheckConstraint("run_type IN ('whistle','possession','full')", name="ck_analysis_runs_type"),
        sa.CheckConstraint("status IN ('queued','running','completed','failed')", name="ck_analysis_runs_status"),
    )
    op.create_table(
        "whistle_events",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("run_id", sa.Text(), sa.ForeignKey("analysis_runs.id", ondelete="CASCADE")),
        sa.Column("media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("whistle_time_sec", sa.Float(), nullable=False),
        sa.Column("confidence", sa.Float()),
        sa.Column("suggested_start_sec", sa.Float(), nullable=False),
        sa.Column("start_source", sa.Text(), nullable=False),
        sa.Column("suggested_end_sec", sa.Float(), nullable=False),
        sa.Column("end_offset_sec", sa.Float(), nullable=False, server_default="3.0"),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("evidence_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("source IN ('auto','manual')", name="ck_whistle_events_source"),
        sa.CheckConstraint("start_source IN ('ai_possession','fallback','manual')", name="ck_whistle_events_start_source"),
        sa.CheckConstraint("status IN ('pending','confirmed','clipped','dismissed')", name="ck_whistle_events_status"),
    )
    op.create_table(
        "clips",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("match_id", sa.Text(), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("whistle_event_id", sa.Text(), sa.ForeignKey("whistle_events.id", ondelete="SET NULL")),
        sa.Column("title", sa.Text(), nullable=False, server_default=""),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("thumbnail_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("sha256", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('pending','ready','failed')", name="ck_clips_status"),
    )
    op.create_table(
        "reviews",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("clip_id", sa.Text(), sa.ForeignKey("clips.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("review_status", sa.Text(), nullable=False, server_default="unreviewed"),
        sa.Column("call_result", sa.Text(), nullable=False, server_default=""),
        sa.Column("whistle_referee_id", sa.Text(), sa.ForeignKey("referees.id", ondelete="SET NULL")),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("review_status IN ('unreviewed','reviewed','flagged')", name="ck_reviews_status"),
        sa.CheckConstraint("call_result IN ('','correct','missed','incorrect','discuss')", name="ck_reviews_call_result"),
    )
    op.create_table(
        "tags",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("group_name", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default="0"),
        sa.UniqueConstraint("group_name", "name", name="uq_tags_group_name"),
    )
    op.create_table(
        "clip_tags",
        sa.Column("clip_id", sa.Text(), sa.ForeignKey("clips.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", sa.Text(), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_table(
        "review_revisions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.Text(), sa.ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("review_id", "version", name="uq_review_revisions_version"),
        sqlite_autoincrement=True,
    )


def downgrade():
    for name in (
        "review_revisions", "clip_tags", "tags", "reviews", "clips", "whistle_events",
        "analysis_runs", "media_files", "match_referees", "referees", "matches",
    ):
        op.drop_table(name)
