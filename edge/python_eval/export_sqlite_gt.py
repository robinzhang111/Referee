"""Export reviewed whistle timestamps without modifying the match database."""
import argparse
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def export_gt(db_path, media_root, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    media = []
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        files = db.execute("SELECT id, relative_path, external_path, duration_sec "
                           "FROM media_files ORDER BY id")
        for row in files:
            mid = row["id"]
            if not mid or Path(mid).name != mid or "/" in mid or "\\" in mid:
                raise ValueError("Invalid media ID")
            path = media_root / row["relative_path"]
            if not path.is_file() and row["external_path"]:
                path = Path(row["external_path"])
            positives, dismissed = {}, {}
            events = db.execute("""
                SELECT whistle_time_sec, status, confidence, source
                FROM whistle_events WHERE media_id = ?
                ORDER BY whistle_time_sec, status, confidence DESC
            """, (mid,))
            for time, status, confidence, source in events:
                if status == "dismissed":
                    dismissed.setdefault(time, (status, confidence))
                elif status in ("confirmed", "clipped") or source == "manual":
                    positives.setdefault(time, (status, confidence))

            gt = output_dir / f"{mid}_gt.csv"
            neg = output_dir / f"{mid}_hard_neg.csv"
            for file, column, labels in ((gt, "whistle_time_sec", positives),
                                         (neg, "hard_negative_time_sec", dismissed)):
                with file.open("w", encoding="utf8", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow([column, "status", "confidence"])
                    for time, values in labels.items():
                        writer.writerow([time, *values])
            media.append(dict(media_id=mid, path=str(path.resolve()), media_exists=path.is_file(),
                              duration_sec=row["duration_sec"], positive_count=len(positives),
                              dismissed_count=len(dismissed), gt_csv=gt.name, hard_neg_csv=neg.name))

    manifest = output_dir / "real_match_manifest.json"
    manifest.write_text(json.dumps(dict(schema_version="1.0", media=media),
                                   ensure_ascii=False, indent=2), encoding="utf8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/app.sqlite3"))
    parser.add_argument("--media-root", type=Path, default=Path("比赛数据"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(export_gt(args.db, args.media_root, args.output_dir))
