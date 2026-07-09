from __future__ import annotations

import pytest

from app import version_tracking as vt
from app.jira_client import JiraClientError
from app.main import create_app

CONFIG_YAML = """
base_url: https://jira.local/
username: u
password: p
status_mapping:
  todo: [Open]
  in_progress: [In Progress]
  review: [In Review]
  done: [Closed]
task_owner_field: customfield_13100
version_tracking:
  target_versions: ["ZWCAD2026 2.0"]
  project: ZWCAD
  trend_days: 30
  requirement_status_field: customfield_10303
  department_mapping:
    陈兴: 算法组
"""


class FakeVtJira:
    def __init__(self):
        self.fail = False

    def get_issues_by_raw_jql(self, jql, fields=None):
        if self.fail:
            raise JiraClientError("boom")
        return [
            {
                "key": "Z-1",
                "fields": {
                    "summary": "s1",
                    "status": {"name": "Open"},
                    "assignee": {"displayName": "Alice"},
                    "customfield_13100": "陈兴",
                    "customfield_10303": {"value": "已验证"},
                },
            }
        ]

    # 看板路由在同一 app 中仍可用
    def get_issues_by_jql(self, jql=None):
        return []

    def build_search_jql(self, jql=None):
        return "(project = TEST)"


@pytest.fixture
def vt_client(tmp_path):
    config_file = tmp_path / "auth.yaml"
    config_file.write_text(CONFIG_YAML, encoding="utf-8")
    fake = FakeVtJira()
    app = create_app(
        config_path=str(config_file),
        jira_client=fake,
        vt_storage_dir=tmp_path / "vt",
        cache_storage_dir=tmp_path / "jira_query_cache",
    )
    client = app.test_client()
    return client, fake


def test_versions_endpoint_lists_config(vt_client):
    client, _ = vt_client
    response = client.get("/api/version_tracking/versions")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["trend_days"] == 30
    assert payload["versions"][0]["version"] == "ZWCAD2026 2.0"
    assert payload["versions"][0]["snapshot_days"] == 0
    assert payload["versions"][0]["latest"] is None


def test_collect_requires_confirmation_and_known_version(vt_client):
    client, _ = vt_client
    assert client.post("/api/version_tracking/collect?version=ZWCAD2026%202.0").status_code == 400
    assert client.post("/api/version_tracking/collect?version=NOPE&confirmed=true").status_code == 400


def test_collect_then_trend_and_snapshot(vt_client):
    client, _ = vt_client
    collected = client.post("/api/version_tracking/collect?version=ZWCAD2026%202.0&confirmed=true")
    assert collected.status_code == 200
    date = collected.get_json()["date"]

    trend = client.get("/api/version_tracking/trend?version=ZWCAD2026%202.0")
    assert trend.status_code == 200
    payload = trend.get_json()
    assert payload["dates"] == [date]
    assert payload["total_issues"] == [1]
    assert payload["todo"] == [1]
    assert payload["department_trends"] == {"算法组": [1]}

    snapshot = client.get(f"/api/version_tracking/snapshot?version=ZWCAD2026%202.0&date={date}")
    assert snapshot.status_code == 200
    rows = snapshot.get_json()["issues_detail"]
    assert rows[0]["key"] == "Z-1"
    assert rows[0]["url"] == "https://jira.local/browse/Z-1"


def test_trend_404_without_snapshots(vt_client):
    client, _ = vt_client
    response = client.get("/api/version_tracking/trend?version=ZWCAD2026%202.0")
    assert response.status_code == 404


def test_snapshot_404_wrong_date(vt_client):
    client, _ = vt_client
    response = client.get("/api/version_tracking/snapshot?version=ZWCAD2026%202.0&date=1999-01-01")
    assert response.status_code == 404


def test_collect_maps_jira_error_to_502(vt_client):
    client, fake = vt_client
    fake.fail = True
    response = client.post("/api/version_tracking/collect?version=ZWCAD2026%202.0&confirmed=true")
    assert response.status_code == 502


def test_versions_endpoint_empty_when_unconfigured(tmp_path):
    # 只注入 client、不给 config → cfg 为 None → 功能禁用态
    app = create_app(jira_client=FakeVtJira(), cache_storage_dir=tmp_path / "jira_query_cache")
    response = app.test_client().get("/api/version_tracking/versions")
    assert response.status_code == 200
    assert response.get_json()["versions"] == []


def make_insights_snapshot(date, total, status_counts, department_counts, requirement_status_counts, issues_detail):
    return {
        "version": "ZWCAD2026 2.0",
        "date": date,
        "collected_at": f"{date}T10:00:00+08:00",
        "jql": "project = ZWCAD",
        "total_issues": total,
        "status_counts": status_counts,
        "department_counts": department_counts,
        "requirement_status_counts": requirement_status_counts,
        "issues_detail": issues_detail,
    }


def test_insights_endpoint_200_structure(vt_client, tmp_path):
    client, _ = vt_client
    day1 = make_insights_snapshot(
        "2026-07-08", 2, {"Open": 1, "Closed": 1}, {"算法组": 2},
        {"UNCOVERED": 1, "OK": 1},
        [
            {"key": "Z-1", "status": "Open", "department": "算法组"},
            {"key": "Z-2", "status": "Closed", "department": "算法组"},
        ],
    )
    day2 = make_insights_snapshot(
        "2026-07-09", 3, {"Open": 1, "In Progress": 1, "Closed": 1}, {"算法组": 2, "DB组": 1},
        {"UNCOVERED": 1, "OK": 2},
        [
            {"key": "Z-1", "status": "Closed", "department": "算法组"},
            {"key": "Z-2", "status": "Closed", "department": "算法组"},
            {"key": "Z-3", "status": "In Progress", "department": "DB组"},
        ],
    )
    vt.save_snapshot(tmp_path / "vt", day1)
    vt.save_snapshot(tmp_path / "vt", day2)

    response = client.get("/api/version_tracking/insights?version=ZWCAD2026%202.0&days=30")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["version"] == "ZWCAD2026 2.0"
    assert payload["dates"] == ["2026-07-08", "2026-07-09"]
    assert payload["open_remaining"] == [1, 2]
    assert len(payload["flow"]) == 1  # 首日无 flow 条目
    assert payload["flow"][0]["added"] == ["Z-3"]
    assert payload["kpis"]["open"] == 2
    assert "status_bucket_trends" in payload
    assert "dept_open_trends" in payload


def test_insights_endpoint_404_without_snapshots(vt_client):
    client, _ = vt_client
    response = client.get("/api/version_tracking/insights?version=ZWCAD2026%202.0")
    assert response.status_code == 404


def test_insights_endpoint_400_unknown_version(vt_client):
    client, _ = vt_client
    response = client.get("/api/version_tracking/insights?version=NOPE")
    assert response.status_code == 400
