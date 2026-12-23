"""Build self-contained, printable officiating review reports."""

from base64 import b64encode
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape

from sqlalchemy import bindparam, text

from app.db.base import utc_now
from app.db.models import Clip, Match, Referee, Tag
from app.media import sanitize_filename_part
from app.media.storage import resolve_stored_path
from app.services import match_service, review_service


REVIEW_STATUS = {"unreviewed": "未复盘", "reviewed": "已复盘", "flagged": "疑难标星"}
CALL_RESULT = {"correct": "正确", "missed": "漏判", "incorrect": "错判", "discuss": "待讨论"}
START_SOURCE = {"ai_possession": "AI 识别进攻起点", "fallback": "兜底窗口", "manual": "手动"}
FILTER_LABELS = {
    "q": "关键词", "match_id": "比赛", "referee_id": "裁判", "tag_id": "标签",
    "group_name": "标签组", "review_status": "复盘状态", "call_result": "判罚结论", "start_source": "起点来源",
}
PRINT_ACTION = "window.print()"
PRINT_HASH = b64encode(sha256(PRINT_ACTION.encode("ascii")).digest()).decode("ascii")
CSP = (
    "default-src 'none'; base-uri 'none'; form-action 'none'; img-src data:; "
    f"style-src 'unsafe-inline'; script-src 'unsafe-hashes' 'sha256-{PRINT_HASH}'"
)

STYLE = """
:root { font: 16px/1.55 system-ui, "Microsoft YaHei", sans-serif; color: #172536; background: #edf2f6; }
* { box-sizing: border-box; }
body { margin: 0; }
main, .toolbar { width: min(1040px, calc(100% - 32px)); margin-inline: auto; }
.toolbar { display: flex; flex-wrap: wrap; gap: 10px 24px; align-items: center;
  justify-content: space-between; padding-block: 16px; color: #425468; font-size: .875rem; }
button { background: #0e6267; color: #fff; border: 0; border-radius: 6px; padding: .65em 1em;
  font: inherit; font-weight: 650; cursor: pointer; }
button:focus-visible { outline: 3px solid #0e6267; outline-offset: 3px; }
.hero { background: #143247; color: #fff; border-radius: 12px; padding: clamp(20px, 5vw, 42px); }
.hero p { color: #d1e5eb; }
h1, h2, h3, p { margin-block: 0; }
h1 { font-size: clamp(1.6rem, 4vw, 2.4rem); line-height: 1.2; }
.hero p { margin-top: .55rem; }
section { margin-block: 20px; }
.panel, .clip { background: #fff; border: 1px solid #d2dee6; border-radius: 10px; padding: 20px; }
h2 { font-size: 1.25rem; margin-bottom: 12px; }
h3 { font-size: 1.05rem; }
.details, .metrics, .gallery { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
dl { margin-block: 0; }
dt, .muted { color: #4d6173; font-size: .875rem; }
dd { margin: 0; white-space: pre-wrap; }
.metrics strong { display: block; color: #0e6267; font-size: 1.55rem; }
.stats-line { margin-top: 12px; }
.clip { margin-bottom: 14px; break-inside: avoid; page-break-inside: avoid; }
.clip-body { display: flex; flex-wrap: wrap; gap: 16px; align-items: start; margin-top: 12px; }
.clip-body > img { width: min(100%, 240px); height: auto; }
.clip-text { flex: 1 1 280px; min-width: 0; }
.clip h3, .panel, .notes, dd, figcaption, .hero { overflow-wrap: anywhere; }
.notes, figcaption { white-space: pre-wrap; }
.notes + .notes { margin-top: 8px; }
.notes strong { display: block; }
.badge { display: inline-block; border: 1px solid #c6dbdc; border-radius: 99px; padding: 2px 9px;
  margin: 3px 6px 3px 0; background: #eef7f7; color: #204f52; font-size: .85rem; }
.gallery { margin-top: 8px; }
.gallery-title { margin-top: 14px; font-weight: 650; }
figure { margin: 0; min-width: 0; break-inside: avoid; }
img { display: block; max-width: 100%; height: auto; border-radius: 5px; }
figcaption { margin-top: 4px; font-size: .875rem; color: #425468; }
@page { size: A4 portrait; margin: 13mm; }
@media print {
  :root { font-size: 10pt; background: white; color: black; }
  main { width: 100%; }
  .no-print { display: none !important; }
  .hero { color: black; background: white; border: 1px solid #aab7c1; padding: 12pt; }
  .hero p, .muted { color: #334155; }
  .panel, .clip { padding: 10pt; }
  h1, h2, h3 { break-after: avoid; }
  .clip-body > img { width: 42mm; }
  .gallery img { max-height: 55mm; object-fit: contain; }
}
"""


def _html(value):
    return escape(str(value), quote=True)


def _time(seconds):
    minutes, tenths = divmod(round(seconds * 10), 600)
    return f"{minutes:02d}:{tenths / 10:04.1f}"


def _details(fields):
    return '<dl class="details">' + "".join(
        f"<div><dt>{_html(label)}</dt><dd>{_html(value or '—')}</dd></div>"
        for label, value in fields
    ) + "</dl>"


def _image(settings, relative_path, *, thumbnail=False):
    if not relative_path:
        return ""
    try:
        data = resolve_stored_path(settings, relative_path).read_bytes()
    except (OSError, ValueError, RuntimeError):
        return ""
    if data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif not thumbnail and data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    else:
        return ""
    return f"data:{mime};base64,{b64encode(data).decode('ascii')}"


def _keyframes(db, clip_ids):
    if not clip_ids or not db.scalar(text(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'clip_keyframes'"
    )):
        return {}
    query = text(
        "SELECT clip_id, frame_sec, relative_path, caption FROM clip_keyframes "
        "WHERE clip_id IN :clip_ids ORDER BY clip_id, frame_sec, created_at, id"
    ).bindparams(bindparam("clip_ids", expanding=True))
    by_clip = defaultdict(list)
    for row in db.execute(query, {"clip_ids": clip_ids}):
        by_clip[row.clip_id].append(row)
    return by_clip


def _overview(clips, reviews):
    statuses = Counter(review.review_status for review in reviews.values())
    calls = Counter(review.call_result for review in reviews.values())
    tags = Counter((tag.group_name, tag.name) for review in reviews.values() for tag in review.tags)
    metrics = (("片段总数", len(clips)), ("已复盘数", statuses["reviewed"]), ("疑难标星数", statuses["flagged"]))
    amounts = "".join(f"<div><strong>{count}</strong>{label}</div>" for label, count in metrics)
    conclusions = " · ".join(f"{label} {calls[key]}" for key, label in CALL_RESULT.items())
    tag_summary = " · ".join(f"{_html(group)} / {_html(name)} × {count}"
                             for (group, name), count in sorted(tags.items())) or "暂无标签"
    return f"""<section class="panel"><h2>复盘统计概览</h2>
<div class="metrics">{amounts}</div>
<p class="stats-line"><strong>判罚结论</strong> {conclusions}</p>
<p class="stats-line"><strong>涉及标签</strong> {tag_summary}</p></section>"""


def _clip_card(clip, match, review, frames, settings, *, show_match):
    origin = ""
    if show_match:
        origin = (f'<p class="muted">{_html(match.match_date)} · {_html(match.event_name or "未填写赛事")} · '
                  f'{_html(match.home_team)} VS {_html(match.away_team)}</p>')
    thumbnail = _image(settings, clip.thumbnail_path, thumbnail=True)
    thumb_html = f'<img src="{thumbnail}" alt="片段缩略图">' if thumbnail else ""
    status = REVIEW_STATUS[review.review_status] if review else REVIEW_STATUS["unreviewed"]
    call = CALL_RESULT.get(review.call_result, "未填写结论") if review else "未填写结论"
    referee = _html((review.whistle_referee_name if review else None) or "—")
    labels = "".join(f'<span class="badge">{_html(tag.group_name)} / {_html(tag.name)}</span>'
                     for tag in review.tags) if review else ""
    summary = _html(review.summary if review and review.summary else "—")
    notes = _html(review.notes if review and review.notes else "—")
    figures = []
    for frame in frames:
        image = _image(settings, frame.relative_path)
        if image:
            caption = f" · {_html(frame.caption)}" if frame.caption else ""
            figures.append(f'<figure><img src="{image}" alt="标注关键帧">'
                           f'<figcaption>{_time(frame.frame_sec)}{caption}</figcaption></figure>')
    gallery = (f'<div class="gallery-title">标注关键帧</div><div class="gallery">{"".join(figures)}</div>'
               if figures else "")
    return f"""<article class="clip">
<h3>{_html(clip.title or '未命名片段')}</h3>{origin}
<p class="muted">源视频 {_time(clip.start_sec)} – {_time(clip.end_sec)} · 时长 {clip.end_sec - clip.start_sec:.1f} 秒</p>
<p><span class="badge">{status}</span><span class="badge">{call}</span></p>
<p>吹哨裁判 {referee}</p>
<div class="clip-body">{thumb_html}<div class="clip-text">
<p>{labels or '暂无标签'}</p>
<p class="notes"><strong>复盘摘要</strong>{summary}</p>
<p class="notes"><strong>完整笔记</strong>{notes}</p>
</div></div>{gallery}</article>"""


def _render(db, settings, rows, title, subtitle, context, *, show_match):
    clip_ids = [clip.id for clip, _, _ in rows]
    reviews = review_service.outputs_for_clips(db, clip_ids)
    frames = _keyframes(db, clip_ids)
    cards = "".join(
        _clip_card(clip, match, reviews.get(clip.id), frames.get(clip.id, ()),
                   settings, show_match=show_match)
        for clip, match, _ in rows
    ) or '<p class="panel muted">暂无符合条件的复盘片段。</p>'
    overview = _overview(rows, reviews)
    timestamp = _html(utc_now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z"))
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<title>{_html(title)}</title><style>{STYLE}</style></head>
<body><div class="toolbar no-print"><button type="button" onclick="{PRINT_ACTION}">打印 / 另存为 PDF</button>
<span>生成时间 {timestamp}</span></div>
<main><header class="hero"><h1>{_html(title)}</h1><p>{_html(subtitle)}</p></header>
{context}{overview}<section><h2>片段复盘明细</h2>{cards}</section></main></body></html>"""


def match_report(db, settings, match_id):
    match = match_service.summary(db, settings, match_service.get_match(db, match_id))
    teams = f"{match.home_team} VS {match.away_team}"
    officials = " · ".join(f"{role} {match.officials[role].name}"
                           for role in ("CC", "U1", "U2") if role in match.officials)
    details = _details((
        ("赛事", match.event_name), ("比赛日期 / 时间", f"{match.match_date} {match.match_time}".strip()),
        ("赛制", match.match_format), ("对阵", teams), ("比分", match.score), ("执裁裁判组", officials),
        ("犯规次数", match.foul_counts), ("TDU", match.tdu_notes),
        ("特殊情况", match.special_incidents), ("比赛备注", match.notes),
    ))
    context = f'<section class="panel"><h2>比赛基本信息</h2>{details}</section>'
    rows = db.execute(review_service.search_statement(match_id=match_id)
                      .order_by(Clip.start_sec, Clip.id)).all()
    date, event, home, away = map(sanitize_filename_part, (
        match.match_date.isoformat(), match.event_name or "未填写赛事", match.home_team, match.away_team,
    ))
    return (
        _render(db, settings, rows, "赛后执裁复盘报告", teams, context, show_match=False),
        f"{date}_{event}_{home}VS{away}_复盘报告.html",
    )


def _filter_summary(db, filters):
    values = {key: value for key, value in filters.items() if value}
    for key, model in (("referee_id", Referee), ("tag_id", Tag)):
        if key in values:
            record = db.get(model, values[key])
            if record is not None:
                values[key] = record.name
    if "match_id" in values:
        match = db.get(Match, values["match_id"])
        if match is not None:
            values["match_id"] = f"{match.match_date} · {match.home_team} VS {match.away_team}"
    for key, names in (("review_status", REVIEW_STATUS), ("call_result", CALL_RESULT),
                       ("start_source", START_SOURCE), ("group_name", {"unclassified": "未分类"})):
        if key in values:
            values[key] = names.get(values[key], values[key])
    return _details((FILTER_LABELS[key], value) for key, value in values.items()) if values else "<p>全部片段</p>"


def export_report(db, settings, **filters):
    rows = db.execute(review_service.search_statement(**filters)
                      .order_by(Clip.created_at.desc(), Clip.id.desc())).all()
    context = f'<section class="panel"><h2>筛选条件</h2>{_filter_summary(db, filters)}</section>'
    return (
        _render(db, settings, rows, "跨场判例汇编", "执裁复盘报告", context, show_match=True),
        "跨场执裁复盘报告.html",
    )
