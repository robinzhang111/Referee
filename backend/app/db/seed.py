from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.db.base import new_id
from app.db.models import Tag


BUILTIN_TAGS = {
    "犯规": (
        "拉人", "阻挡", "非法掩护", "推人", "用手推挡", "非法用手", "对手的非法接触", "勾人",
        "侵犯圆柱体", "挥肘", "击头", "双方犯规", "技术犯规", "破坏性犯规", "恶意犯规",
        "取消比赛资格犯规", "骗取犯规", "延误比赛",
    ),
    "违例": (
        "带球走", "二次运球", "携带球", "三秒", "五秒", "八秒", "进攻时间违例",
        "球回后场", "脚踢球", "干涉得分", "干扰得分",
    ),
}


def seed_builtin_tags(db: Session):
    for group_name, names in BUILTIN_TAGS.items():
        for sort_order, name in enumerate(names, start=1):
            statement = insert(Tag).values(
                id=new_id(), group_name=group_name, name=name,
                sort_order=sort_order, is_builtin=True,
            ).on_conflict_do_update(
                index_elements=["group_name", "name"],
                set_={"sort_order": sort_order, "is_builtin": True},
            )
            db.execute(statement)
    db.flush()
