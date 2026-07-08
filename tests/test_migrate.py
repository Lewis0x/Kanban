from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook

from app import version_tracking as vt

# scripts/ 不是包（与 summarize_jira_cache.py 同风格），按路径导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from migrate_version_tracking_excel import migrate_file, parse_sheet  # noqa: E402


def build_fixture_xlsx(path):
    """按老 version_tracker.py 的落盘布局构造迷你 fixture。"""
    wb = Workbook()
    ws_info = wb.active
    ws_info.title = "说明"
    ws_info.append(["版本", "创建时间", "说明"])
    ws_info.append(["ZWCAD2026 2.0", "2026-07-01 10:00:00", "版本问题追踪历史数据"])

    ws = wb.create_sheet("2026-07-01")
    ws.append(["日期", "总问题数", "已解决", "进行中", "待处理"])
    ws.append(["2026-07-01", 3, 1, 1, 1])
    ws.append([])
    ws.append(["部门", "问题数"])
    ws.append(["算法组", 2])
    ws.append(["DB组", 1])
    ws.append([])
    ws.append(["状态", "数量"])
    ws.append(["Open", 1])
    ws.append(["Closed", 2])
    ws.append([])
    ws.append(["需求状态", "数量"])
    ws.append(["已验证", 3])
    ws.append([])
    ws.append(["Key", "Summary", "Status", "所在部门", "Requirement Status", "Assignee"])
    ws.append(["Z-1", "s1", "Open", "算法组", "已验证", "Alice"])
    ws.append(["Z-2", "s2", "Closed", "DB组", "已验证", "Bob"])

    wb.save(path)


def test_parse_sheet_blocks(tmp_path):
    xlsx = tmp_path / "version_tracking_ZWCAD2026_2.0.xlsx"
    build_fixture_xlsx(xlsx)
    from openpyxl import load_workbook

    ws = load_workbook(xlsx)["2026-07-01"]
    parsed = parse_sheet(ws)
    assert parsed["total_issues"] == 3
    assert parsed["department_counts"] == {"算法组": 2, "DB组": 1}
    assert parsed["status_counts"] == {"Open": 1, "Closed": 2}
    assert parsed["requirement_status_counts"] == {"已验证": 3}
    assert parsed["issues_detail"][0] == {
        "key": "Z-1",
        "summary": "s1",
        "status": "Open",
        "department": "算法组",
        "requirement_status": "已验证",
        "assignee": "Alice",
        "task_owner": "",
    }


def test_migrate_file_writes_snapshots(tmp_path):
    xlsx = tmp_path / "version_tracking_ZWCAD2026_2.0.xlsx"
    build_fixture_xlsx(xlsx)
    out_dir = tmp_path / "out"
    count = migrate_file(xlsx, out_dir)
    assert count == 1
    snap = vt.load_snapshot(out_dir, "ZWCAD2026 2.0", "2026-07-01")
    assert snap["version"] == "ZWCAD2026 2.0"  # 文件名下划线还原为空格
    assert snap["date"] == "2026-07-01"
    assert snap["total_issues"] == 3
    assert snap["collected_at"] == "2026-07-01T00:00:00+08:00"
    assert len(snap["issues_detail"]) == 2
