"""Offline retrieval over Chinese paraphrases of FIBA Official Basketball Rules 2024."""

import math
import re
from collections import Counter
from collections.abc import Callable, Sequence


def _rule(number, title, category, summary, criteria, keywords):
    return dict(rule_id=f"FIBA-{number}", article_no=f"第{number}条", title=title,
                category=category, summary=summary, key_criteria=criteria.split(),
                keywords=keywords.split())


_RULES = [
    _rule("15", "投篮动作", "基本原则", "判断投篮动作须结合球的位置和连续的出手动作。",
          "向上举球 连续动作", "投篮动作 出手 连贯动作"),
    _rule("23", "队员和球出界", "违例", "球触及界线或界外人员时，通常由最后触球者使球出界。",
          "界线位置 最后触球", "出界 边线 底线 踩线"),
    _rule("24", "运球", "违例", "一次运球结束后，未经规则允许不得再次运球。",
          "运球结束 再次运球", "二次运球 两次运球 翻腕 携带球"),
    _rule("25", "带球走", "违例", "持活球时，脚的移动须符合中枢脚及行进间步数限制。",
          "控制活球 中枢脚 步数", "走步 带球走 移动中枢脚 多走一步"),
    _rule("26", "三秒钟", "违例", "本队在前场控制活球且比赛计时钟运行时，队员在对方限制区内停留受三秒限制。",
          "前场控球 限制区 连续停留", "三秒 3秒 禁区"),
    _rule("27", "被严密防守", "违例", "被严密防守的持球队员须在五秒内传球、投篮或运球。",
          "积极合法防守 距离不超过一米", "五秒 严密防守"),
    _rule("28", "八秒钟", "违例", "球队在后场取得控制球后须在八秒内使球进入前场。",
          "后场控制 前场位置", "八秒 8秒 未过半场"),
    _rule("29", "投篮计时", "违例", "投篮须在计时信号前离手，随后触圈或入篮。",
          "离手时刻 触圈或得分", "24秒 二十四秒 进攻超时"),
    _rule("30", "球回后场", "违例", "前场控制球队最后在前场触球后，通常不得由本队首先在后场触球。",
          "前场控制 最后触球 后场首次触球", "回场 回后场 中线"),
    _rule("31", "干涉得分和干扰球", "违例", "投篮下落中球完全高于篮圈时禁止触球，球触圈时接触球篮也受限制。",
          "球的高度 下落轨迹 篮圈接触", "干扰球 干涉得分 封盖 拍板"),
    _rule("33.1", "圆柱体原则", "基本原则", "队员享有自身圆柱体内的空间，伸出肢体引起非法接触须担责。",
          "身体空间 肢体位置 接触责任", "圆柱体 正常对抗 合法接触 不宣判"),
    _rule("33.2", "垂直原则", "基本原则", "在自身圆柱体内垂直起跳和垂直举臂受到保护。",
          "垂直起跳 手臂位置", "垂直原则 垂直防守 原地起跳"),
    _rule("33.3", "合法防守位置", "基本原则", "建立最初合法防守位置时须面对对手且双脚着地。",
          "面对对手 双脚着地", "合法防守位置 站稳"),
    _rule("33.4", "防守持球队员", "犯规", "防守持球人时可横移或后退维持防守位置，判断接触是否发生在躯干。",
          "先建立位置 移动方向 躯干接触", "持球防守 阻挡 带球撞人"),
    _rule("33.7", "掩护：合法与非法", "犯规", "发生接触时掩护者应静止且双脚着地，并按对手位置留出足够时间和距离。",
          "接触瞬间静止 双脚着地 时间与距离", "掩护 移动掩护 非法掩护 挡拆"),
    _rule("33.8", "撞人", "犯规", "有球或无球队员推开或撞向对手躯干造成非法接触，构成撞人。",
          "躯干接触 推开或撞向对手", "撞人 带球撞人 进攻犯规 冲撞"),
    _rule("33.9", "阻挡", "犯规", "非法身体接触妨碍对手行进，构成阻挡。",
          "阻碍行进 非法接触", "阻挡 阻挡犯规 横移阻挡"),
    _rule("34", "侵人犯规", "犯规", "队员不得用拉、推、绊等非法接触限制对手。",
          "非法接触 限制对手", "侵人犯规 打手 拉人 推人 绊人"),
    _rule("35", "双方犯规", "犯规", "两名对方队员几乎同时互相发生符合条件的身体接触犯规。",
          "互为对手 几乎同时 相互犯规", "双方犯规 互相犯规"),
    _rule("36", "技术犯规", "犯规", "队员以言语或行为违反非接触性行为规范可判技术犯规。",
          "非接触行为 行为性质", "技术犯规 辱骂 挑衅"),
    _rule("37", "违反体育运动精神的犯规", "犯规", "未正当尝试直接抢球的接触或过分猛烈的接触可构成违体犯规。",
          "抢球意图 接触强度 转换进攻情境", "违体 违体犯规 违反体育道德 违反体育运动精神 粗暴犯规"),
    _rule("43", "罚球", "基本原则", "罚球队员应在裁判将球置于其可处理状态后五秒内出手。",
          "罚球线位置 出手时限", "罚球 提前进线 罚球违例"),
]


def _terms(text):
    terms = [text[i:i + 2] for i in range(len(text) - 1)]
    for row in _RULES:
        for keyword in row["keywords"]:
            if keyword in text:
                terms.extend([keyword] * 3)
    return terms


def _cosine(a, b):
    norm = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0


class FibaRuleRag:
    def __init__(self, embed_fn: Callable[[str], Sequence[float]] | None = None):
        self.embed_fn = embed_fn
        self.documents = [" ".join([r["title"], r["summary"], *r["keywords"], *r["key_criteria"]])
                          for r in _RULES]
        self.counts = [Counter(_terms(doc)) for doc in self.documents]
        self.mean_length = sum(c.total() for c in self.counts) / len(_RULES)
        df = Counter(term for counts in self.counts for term in counts)
        self.idf = {term: math.log(1 + (len(_RULES) - n + .5) / (n + .5)) for term, n in df.items()}
        self.vectors = [embed_fn(doc) for doc in self.documents] if embed_fn else None

    def all_rule_ids(self) -> set[str]:
        return {r["rule_id"] for r in _RULES}

    def has_rule(self, rule_id: str) -> bool:
        return rule_id in self.all_rule_ids()

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        if top_k <= 0 or not query.strip():
            return []
        terms = set(_terms(query))
        vector = self.embed_fn(query) if self.embed_fn else None
        ids = re.findall(r"(?:FIBA-|第)(\d+(?:\.\d+)?)", query.upper())
        hits = []
        for i, rule in enumerate(_RULES):
            counts = self.counts[i]
            # BM25 with k1=1.5, b=0.75.
            penalty = 1.5 * (.25 + .75 * counts.total() / self.mean_length)
            score = sum(self.idf[t] * counts[t] * 2.5 / (counts[t] + penalty)
                        for t in sorted(terms.intersection(counts)))
            score = score / (score + 5)
            if vector is not None:
                score = .8 * score + .2 * _cosine(vector, self.vectors[i])
            if rule["rule_id"][5:] in ids:
                score = 1.0
            if score > 0:
                hits.append({key: rule[key] for key in ("rule_id", "article_no", "title", "category")} |
                            dict(score=round(score, 6), snippet=rule["summary"],
                                 key_criteria=rule["key_criteria"].copy()))
        return sorted(hits, key=lambda hit: -hit["score"])[:top_k]
