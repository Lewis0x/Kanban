#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一次性迁移：老 JIRA 版本追踪 Excel → storage/version_tracking/ JSON 快照。

用法（Kanban 根目录）：
  .venv/Scripts/python.exe scripts/migrate_version_tracking_excel.py \
      --input "D:/Work/Lewis/jira/report/version_tracking_*.xlsx"
只读源文件；重跑覆盖目标 JSON（幂等）。
"""
from __future__ import annotations

import argparse
import glob
import re
import sys
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

from app.version_tracking import DEFAULT_STORAGE_DIR, save_snapshot  # noqa: E402

DATE_SHEET = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FILE_VERSION = re.compile(r"^version_tracking_(.+)\.xlsx$", re.IGNORECASE)

# 老表头 → 快照字段名
DETAIL_FIELDS = {
    "Key": "key",
    "Summary": "summary",
    "Status": "status",
    "所在部门": "department",
    "Requirement Status": "requirement_status",
    "Assignee": "assignee",
}


def _cell_str(value) -> str:
    return str(value).strip() if value is not None else ""


def _read_pairs(rows, start, target):
    """从 start 行开始读「名称, 数量」对，遇空行/空首列停止；返回停止行号。"""
    i = start
    while i < len(rows):
        row = rows[i]
        first = _cell_str(row[0] if len(row) > 0 else None)
        second = row[1] if len(row) > 1 else None
        if not first:
            break
        try:
            target[first] = int(second)
        except (TypeError, ValueError):
            pass
        i += 1
    return i


def parse_sheet(ws) -> dict:
    """解析老版 sheet 的四个区块 + 明细区块（启发式，一次性工具）。"""
    rows = [tuple(row) for row in ws.iter_rows(values_only=True)]
    parsed = {
        "total_issues": 0,
        "status_counts": {},
        "department_counts": {},
        "requirement_status_counts": {},
        "issues_detail": [],
    }
    i = 0
    while i < len(rows):
        cells = [_cell_str(c) for c in rows[i]]
        if "总问题数" in cells:
            col = cells.index("总问题数")
            if i + 1 < len(rows) and len(rows[i + 1]) > col:
                try:
                    parsed["total_issues"] = int(rows[i + 1][col])
                except (TypeError, ValueError):
                    pass
            i += 2
            continue
        if cells[:2] == ["部门", "问题数"]:
            i = _read_pairs(rows, i + 1, parsed["department_counts"])
            continue
        if cells[:2] == ["状态", "数量"]:
            i = _read_pairs(rows, i + 1, parsed["status_counts"])
            continue
        if cells[:2] == ["需求状态", "数量"]:
            i = _read_pairs(rows, i + 1, parsed["requirement_status_counts"])
            continue
        if cells and cells[0] == "Key":
            header = cells
            i += 1
            while i < len(rows) and _cell_str(rows[i][0] if rows[i] else None):
                values = rows[i]
                item = {field: "" for field in DETAIL_FIELDS.values()}
                item["task_owner"] = ""
                for j, name in enumerate(header):
                    if name in DETAIL_FIELDS and j < len(values):
                        item[DETAIL_FIELDS[name]] = _cell_str(values[j])
                parsed["issues_detail"].append(item)
                i += 1
            continue
        i += 1
    return parsed


def migrate_file(xlsx_path, out_dir) -> int:
    """迁移单个 Excel；返回成功迁移的快照天数。"""
    xlsx_path = Path(xlsx_path)
    match = FILE_VERSION.match(xlsx_path.name)
    version = match.group(1).replace("_", " ") if match else xlsx_path.stem
    workbook = load_workbook(xlsx_path, read_only=False, data_only=True)
    migrated = 0
    for sheet_name in workbook.sheetnames:
        if not DATE_SHEET.match(sheet_name):
            continue
        parsed = parse_sheet(workbook[sheet_name])
        snapshot = {
            "version": version,
            "date": sheet_name,
            "collected_at": f"{sheet_name}T00:00:00+08:00",
            "jql": "",  # 老数据无 JQL 记录
            **parsed,
        }
        save_snapshot(out_dir, snapshot)
        if not parsed["issues_detail"]:
            print(f"  [WARN] {version} {sheet_name}: 未解析出明细，仅迁移聚合数据")
        migrated += 1
    return migrated


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="迁移老版本追踪 Excel 到 JSON 快照")
    parser.add_argument("--input", required=True, help="xlsx 路径或 glob 模式")
    parser.add_argument("--out", default=str(DEFAULT_STORAGE_DIR), help="输出目录（缺省 storage/version_tracking）")
    args = parser.parse_args(argv)

    files = sorted(glob.glob(args.input))
    if not files:
        print(f"未匹配到文件: {args.input}")
        return 2
    total = 0
    for file_path in files:
        count = migrate_file(file_path, args.out)
        print(f"[OK] {file_path}: {count} 天快照")
        total += count
    print(f"完成，共迁移 {total} 天快照 → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
