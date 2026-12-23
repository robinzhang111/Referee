"""Export confirmed/manual whistles and dismissed hard negatives as a 3090 training bundle."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Match, MediaFile, WhistleEvent
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import media_service


def _safe_slug(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_-]+", "_", value).strip("_")
    return cleaned[:48] or fallback


def _collect_candidates(db: Session, settings: Settings):
    matches = {
        row.id: row
        for row in db.scalars(select(Match).order_by(Match.match_date.desc(), Match.created_at.desc()))
    }
    media_rows = db.scalars(
        select(MediaFile)
        .where(MediaFile.has_audio.is_(True))
        .order_by(MediaFile.imported_at.asc())
    ).all()
    if not media_rows:
        return [], 0

    media_ids = [item.id for item in media_rows]
    events_by_media: dict[str, list[WhistleEvent]] = {mid: [] for mid in media_ids}
    for event in db.scalars(
        select(WhistleEvent)
        .where(WhistleEvent.media_id.in_(media_ids))
        .order_by(WhistleEvent.whistle_time_sec.asc())
    ):
        events_by_media[event.media_id].append(event)

    records = []
    skipped_missing = 0
    for media in media_rows:
        events = events_by_media.get(media.id, [])
        positives: list[WhistleEvent] = []
        hard_negatives: list[WhistleEvent] = []
        seen_pos: set[float] = set()
        seen_neg: set[float] = set()
        for event in events:
            t = round(float(event.whistle_time_sec), 3)
            if media.duration_sec is not None and t >= float(media.duration_sec):
                continue
            if event.status == "dismissed":
                if t not in seen_neg:
                    seen_neg.add(t)
                    hard_negatives.append(event)
            elif event.status in ("confirmed", "clipped") or event.source == "manual":
                if t not in seen_pos:
                    seen_pos.add(t)
                    positives.append(event)
        if not positives:
            continue
        try:
            source_path = media_service.resolve_media_path(settings, media)
        except HTTPException:
            skipped_missing += 1
            continue
        match = matches.get(media.match_id)
        match_label = (
            f"{match.match_date} {match.home_team} VS {match.away_team}"
            if match else media.match_id
        )
        records.append({
            "match_id": media.match_id,
            "match_label": match_label,
            "media": media,
            "source_path": source_path,
            "positives": positives,
            "hard_negatives": hard_negatives,
        })
    return records, skipped_missing


def preview_whistle_dataset(db: Session, settings: Settings) -> dict[str, object]:
    records, skipped_missing = _collect_candidates(db, settings)
    match_ids = {item["match_id"] for item in records}
    return {
        "eligible_match_count": len(match_ids),
        "eligible_media_count": len(records),
        "total_positive_whistles": sum(len(item["positives"]) for item in records),
        "total_hard_negatives": sum(len(item["hard_negatives"]) for item in records),
        "skipped_missing_media_count": skipped_missing,
        "items": [
            {
                "match_id": item["match_id"],
                "match_label": item["match_label"],
                "media_id": item["media"].id,
                "display_name": item["media"].display_name,
                "duration_sec": item["media"].duration_sec,
                "positive_count": len(item["positives"]),
                "hard_negative_count": len(item["hard_negatives"]),
            }
            for item in records
        ],
    }


def build_whistle_dataset_zip(db: Session, settings: Settings) -> tuple[Path, Path, str]:
    """Build a 16 kHz mono WAV + manifest.csv ZIP compatible with training/whistle_3090."""
    records, _ = _collect_candidates(db, settings)
    if not records:
        raise HTTPException(
            400,
            "当前库内尚无已确认、已截片或人工补标的哨声素材，请先在工作台确认/截片后再导出。",
        )

    ffmpeg = find_executable("ffmpeg")
    work_dir = Path(tempfile.mkdtemp(prefix="whistle-dataset-export-"))
    stage_dir = work_dir / "dataset"
    media_dir = stage_dir / "media"
    labels_dir = stage_dir / "labels"
    media_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)

    try:
        manifest_rows = []
        for idx, item in enumerate(records, start=1):
            media: MediaFile = item["media"]
            rec_id = f"rec_{idx:03d}_{_safe_slug(media.id[:8], f'm{idx}')}"
            wav_rel = f"media/{rec_id}.wav"
            pos_rel = f"labels/{rec_id}_positives.csv"
            neg_rel = f"labels/{rec_id}_hard_negatives.csv" if item["hard_negatives"] else ""

            wav_path = stage_dir / wav_rel
            run_media_command([
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-i", str(item["source_path"]),
                "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                str(wav_path),
            ])

            with (stage_dir / pos_rel).open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["whistle_time_sec", "source", "status"])
                for event in item["positives"]:
                    writer.writerow([f"{float(event.whistle_time_sec):.3f}", event.source, event.status])

            if neg_rel:
                with (stage_dir / neg_rel).open("w", newline="", encoding="utf-8") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["hard_negative_time_sec", "source", "status"])
                    for event in item["hard_negatives"]:
                        writer.writerow([f"{float(event.whistle_time_sec):.3f}", event.source, event.status])

            manifest_rows.append({
                "match_id": _safe_slug(item["match_id"], f"match_{idx:03d}"),
                "audio_path": wav_rel,
                "gt_whistles_path": pos_rel,
                "hard_negatives_path": neg_rel,
            })

        with (stage_dir / "manifest.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(
                stream,
                fieldnames=["match_id", "audio_path", "gt_whistles_path", "hard_negatives_path"],
            )
            writer.writeheader()
            writer.writerows(manifest_rows)

        readme_text = (
            "Referee Review V2 哨声微调数据包 (16 kHz Mono WAV)\n"
            "==================================================\n"
            f"导出时间(UTC): {datetime.now(timezone.utc).isoformat()}\n"
            f"包含素材数: {len(records)}\n"
            f"正样本哨声数: {sum(len(r['positives']) for r in records)}\n"
            f"难负样本(已忽略误报)数: {sum(len(r['hard_negatives']) for r in records)}\n\n"
            "在实验室主机运行微调示例:\n"
            "  unzip -o whistle_dataset_3090.zip -d ~/referee_3090/matches\n"
            "  cd ~/referee_3090/training/whistle_3090\n"
            "  bash run_finetune.sh --model frame_mn10 \\\n"
            "    --source ~/referee_3090/upstream/PretrainedSED \\\n"
            "    --weights ~/referee_3090/upstream/frame_mn10_strong_1.pt \\\n"
            "    --audioset-labels ~/panns_data/class_labels_indices.csv \\\n"
            "    --manifest ~/referee_3090/matches/manifest.csv \\\n"
            "    --output-dir ~/referee_3090/run_frame_next \\\n"
            "    --unfreeze top\n"
        )
        (stage_dir / "README_TRAINING.txt").write_text(readme_text, encoding="utf-8")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"whistle_dataset_3090_{stamp}.zip"
        zip_path = work_dir / filename
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for file_path in sorted(stage_dir.rglob("*")):
                if file_path.is_file():
                    archive.write(file_path, file_path.relative_to(stage_dir).as_posix())
        return zip_path, work_dir, filename
    except Exception:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise
