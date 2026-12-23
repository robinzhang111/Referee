from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UTCDateTime, new_id, utc_now


class HasId:
    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)


class CreatedAt:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class Match(HasId, CreatedAt, Base):
    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint("match_format IN ('5v5','3v3')", name="ck_matches_format"),
        Index("uq_matches_storage_folder", "storage_folder", unique=True),
    )

    match_format: Mapped[str] = mapped_column(Text, default="5v5", server_default="5v5")
    match_date: Mapped[str] = mapped_column(Text)
    storage_folder: Mapped[str | None] = mapped_column(Text)
    match_time: Mapped[str] = mapped_column(Text, default="", server_default="")
    event_name: Mapped[str] = mapped_column(Text, default="", server_default="")
    group_name: Mapped[str] = mapped_column(Text, default="", server_default="")
    game_number: Mapped[str] = mapped_column(Text, default="", server_default="")
    home_team: Mapped[str] = mapped_column(Text)
    away_team: Mapped[str] = mapped_column(Text)
    score: Mapped[str] = mapped_column(Text, default="", server_default="")
    winner: Mapped[str] = mapped_column(Text, default="", server_default="")
    foul_counts: Mapped[str] = mapped_column(Text, default="", server_default="")
    tdu_notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    special_incidents: Mapped[str] = mapped_column(Text, default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)


class Referee(HasId, CreatedAt, Base):
    __tablename__ = "referees"

    name: Mapped[str] = mapped_column(Text, unique=True)
    level: Mapped[str] = mapped_column(Text, default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")


class MatchReferee(Base):
    __tablename__ = "match_referees"
    __table_args__ = (CheckConstraint("role IN ('CC','U1','U2')", name="ck_match_referees_role"),)

    match_id: Mapped[str] = mapped_column(Text, ForeignKey("matches.id", ondelete="CASCADE"), primary_key=True)
    referee_id: Mapped[str] = mapped_column(Text, ForeignKey("referees.id", ondelete="RESTRICT"))
    role: Mapped[str] = mapped_column(Text, primary_key=True)


class MediaFile(HasId, Base):
    __tablename__ = "media_files"
    __table_args__ = (
        CheckConstraint("media_type IN ('video','audio','scoresheet','doc')", name="ck_media_files_type"),
        UniqueConstraint("match_id", "sha256", name="uq_media_match_sha256"),
    )

    match_id: Mapped[str] = mapped_column(Text, ForeignKey("matches.id", ondelete="CASCADE"))
    media_type: Mapped[str] = mapped_column(Text)
    original_name: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    relative_path: Mapped[str] = mapped_column(Text, unique=True)
    source_mode: Mapped[str] = mapped_column(
        Text, CheckConstraint("source_mode IN ('managed', 'linked')", name="ck_media_files_source_mode"),
        default="managed", server_default="managed",
    )
    external_path: Mapped[str | None] = mapped_column(Text)
    file_size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    duration_sec: Mapped[float | None] = mapped_column(Float)
    fps: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    has_audio: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    waveform_path: Mapped[str | None] = mapped_column(Text)
    camera_label: Mapped[str] = mapped_column(Text, default="", server_default="")
    period_label: Mapped[str] = mapped_column(Text, default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class AnalysisRun(HasId, CreatedAt, Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (
        CheckConstraint("run_type IN ('whistle','possession','full')", name="ck_analysis_runs_type"),
        CheckConstraint("status IN ('queued','running','completed','failed')", name="ck_analysis_runs_status"),
        Index("ix_analysis_runs_media_created", "media_id", "created_at"),
    )

    media_id: Mapped[str] = mapped_column(Text, ForeignKey("media_files.id", ondelete="CASCADE"))
    run_type: Mapped[str] = mapped_column(Text)
    detector_name: Mapped[str] = mapped_column(Text)
    detector_version: Mapped[str] = mapped_column(Text)
    params_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    status: Mapped[str] = mapped_column(Text, default="queued", server_default="queued")
    progress: Mapped[float] = mapped_column(Float, default=0.0, server_default="0.0")
    error_message: Mapped[str] = mapped_column(Text, default="", server_default="")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class WhistleEvent(HasId, CreatedAt, Base):
    __tablename__ = "whistle_events"
    __table_args__ = (
        CheckConstraint("source IN ('auto','manual')", name="ck_whistle_events_source"),
        CheckConstraint("start_source IN ('ai_possession','fallback','manual')", name="ck_whistle_events_start_source"),
        CheckConstraint("status IN ('pending','confirmed','clipped','dismissed')", name="ck_whistle_events_status"),
        Index("ix_whistle_events_media_time", "media_id", "whistle_time_sec"),
    )

    run_id: Mapped[str | None] = mapped_column(Text, ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    media_id: Mapped[str] = mapped_column(Text, ForeignKey("media_files.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(Text)
    whistle_time_sec: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(Float)
    suggested_start_sec: Mapped[float] = mapped_column(Float)
    start_source: Mapped[str] = mapped_column(Text)
    suggested_end_sec: Mapped[float] = mapped_column(Float)
    end_source: Mapped[str] = mapped_column(
        Text, CheckConstraint("end_source IN ('ai_reporting','vlm_reporting','fallback','manual')",
                              name="ck_whistle_events_end_source"),
        default="fallback", server_default="fallback",
    )
    end_offset_sec: Mapped[float] = mapped_column(Float, default=3.0, server_default="3.0")
    status: Mapped[str] = mapped_column(Text, default="pending", server_default="pending")
    evidence_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")


class Clip(HasId, CreatedAt, Base):
    __tablename__ = "clips"
    __table_args__ = (
        CheckConstraint("status IN ('pending','ready','failed')", name="ck_clips_status"),
        Index("ix_clips_match_status", "match_id", "status"),
        Index("ix_clips_media_event", "media_id", "whistle_event_id"),
    )

    match_id: Mapped[str] = mapped_column(Text, ForeignKey("matches.id", ondelete="CASCADE"))
    media_id: Mapped[str] = mapped_column(Text, ForeignKey("media_files.id", ondelete="CASCADE"))
    whistle_event_id: Mapped[str | None] = mapped_column(Text, ForeignKey("whistle_events.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text, default="", server_default="")
    start_sec: Mapped[float] = mapped_column(Float)
    end_sec: Mapped[float] = mapped_column(Float)
    relative_path: Mapped[str] = mapped_column(Text, default="", server_default="")
    thumbnail_path: Mapped[str] = mapped_column(Text, default="", server_default="")
    sha256: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(Text, default="pending", server_default="pending")


class ClipKeyframe(HasId, CreatedAt, Base):
    __tablename__ = "clip_keyframes"
    __table_args__ = (
        CheckConstraint("frame_sec >= 0", name="ck_clip_keyframes_frame_sec"),
        Index("ix_clip_keyframes_clip_id", "clip_id"),
    )

    clip_id: Mapped[str] = mapped_column(Text, ForeignKey("clips.id", ondelete="CASCADE"))
    frame_sec: Mapped[float] = mapped_column(Float)
    relative_path: Mapped[str] = mapped_column(Text, unique=True)
    caption: Mapped[str] = mapped_column(Text, default="", server_default="")


class Review(HasId, CreatedAt, Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint("review_status IN ('unreviewed','reviewed','flagged')", name="ck_reviews_status"),
        CheckConstraint("call_result IN ('','correct','missed','incorrect','discuss')", name="ck_reviews_call_result"),
        Index("ix_reviews_status_call", "review_status", "call_result"),
    )

    clip_id: Mapped[str] = mapped_column(Text, ForeignKey("clips.id", ondelete="CASCADE"), unique=True)
    review_status: Mapped[str] = mapped_column(Text, default="unreviewed", server_default="unreviewed")
    call_result: Mapped[str] = mapped_column(Text, default="", server_default="")
    whistle_referee_id: Mapped[str | None] = mapped_column(Text, ForeignKey("referees.id", ondelete="SET NULL"))
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)


class Tag(HasId, Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("group_name", "name", name="uq_tags_group_name"),)

    group_name: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class ClipTag(Base):
    __tablename__ = "clip_tags"
    __table_args__ = (Index("ix_clip_tags_tag_id", "tag_id"),)

    clip_id: Mapped[str] = mapped_column(Text, ForeignKey("clips.id", ondelete="CASCADE"), primary_key=True)
    tag_id: Mapped[str] = mapped_column(Text, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)


class ReviewRevision(CreatedAt, Base):
    __tablename__ = "review_revisions"
    __table_args__ = (
        UniqueConstraint("review_id", "version", name="uq_review_revisions_version"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(Text, ForeignKey("reviews.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[str] = mapped_column(Text)
