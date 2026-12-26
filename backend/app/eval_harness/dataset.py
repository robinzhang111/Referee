from sqlalchemy import select

from app.db.models import Clip, Review, WhistleEvent


# 类别、规则、场景、关键回归标记、复盘文本关键词
CASES = (
    ("illegal_screen", "33.7", "掩护队员接触瞬间仍在横移，非法掩护", True, ("非法掩护", "移动掩护")),
    ("blocking_foul", "33.9", "防守队员横移晚到，阻挡突破队员", True, ("阻挡",)),
    ("charging_foul", "33.8", "持球人撞倒已建立合法位置的防守人，带球撞人", True, ("撞人", "进攻犯规")),
    ("unsportsmanlike_foul", "37", "快攻时从背后拉倒对手，违体犯规", True, ("违体", "违反体育道德")),
    ("traveling", "25", "持球后中枢脚抬起再次落地，走步违例", False, ("走步", "带球走")),
    ("goaltending", "31", "投篮球在篮圈上方下落时被触及，干扰球", False, ("干扰球", "干涉得分", "干扰得分")),
    ("personal_foul", "34", "防守人拉手造成侵人犯规", False, ("侵人", "拉人", "推人", "非法用手")),
    ("no_call", "33.1", "双方在各自圆柱体内正常对抗，无需宣判", False, ("正常对抗", "不宣判", "无需宣判")),
    ("out_of_bounds", "23", "持球队员踩线出界", False, ("出界", "踩线")),
)


def _builtin():
    return [
        dict(sample_id=f"s_{i:02}", clip_id=f"builtin-{i}", media_id=f"demo-{i}",
             event_id=None, gt_start_sec=8.0 + i, gt_end_sec=23.0 + i,
             whistle_time_sec=20.0 + i, gt_call=call, expected_rule_ids=["FIBA-" + article],
             query_hint=hint, is_critical=critical)
        for i, (call, article, hint, critical, _) in enumerate(CASES, 1)
    ]


def _reviewed(db):
    rows = (
        select(Clip, Review, WhistleEvent.whistle_time_sec)
        .join(Review, Review.clip_id == Clip.id)
        .outerjoin(WhistleEvent, WhistleEvent.id == Clip.whistle_event_id)
        .where(Review.review_status == "reviewed", Clip.end_sec > Clip.start_sec)
        .order_by(Clip.id)
    )
    samples = []
    for clip, review, whistle in db.execute(rows):
        hint = " ".join(filter(None, (review.summary, review.notes, clip.title)))
        call, rules, critical = "other", [], False
        for category, article, _, is_critical, keywords in CASES:
            if category in hint or any(word in hint for word in keywords):
                call, rules, critical = category, ["FIBA-" + article], is_critical
                break
        samples.append(dict(
            sample_id=clip.id, clip_id=clip.id, media_id=clip.media_id,
            event_id=clip.whistle_event_id, gt_start_sec=clip.start_sec,
            gt_end_sec=clip.end_sec, whistle_time_sec=whistle, gt_call=call,
            expected_rule_ids=rules, query_hint=hint, is_critical=critical,
        ))
    return samples


def load_benchmark_samples(dataset_source: str, *, db=None, custom_samples=None):
    if dataset_source == "custom":
        if not custom_samples:
            raise ValueError("自定义基准集不能为空")
        return custom_samples, "custom"
    if dataset_source in ("db", "builtin_or_db"):
        samples = _reviewed(db) if db is not None else []
        if samples and (dataset_source == "db" or len(samples) >= 4):
            return samples, "db"
        if dataset_source == "db":
            raise ValueError("没有已复盘的校准片段")
    elif dataset_source != "builtin":
        raise ValueError("未知基准集来源")
    return _builtin(), "builtin"
