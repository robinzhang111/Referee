"""Classify existing whistles and store period markers."""

import json
import math

from alembic import op
import sqlalchemy as sa


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


# Freeze the classifier here so later detector changes cannot alter historical upgrades.
def classify_whistle_type(duration_sec: float | None, evidence: dict | None) -> tuple[str, float | None]:
    evidence = evidence if isinstance(evidence, dict) else {}
    if duration_sec is None:
        duration_sec = evidence.get("whistle_duration_sec")
    try:
        duration_sec = None if isinstance(duration_sec, bool) else float(duration_sec)
    except (TypeError, ValueError, OverflowError):
        duration_sec = None
    if duration_sec is not None and not 0 <= duration_sec < math.inf:
        duration_sec = None
    merged = evidence.get("merged_whistles")
    peaks = evidence.get("peak_count")
    if ((isinstance(merged, list) and len(merged) >= 2) or evidence.get("is_double_peak") is True
            or (isinstance(peaks, (int, float)) and 2 <= peaks < math.inf)):
        return "double", duration_sec
    return ("long" if duration_sec is not None and duration_sec >= 0.60 else "short"), duration_sec


def upgrade():
    op.add_column("whistle_events", sa.Column(
        "whistle_type", sa.Text(),
        sa.CheckConstraint("whistle_type IN ('short','long','double','no_call')",
                           name="ck_whistle_events_whistle_type"),
        nullable=False, server_default="short",
    ))
    op.add_column("whistle_events", sa.Column("whistle_duration_sec", sa.Float(), nullable=True))
    op.add_column("media_files", sa.Column("period_markers_json", sa.Text(), nullable=False, server_default="[]"))

    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, evidence_json FROM whistle_events"))
    updates = []
    for event_id, raw in rows:
        try:
            evidence = json.loads(raw)
        except (ValueError, TypeError, RecursionError):
            continue
        kind, duration = classify_whistle_type(None, evidence)
        if kind != "short" or duration is not None:
            updates.append({"id": event_id, "kind": kind, "duration": duration})
    if updates:
        connection.execute(sa.text(
            "UPDATE whistle_events SET whistle_type=:kind, whistle_duration_sec=:duration WHERE id=:id"
        ), updates)


def downgrade():
    op.drop_column("media_files", "period_markers_json")
    op.drop_column("whistle_events", "whistle_duration_sec")
    op.drop_column("whistle_events", "whistle_type")
