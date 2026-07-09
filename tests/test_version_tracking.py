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
    assert vt.build_version_jql("ZWCAD", 'V "X"') == 'project = ZWCAD AND affectedVersion = "V \\"X\\""'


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
        jql='project = ZWCAD AND affectedVersion = "ZWCAD2026 2.0"',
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
    assert client.last_jql == 'project = ZWCAD AND affectedVersion = "ZWCAD2026 2.0"'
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


# ---------------------------------------------------------------------------
# 版本驾驶舱分析函数（DESIGN.md 附：版本驾驶舱）
# ---------------------------------------------------------------------------


def test_compute_open_remaining():
    assert vt.compute_open_remaining([10, 20, 30], [2, 5, 30]) == [8, 15, 0]


def test_compute_unclassified_non_negative():
    # total=10, resolved+in_progress+todo=12（不一致数据）应 clamp 到 0，不出现负数
    assert vt.compute_unclassified([10, 10], [2, 4], [3, 3], [5, 5]) == [0, 0]
    assert vt.compute_unclassified([10], [2], [3], [4]) == [1]


def test_classify_status_counts_5bucket():
    counts = {"Open": 2, "In Progress": 3, "In Review": 1, "Closed": 4, "神秘状态": 5}
    result = vt.classify_status_counts_5bucket(counts, STATUS_MAPPING)
    assert result == {"待处理": 2, "进行中": 3, "审核中": 1, "已解决": 4, "其他": 5}


def make_row(key, status, department="其他"):
    return {"key": key, "status": status, "department": department}


def test_compute_dept_open_counts_excludes_done():
    rows = [
        make_row("Z-1", "Open", "算法组"),
        make_row("Z-2", "Closed", "算法组"),  # done -> 不计入未解决
        make_row("Z-3", "In Progress", "DB组"),
    ]
    assert vt.compute_dept_open_counts(rows, STATUS_MAPPING) == {"算法组": 1, "DB组": 1}


def test_compute_requirement_pct():
    result = vt.compute_requirement_pct({"UNCOVERED": 3, "OK": 7}, 10)
    assert result == {"UNCOVERED": 30.0, "OK": 70.0}


def test_compute_requirement_pct_zero_total():
    assert vt.compute_requirement_pct({"UNCOVERED": 3}, 0) == {"UNCOVERED": 0.0}


def make_flow_snapshot(date, rows):
    return {
        "version": "V1",
        "date": date,
        "issues_detail": rows,
    }


def test_compute_flow_added_removed_resolved_new():
    prev = make_flow_snapshot("2026-07-08", [
        make_row("Z-1", "Open"),
        make_row("Z-2", "Open"),
        make_row("Z-3", "Closed"),  # 昨日已 done -> 今日消失不算 outflow
    ])
    curr = make_flow_snapshot("2026-07-09", [
        make_row("Z-1", "Closed"),  # 昨日非 done、今日 done -> resolved_new
        make_row("Z-4", "Open"),  # 今日新增
    ])
    flow = vt.compute_flow(prev, curr, STATUS_MAPPING)
    assert flow["date"] == "2026-07-09"
    assert flow["added"] == ["Z-4"]
    assert flow["removed"] == ["Z-2"]  # Z-3 昨日已 done，不计入 removed
    assert flow["resolved_new"] == ["Z-1"]
    assert flow["inflow"] == 1  # Z-4 今日非 done
    assert flow["outflow"] == 2  # resolved_new(1) + removed(1)


def test_compute_flow_added_as_done_excluded_from_inflow():
    prev = make_flow_snapshot("2026-07-08", [])
    curr = make_flow_snapshot("2026-07-09", [make_row("Z-9", "Closed")])
    flow = vt.compute_flow(prev, curr, STATUS_MAPPING)
    assert flow["added"] == ["Z-9"]  # 出现在 added 列表
    assert flow["inflow"] == 0  # 但今日已 done，不计入 inflow


def test_compute_forecast_none_when_single_snapshot():
    assert vt.compute_forecast(["2026-07-08"], [10]) is None


def test_compute_forecast_diverging_when_slope_non_negative():
    dates = ["2026-07-01", "2026-07-02", "2026-07-03"]
    open_remaining = [10, 20, 30]  # 持续增长
    forecast = vt.compute_forecast(dates, open_remaining)
    assert forecast["diverging"] is True
    assert forecast["eta_date"] is None
    assert forecast["slope_per_day"] > 0
    assert forecast["window_days"] == 3


def test_compute_forecast_converging_has_eta():
    dates = ["2026-07-01", "2026-07-02", "2026-07-03"]
    open_remaining = [30, 20, 10]  # 匀速下降，slope=-10/day
    forecast = vt.compute_forecast(dates, open_remaining)
    assert forecast["diverging"] is False
    assert forecast["slope_per_day"] < 0
    assert forecast["eta_date"] == "2026-07-04"  # 10 / 10 = 1 天后归零


def test_compute_forecast_window_capped_at_7_days():
    dates = [f"2026-07-{d:02d}" for d in range(1, 11)]  # 10 天
    open_remaining = list(range(10, 0, -1))  # 匀速下降
    forecast = vt.compute_forecast(dates, open_remaining)
    assert forecast["window_days"] == 7


def test_compute_coverage_rate():
    counts = {"UNCOVERED": 2, "未设置": 3, "OK": 5}
    rate = vt.compute_coverage_rate(counts, 10, ["UNCOVERED", "未设置"])
    assert rate == 50.0


def test_compute_coverage_rate_zero_total():
    assert vt.compute_coverage_rate({}, 0, ["UNCOVERED"]) == 0.0


def test_select_next_milestone_picks_nearest_future():
    milestones = [
        {"name": "Alpha", "date": "2026-06-01"},  # 已过去
        {"name": "GA", "date": "2026-09-01"},
        {"name": "RC", "date": "2026-08-15"},
    ]
    today = vt.datetime(2026, 7, 8, tzinfo=vt.BEIJING_TZ).date()
    picked = vt.select_next_milestone(milestones, today)
    assert picked["name"] == "RC"
    assert picked["date"] == "2026-08-15"
    assert picked["days_to_milestone"] == 38


def test_select_next_milestone_none_when_all_past_or_empty():
    today = vt.datetime(2026, 7, 8, tzinfo=vt.BEIJING_TZ).date()
    assert vt.select_next_milestone([], today) is None
    assert vt.select_next_milestone([{"name": "Old", "date": "2026-01-01"}], today) is None


def make_insight_snapshot(date, total, status_counts, department_counts, requirement_status_counts, issues_detail):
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


def test_build_insights_full_shape(tmp_path):
    day1 = make_insight_snapshot(
        "2026-07-08", 2,
        {"Open": 1, "Closed": 1},
        {"算法组": 2},
        {"UNCOVERED": 1, "OK": 1},
        [make_row("Z-1", "Open", "算法组"), make_row("Z-2", "Closed", "算法组")],
    )
    day2 = make_insight_snapshot(
        "2026-07-09", 3,
        {"Open": 1, "In Progress": 1, "Closed": 1},
        {"算法组": 2, "DB组": 1},
        {"UNCOVERED": 1, "OK": 2},
        [
            make_row("Z-1", "Closed", "算法组"),  # resolved_new
            make_row("Z-2", "Closed", "算法组"),
            make_row("Z-3", "In Progress", "DB组"),  # added
        ],
    )
    vt.save_snapshot(tmp_path, day1)
    vt.save_snapshot(tmp_path, day2)

    vt_cfg = {
        "uncovered_requirement_statuses": ["UNCOVERED", "未设置"],
        "milestones": {"ZWCAD2026 2.0": [{"name": "RC", "date": "2026-08-15"}]},
    }
    insights = vt.build_insights(
        tmp_path, "ZWCAD2026 2.0",
        days=30, status_mapping=STATUS_MAPPING, vt_cfg=vt_cfg,
        today=vt.datetime(2026, 7, 9, tzinfo=vt.BEIJING_TZ).date(),
    )
    assert insights["version"] == "ZWCAD2026 2.0"
    assert insights["dates"] == ["2026-07-08", "2026-07-09"]
    assert insights["open_remaining"] == [1, 2]  # total-resolved: 2-1=1, 3-1=2
    assert insights["unclassified"] == [0, 0]
    assert insights["stacked_status"]["resolved"] == [1, 1]
    assert insights["stacked_status"]["todo"] == [1, 1]
    assert insights["stacked_status"]["in_progress"] == [0, 1]
    assert insights["status_bucket_trends"]["已解决"] == [1, 1]
    assert insights["status_bucket_trends"]["待处理"] == [1, 1]
    assert insights["status_bucket_trends"]["进行中"] == [0, 1]
    assert insights["dept_open_trends"] == {"DB组": [0, 1], "算法组": [1, 0]}
    assert insights["dept_open_latest"] == {"DB组": 1}
    assert insights["requirement_pct_trends"]["UNCOVERED"] == [50.0, round(1 / 3 * 100, 1)]
    assert len(insights["flow"]) == 1  # 首日无 flow 条目
    flow0 = insights["flow"][0]
    assert flow0["date"] == "2026-07-09"
    assert flow0["added"] == ["Z-3"]
    assert flow0["resolved_new"] == ["Z-1"]
    assert flow0["removed"] == []
    assert insights["forecast"] is not None
    assert insights["kpis"]["total"] == 3
    assert insights["kpis"]["open"] == 2
    assert insights["kpis"]["net_change"] == 1
    assert insights["kpis"]["milestone_name"] == "RC"
    assert insights["kpis"]["days_to_milestone"] == 37
    assert insights["milestones"] == [{"name": "RC", "date": "2026-08-15"}]
    assert insights["jql"] == "project = ZWCAD"  # 取最新快照的 jql，供前端展示当前筛选条件


def test_build_insights_no_snapshots_returns_empty_shape(tmp_path):
    insights = vt.build_insights(
        tmp_path, "NO_SUCH", days=30, status_mapping=STATUS_MAPPING, vt_cfg={},
        today=vt.datetime(2026, 7, 9, tzinfo=vt.BEIJING_TZ).date(),
    )
    assert insights["dates"] == []
    assert insights["open_remaining"] == []
    assert insights["flow"] == []
    assert insights["forecast"] is None
    assert insights["kpis"]["total"] == 0
    assert insights["kpis"]["open"] == 0
    assert insights["kpis"]["milestone_name"] is None
    assert insights["jql"] is None
