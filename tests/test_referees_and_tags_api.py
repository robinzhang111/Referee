import pytest
from sqlalchemy import func, select

from app.db.models import ClipTag


def test_referee_crud_duplicates_and_search(client):
    payload = {"name": " 张三 ", "level": "国家级", "notes": "主裁判"}
    response = client.post("/api/referees", json=payload)
    assert response.status_code == 201
    referee = response.json()
    assert referee["name"] == "张三" and referee["match_count"] == 0
    assert client.post("/api/referees", json=payload).status_code == 409
    other = client.post("/api/referees", json={"name": "李四"}).json()
    assert client.get("/api/referees", params={"q": "张"}).json()["items"] == [referee]
    assert client.get("/api/referees", params={"q": "%"}).json()["items"] == []
    path = f"/api/referees/{referee['id']}"
    assert client.patch(path, json={"name": other["name"], "notes": "不应保存"}).status_code == 409
    assert client.get("/api/referees", params={"q": "张"}).json()["items"][0]["notes"] == "主裁判"
    updated = client.patch(path, json={"name": "张一", "level": "国际级", "notes": "更新"})
    assert updated.status_code == 200
    assert (updated.json()["name"], updated.json()["level"], updated.json()["notes"]) == ("张一", "国际级", "更新")
    assert client.delete(path).status_code == 204
    assert client.delete(path).status_code == 404
    assert client.patch(path, json={"level": "一级"}).status_code == 404


def test_referee_match_count_and_delete_protection(client, match_payload):
    first = client.post("/api/matches", json=match_payload).json()
    second = client.post("/api/matches", json={**match_payload, "officials": {"CC": "张三", "U1": "张三"}}).json()
    referee = client.get("/api/referees", params={"q": "张三"}).json()["items"][0]
    assert referee["match_count"] == 2
    path = f"/api/referees/{referee['id']}"
    assert client.delete(path).status_code == 409
    assert client.patch(path, json={"name": "张三改名"}).status_code == 200
    assert client.get(f"/api/matches/{first['id']}").json()["officials"]["CC"]["name"] == "张三改名"
    assert client.delete(f"/api/matches/{first['id']}").status_code == 204
    assert client.delete(path).status_code == 409
    assert client.delete(f"/api/matches/{second['id']}").status_code == 204
    assert client.delete(path).status_code == 204


@pytest.mark.parametrize("payload", [{"name": " "}, {"name": None}, {"name": "张三", "level": None}])
def test_invalid_referee_fields(client, payload):
    assert client.post("/api/referees", json=payload).status_code == 422


def test_referee_patch_null(client):
    referee = client.post("/api/referees", json={"name": "张三"}).json()
    for field in ("name", "level", "notes"):
        assert client.patch(f"/api/referees/{referee['id']}", json={field: None}).status_code == 422


def test_tag_groups_and_custom_crud(client):
    groups = client.get("/api/tags").json()["groups"]
    assert {group["group_name"]: len(group["tags"]) for group in groups} == {"犯规": 18, "违例": 11}
    builtin = groups[0]["tags"][0]
    assert client.delete(f"/api/tags/{builtin['id']}").status_code == 400
    payload = {"group_name": "自定义", "name": "关键回合"}
    response = client.post("/api/tags", json=payload)
    assert response.status_code == 201
    tag = response.json()
    assert not tag["is_builtin"] and tag["sort_order"] == 0
    assert client.post("/api/tags", json=payload).status_code == 409
    assert client.post("/api/tags", json={"group_name": builtin["group_name"], "name": builtin["name"]}).status_code == 409
    assert client.post("/api/tags", json={"group_name": "另组", "name": "关键回合"}).status_code == 201
    client.post("/api/tags", json={"group_name": "自定义", "name": "A"})
    for group in client.get("/api/tags").json()["groups"]:
        assert group["tags"] == sorted(group["tags"], key=lambda item: (item["sort_order"], item["name"]))
    assert client.delete(f"/api/tags/{tag['id']}").status_code == 204
    assert client.delete(f"/api/tags/{tag['id']}").status_code == 404


def test_delete_custom_tag_cascades_link_only(client, db_session, populated_graph):
    graph = populated_graph
    assert client.delete(f"/api/tags/{graph['tag'].id}").status_code == 204
    assert db_session.scalar(select(func.count()).select_from(ClipTag)) == 0
    assert client.get(f"/api/matches/{graph['match'].id}").json()["clip_count"] == 3


@pytest.mark.parametrize("payload", [
    {"group_name": " ", "name": "标签"}, {"group_name": "自定义", "name": " "},
    {"group_name": "自定义", "name": "标签", "is_builtin": True},
])
def test_invalid_tag_fields(client, payload):
    assert client.post("/api/tags", json=payload).status_code == 422
