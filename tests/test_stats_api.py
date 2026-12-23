import pytest
from sqlalchemy import select

from app.db.models import Clip, ClipTag, Match, MatchReferee, MediaFile, Review, Tag


EMPTY_CALLS = dict(correct=0, missed=0, incorrect=0, discuss=0, unset=0)


@pytest.fixture
def stats_graph(db_session, populated_graph):
    db = db_session
    graph = populated_graph
    match, referee = graph["match"], graph["referee"]
    other_match = Match(match_format="3v3", match_date="2026-12-03", home_team="甲", away_team="乙")
    empty_match = Match(match_format="5v5", match_date="2026-11-21", home_team="丙", away_team="丁")
    db.add_all([other_match, empty_match])
    db.flush()
    # One referee can occupy more than one distinct role in a legacy match.
    db.add(MatchReferee(match_id=match.id, referee_id=referee.id, role="U1"))
    media = MediaFile(match_id=other_match.id, media_type="video", original_name="test.mp4",
                      display_name="test", relative_path="media/stats.mp4", file_size=1, sha256="c" * 64)
    db.add(media)
    db.flush()
    attributed, no_review = [
        Clip(match_id=other_match.id, media_id=media.id, start_sec=start, end_sec=start + 1)
        for start in (1, 2)
    ]
    db.add_all([attributed, no_review])
    db.flush()
    db.add(Review(clip_id=attributed.id, whistle_referee_id=referee.id,
                  review_status="reviewed", call_result="missed"))
    graph["reviews"][0].call_result = "correct"
    graph["reviews"][2].call_result = "discuss"
    foul = db.scalar(select(Tag).where(Tag.name == "拉人"))
    violation = db.scalar(select(Tag).where(Tag.name == "带球走"))
    db.add_all([
        ClipTag(clip_id=graph["clips"][0].id, tag_id=foul.id),
        ClipTag(clip_id=graph["clips"][0].id, tag_id=violation.id),
        ClipTag(clip_id=attributed.id, tag_id=foul.id),
    ])
    db.commit()
    return graph, other_match, foul, violation


def test_empty_overview(client):
    response = client.get("/api/stats/overview")
    assert response.status_code == 200
    assert response.json() == {
        "match_count": 0, "format_breakdown": {"5v5": 0, "3v3": 0},
        "clip_count": 0, "reviewed_clip_count": 0, "flagged_clip_count": 0,
        "review_completion_rate": 0.0, "call_result_breakdown": EMPTY_CALLS,
        "start_source_breakdown": {"ai_possession": 0, "fallback": 0, "manual": 0},
        "top_tags": [], "monthly_activity": [],
    }


def test_overview_counts_each_clip_once_and_includes_missing_review(client, stats_graph):
    _, _, foul, violation = stats_graph
    result = client.get("/api/stats/overview").json()
    assert result == {
        "match_count": 3, "format_breakdown": {"5v5": 2, "3v3": 1},
        "clip_count": 5, "reviewed_clip_count": 2, "flagged_clip_count": 1,
        "review_completion_rate": 0.4,
        "call_result_breakdown": dict(EMPTY_CALLS, correct=1, missed=1, discuss=1, unset=2),
        "start_source_breakdown": {"ai_possession": 0, "fallback": 1, "manual": 4},
        "top_tags": [
            {"tag_id": foul.id, "group_name": "犯规", "name": "拉人", "count": 2},
            {"tag_id": violation.id, "group_name": "违例", "name": "带球走", "count": 1},
        ],
        "monthly_activity": [
            {"month": "2026-11", "match_count": 2, "clip_count": 3},
            {"month": "2026-12", "match_count": 1, "clip_count": 2},
        ],
    }


def test_overview_combines_inclusive_date_and_format_filters(client, stats_graph):
    path = "/api/stats/overview"
    result = client.get(path, params={"date_from": "2026-11-20", "date_to": "2026-12-03", "match_format": "3v3"}).json()
    assert result["match_count"] == 1
    assert result["format_breakdown"] == {"5v5": 0, "3v3": 1}
    assert result["clip_count"] == 2
    assert result["review_completion_rate"] == 0.5
    assert result["monthly_activity"] == [{"month": "2026-12", "match_count": 1, "clip_count": 2}]
    same_day = client.get(path, params={"date_from": "2026-11-20", "date_to": "2026-11-20"}).json()
    assert same_day["review_completion_rate"] == 0.3333
    no_clips = client.get(path, params={"date_from": "2026-11-21", "date_to": "2026-11-21"}).json()
    assert no_clips["monthly_activity"] == [{"month": "2026-11", "match_count": 1, "clip_count": 0}]
    assert no_clips["clip_count"] == no_clips["review_completion_rate"] == 0


def test_referee_counts_roles_and_attributed_reviews_independently(client, stats_graph):
    graph, other, foul, _ = stats_graph
    referee_id = graph["referee"].id
    path = f"/api/stats/referees/{referee_id}"
    result = client.get(path).json()
    assert result["referee"] == next(ref for ref in client.get("/api/referees").json()["items"] if ref["id"] == referee_id)
    assert result["match_count"] == 1
    assert result["role_breakdown"] == {"CC": 1, "U1": 1, "U2": 0}
    assert result["whistle_clip_count"] == 4
    assert result["reviewed_whistle_clip_count"] == 2
    assert result["call_result_breakdown"] == dict(EMPTY_CALLS, correct=1, missed=1, discuss=1, unset=1)
    assert result["top_tags"][0]["tag_id"] == foul.id
    assert result["top_tags"][0]["count"] == 2
    assert result["recent_matches"] == [
        dict(match_id=graph["match"].id, match_date="2026-11-20", event_name="",
             home_team="红队", away_team="蓝队", role=role, clip_count=3)
        for role in ("CC", "U1")
    ]
    filtered = client.get(path, params={"date_from": other.match_date, "date_to": other.match_date}).json()
    assert filtered["referee"]["match_count"] == 1
    assert filtered["match_count"] == 0
    assert filtered["role_breakdown"] == {"CC": 0, "U1": 0, "U2": 0}
    assert filtered["recent_matches"] == []
    assert filtered["whistle_clip_count"] == filtered["reviewed_whistle_clip_count"] == 1
    assert filtered["call_result_breakdown"] == dict(EMPTY_CALLS, missed=1)


def test_referee_404_and_date_validation(client):
    assert client.get("/api/stats/referees/missing").status_code == 404
    referee = client.post("/api/referees", json={"name": "未执裁"}).json()
    path = f"/api/stats/referees/{referee['id']}"
    result = client.get(path).json()
    assert result["match_count"] == result["whistle_clip_count"] == 0
    assert result["call_result_breakdown"] == EMPTY_CALLS
    assert result["top_tags"] == result["recent_matches"] == []
    for endpoint in (path, "/api/stats/overview"):
        assert client.get(endpoint, params={"date_from": "2026-02-30"}).status_code == 422
        assert client.get(endpoint, params={"date_from": "2026-12-01", "date_to": "2026-11-01"}).status_code == 422
    assert client.get("/api/stats/overview", params={"match_format": "invalid"}).status_code == 422
