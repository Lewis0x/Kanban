from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app import version_tracking as vt


BEIJING = timezone(timedelta(hours=8))

DEPT_MAPPING = {"陈兴": "算法组", "曹辛笛": "DB组"}


def make_issue(key, status, task_owner=None, req_status=None, assignee="Alice"):
    fields = {
        "summary": f"summary {key}",
        "status": {"name": status},
        "assignee": {"displayName": assignee} if assignee else None,
    }
    if task_owner is not None:
        fields["customfield_13100"] = task_owner
    if req_status is not None:
        fields["customfield_10303"] = req_status
    return {"key": key, "fields": fields}


def test_version_slug():
    assert vt.version_slug("ZWCAD2026 2.0") == "ZWCAD2026_2.0"
    assert vt.version_slug('a/b\\c:d*e?f"g<h>i|j') == "a_b_c_d_e_f_g_h_i_j"
    assert vt.version_slug("  ") == "unknown"


def test_build_version_jql_escapes_quotes():
    assert vt.build_version_jql("ZWCAD", 'V "X"') == 'project = ZWCAD AND fixVersion in ("V \\"X\\"")'


def test_extract_issue_row_custom_field_shapes():
    issue = make_issue("Z-1", "Open", task_owner={"displayName": "陈兴"}, req_status={"value": "已验证"})
    row = vt.extract_issue_row(
        issue,
        task_owner_field="customfield_13100",
        requirement_status_field="customfield_10303",
        department_mapping=DEPT_MAPPING,
    )
    assert row == {
        "key": "Z-1",
        "summary": "summary Z-1",
        "status": "Open",
        "assignee": "Alice",
        "task_owner": "陈兴",
        "requirement_status": "已验证",
        "department": "算法组",
    }


def test_extract_issue_row_defaults():
    issue = make_issue("Z-2", "Open", assignee=None)
    row = vt.extract_issue_row(
        issue,
        task_owner_field="customfield_13100",
        requirement_status_field="customfield_10303",
        department_mapping=DEPT_MAPPING,
    )
    assert row["assignee"] == "未分配"
    assert row["task_owner"] == ""
    assert row["department"] == "其他"
    assert row["requirement_status"] == "未设置"


def test_build_snapshot_counts():
    issues = [
        make_issue("Z-1", "Open", task_owner="陈兴", req_status="已验证"),
        make_issue("Z-2", "Closed", task_owner="曹辛笛"),
        make_issue("Z-3", "Closed", task_owner="路人"),
    ]
    now = datetime(2026, 7, 8, 10, 0, 0, tzinfo=BEIJING)
    snap = vt.build_snapshot(
        "ZWCAD2026 2.0",
        issues,
        jql='project = ZWCAD AND fixVersion in ("ZWCAD2026 2.0")',
        task_owner_field="customfield_13100",
        requirement_status_field="customfield_10303",
        department_mapping=DEPT_MAPPING,
        now=now,
    )
    assert snap["version"] == "ZWCAD2026 2.0"
    assert snap["date"] == "2026-07-08"
    assert snap["collected_at"] == "2026-07-08T10:00:00+08:00"
    assert snap["total_issues"] == 3
    assert snap["status_counts"] == {"Open": 1, "Closed": 2}
    assert snap["department_counts"] == {"算法组": 1, "DB组": 1, "其他": 1}
    assert snap["requirement_status_counts"] == {"已验证": 1, "未设置": 2}
    assert len(snap["issues_detail"]) == 3


def make_snapshot(version="V1", date="2026-07-08", total=1):
    return {
        "version": version,
        "date": date,
        "collected_at": f"{date}T10:00:00+08:00",
        "jql": "project = ZWCAD",
        "total_issues": total,
        "status_counts": {"Open": total},
        "department_counts": {"算法组": total},
        "requirement_status_counts": {"未设置": total},
        "issues_detail": [],
    }


def test_save_and_load_snapshot_roundtrip(tmp_path):
    snap = make_snapshot()
    path = vt.save_snapshot(tmp_path, snap)
    assert path == tmp_path / "V1" / "2026-07-08.json"
    assert vt.load_snapshot(tmp_path, "V1", "2026-07-08") == snap
    assert not list(tmp_path.rglob("*.tmp"))  # 原子写不留临时文件


def test_save_snapshot_same_day_overwrites(tmp_path):
    vt.save_snapshot(tmp_path, make_snapshot(total=1))
    vt.save_snapshot(tmp_path, make_snapshot(total=9))
    assert vt.load_snapshot(tmp_path, "V1", "2026-07-08")["total_issues"] == 9


def test_load_snapshot_missing_or_corrupt(tmp_path):
    assert vt.load_snapshot(tmp_path, "V1", "2026-01-01") is None
    folder = tmp_path / "V1"
    folder.mkdir(parents=True)
    (folder / "2026-01-02.json").write_text("{broken", encoding="utf-8")
    assert vt.load_snapshot(tmp_path, "V1", "2026-01-02") is None


def test_list_snapshot_dates_sorted_and_filtered(tmp_path):
    for day in ("2026-07-03", "2026-07-01", "2026-07-02"):
        vt.save_snapshot(tmp_path, make_snapshot(date=day))
    (tmp_path / "V1" / "notes.json").write_text("{}", encoding="utf-8")  # 非日期名应被忽略
    assert vt.list_snapshot_dates(tmp_path, "V1") == ["2026-07-01", "2026-07-02", "2026-07-03"]
    assert vt.list_snapshot_dates(tmp_path, "NO_SUCH") == []


STATUS_MAPPING = {
    "todo": ["Open", "To Do"],
    "in_progress": ["In Progress"],
    "review": ["In Review"],
    "done": ["Closed", "Done"],
}


def test_classify_status_counts():
    counts = {"Open": 2, "In Progress": 3, "In Review": 1, "Closed": 4, "神秘状态": 5}
    result = vt.classify_status_counts(counts, STATUS_MAPPING)
    assert result == {"resolved": 4, "in_progress": 4, "todo": 2}  # review 并入进行中；未知状态不归类


def test_build_trend_data(tmp_path):
    snap1 = make_snapshot(date="2026-07-01", total=3)
    snap1["status_counts"] = {"Open": 1, "Closed": 2}
    snap1["department_counts"] = {"算法组": 2, "DB组": 1}
    snap2 = make_snapshot(date="2026-07-03", total=5)
    snap2["status_counts"] = {"In Progress": 5}
    snap2["department_counts"] = {"算法组": 5}
    vt.save_snapshot(tmp_path, snap1)
    vt.save_snapshot(tmp_path, snap2)
    # 损坏文件应被跳过
    (tmp_path / "V1" / "2026-07-02.json").write_text("{broken", encoding="utf-8")

    trend = vt.build_trend_data(
        tmp_path, "V1", days=30, status_mapping=STATUS_MAPPING,
        today=vt.datetime(2026, 7, 8, tzinfo=vt.BEIJING_TZ).date(),
    )
    assert trend["dates"] == ["2026-07-01", "2026-07-03"]  # 缺采日留空洞、坏文件跳过
    assert trend["total_issues"] == [3, 5]
    assert trend["resolved"] == [2, 0]
    assert trend["in_progress"] == [0, 5]
    assert trend["todo"] == [1, 0]
    assert trend["department_trends"] == {"算法组": [2, 5], "DB组": [1, 0]}  # 缺键补 0
    assert trend["latest"]["date"] == "2026-07-03"
    assert trend["latest"]["department_counts"] == {"算法组": 5}


def test_build_trend_data_days_cutoff(tmp_path):
    vt.save_snapshot(tmp_path, make_snapshot(date="2026-06-01"))
    vt.save_snapshot(tmp_path, make_snapshot(date="2026-07-05"))
    trend = vt.build_trend_data(
        tmp_path, "V1", days=7, status_mapping=STATUS_MAPPING,
        today=vt.datetime(2026, 7, 8, tzinfo=vt.BEIJING_TZ).date(),
    )
    assert trend["dates"] == ["2026-07-05"]


class FakeRawClient:
    def __init__(self, issues):
        self.issues = issues
        self.last_jql = None
        self.last_fields = None

    def get_issues_by_raw_jql(self, jql, fields=None):
        self.last_jql = jql
        self.last_fields = fields
        return self.issues


def make_cfg(tmp_path=None):
    return {
        "task_owner_field": "customfield_13100",
        "status_mapping": STATUS_MAPPING,
        "version_tracking": {
            "target_versions": ["ZWCAD2026 2.0"],
            "project": "ZWCAD",
            "trend_days": 30,
            "requirement_status_field": "customfield_10303",
            "department_mapping": DEPT_MAPPING,
        },
    }


def test_collect_and_save_writes_snapshot(tmp_path):
    client = FakeRawClient([make_issue("Z-1", "Open", task_owner="陈兴")])
    snap = vt.collect_and_save(client, make_cfg(), "ZWCAD2026 2.0", storage_dir=tmp_path)
    assert client.last_jql == 'project = ZWCAD AND fixVersion in ("ZWCAD2026 2.0")'
    assert "customfield_13100" in client.last_fields
    assert "customfield_10303" in client.last_fields
    assert snap["total_issues"] == 1
    assert vt.load_snapshot(tmp_path, "ZWCAD2026 2.0", snap["date"]) == snap


def test_collect_and_save_rejects_unconfigured_version(tmp_path):
    client = FakeRawClient([])
    try:
        vt.collect_and_save(client, make_cfg(), "NOT_IN_CONFIG", storage_dir=tmp_path)
        raise AssertionError("should have raised")
    except ValueError as error:
        assert "NOT_IN_CONFIG" in str(error)


def test_requirement_status_version_list_shape():
    # 真实 Jira 的 customfield_10303（需求状态）是 [{version, status}] 列表，按快照版本过滤
    issue = make_issue(
        "Z-9", "Open",
        req_status=[
            {"version": "V1", "status": "OK"},
            {"version": "V2", "status": "WIP"},
        ],
    )
    row = vt.extract_issue_row(
        issue,
        task_owner_field=None,
        requirement_status_field="customfield_10303",
        department_mapping={},
        version="V2",
    )
    assert row["requirement_status"] == "WIP"


def test_requirement_status_version_list_no_match():
    issue = make_issue("Z-10", "Open", req_status=[{"version": "V1", "status": "OK"}])
    row = vt.extract_issue_row(
        issue,
        task_owner_field=None,
        requirement_status_field="customfield_10303",
        department_mapping={},
        version="V9",
    )
    assert row["requirement_status"] == "未设置"


def test_build_snapshot_passes_version_to_requirement_status():
    issues = [make_issue("Z-11", "Open", req_status=[{"version": "ZWCAD2026 2.0", "status": "OK"}])]
    snap = vt.build_snapshot(
        "ZWCAD2026 2.0", issues, jql="", task_owner_field=None,
        requirement_status_field="customfield_10303", department_mapping={},
    )
    assert snap["requirement_status_counts"] == {"OK": 1}
