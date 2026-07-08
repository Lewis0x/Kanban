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
