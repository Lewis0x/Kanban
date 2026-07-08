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
