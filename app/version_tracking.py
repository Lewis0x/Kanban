from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date as date_type
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage" / "version_tracking"

BEIJING_TZ = timezone(timedelta(hours=8))

_SLUG_INVALID = re.compile(r'[\\/:*?"<>|\s]+')

_DATE_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def version_slug(version: str) -> str:
    slug = _SLUG_INVALID.sub("_", str(version).strip())
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug or "unknown"


def build_version_jql(project: str, version: str) -> str:
    escaped = str(version).replace('"', '\\"')
    return f'project = {project} AND fixVersion in ("{escaped}")'


def _stringify_custom_value(raw: Any) -> str:
    """Jira 自定义字段可能是 dict（value/name/displayName）、list 或标量。"""
    if raw is None:
        return ""
    if isinstance(raw, dict):
        for key in ("displayName", "value", "name"):
            if raw.get(key):
                return str(raw[key]).strip()
        return ""
    if isinstance(raw, list):
        parts = [_stringify_custom_value(item) for item in raw]
        return ", ".join(part for part in parts if part)
    return str(raw).strip()


def _extract_requirement_status(raw: Any, version: str | None) -> str:
    """需求状态字段（如 customfield_10303）真实形状是 [{version, status}] 列表，
    按快照目标版本过滤取 status；其他形状回退到通用解析。"""
    items: list[Any] | None = None
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict) and ("version" in raw or "status" in raw):
        items = [raw]
    if items is not None:
        for item in items:
            if not isinstance(item, dict):
                continue
            if version is not None and item.get("version") != version:
                continue
            if item.get("status"):
                return str(item["status"]).strip()
        return ""
    return _stringify_custom_value(raw)


def extract_issue_row(
    issue: dict[str, Any],
    *,
    task_owner_field: str | None,
    requirement_status_field: str | None,
    department_mapping: dict[str, str],
    version: str | None = None,
) -> dict[str, str]:
    fields = issue.get("fields") or {}
    status = ((fields.get("status") or {}).get("name")) or "未知"
    assignee = ((fields.get("assignee") or {}).get("displayName")) or "未分配"
    task_owner = _stringify_custom_value(fields.get(task_owner_field)) if task_owner_field else ""
    requirement_status = (
        _extract_requirement_status(fields.get(requirement_status_field), version)
        if requirement_status_field
        else ""
    )
    department = department_mapping.get(task_owner, "其他") if task_owner else "其他"
    return {
        "key": issue.get("key") or "",
        "summary": fields.get("summary") or "",
        "status": status,
        "assignee": assignee,
        "task_owner": task_owner,
        "requirement_status": requirement_status or "未设置",
        "department": department,
    }


def build_snapshot(
    version: str,
    issues: list[dict[str, Any]],
    *,
    jql: str,
    task_owner_field: str | None,
    requirement_status_field: str | None,
    department_mapping: dict[str, str],
    now: datetime | None = None,
) -> dict[str, Any]:
    rows = [
        extract_issue_row(
            issue,
            task_owner_field=task_owner_field,
            requirement_status_field=requirement_status_field,
            department_mapping=department_mapping,
            version=version,
        )
        for issue in issues
    ]
    now = now or datetime.now(BEIJING_TZ)
    return {
        "version": version,
        "date": now.strftime("%Y-%m-%d"),
        "collected_at": now.isoformat(timespec="seconds"),
        "jql": jql,
        "total_issues": len(rows),
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "department_counts": dict(Counter(row["department"] for row in rows)),
        "requirement_status_counts": dict(Counter(row["requirement_status"] for row in rows)),
        "issues_detail": rows,
    }


def snapshot_path(storage_dir: Path | str, version: str, date_str: str) -> Path:
    return Path(storage_dir) / version_slug(version) / f"{date_str}.json"


def save_snapshot(storage_dir: Path | str, snapshot: dict[str, Any]) -> Path:
    path = snapshot_path(storage_dir, snapshot["version"], snapshot["date"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return path


def load_snapshot(storage_dir: Path | str, version: str, date_str: str) -> dict[str, Any] | None:
    path = snapshot_path(storage_dir, version, date_str)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def list_snapshot_dates(storage_dir: Path | str, version: str) -> list[str]:
    folder = Path(storage_dir) / version_slug(version)
    if not folder.exists():
        return []
    return sorted(p.stem for p in folder.glob("*.json") if _DATE_NAME.fullmatch(p.stem))


def classify_status_counts(status_counts: dict[str, int], status_mapping: dict[str, list[str]]) -> dict[str, int]:
    """按看板 status_mapping 把状态计数归为 已解决/进行中/待处理 三桶（review 并入进行中）。"""
    done = set(status_mapping.get("done") or [])
    todo = set(status_mapping.get("todo") or [])
    wip = set(status_mapping.get("in_progress") or []) | set(status_mapping.get("review") or [])
    result = {"resolved": 0, "in_progress": 0, "todo": 0}
    for status, count in (status_counts or {}).items():
        if status in done:
            result["resolved"] += int(count)
        elif status in wip:
            result["in_progress"] += int(count)
        elif status in todo:
            result["todo"] += int(count)
    return result


def build_trend_data(
    storage_dir: Path | str,
    version: str,
    *,
    days: int,
    status_mapping: dict[str, list[str]],
    today: date_type | None = None,
) -> dict[str, Any]:
    today = today or datetime.now(BEIJING_TZ).date()
    cutoff = (today - timedelta(days=days)).strftime("%Y-%m-%d")
    snapshots: list[dict[str, Any]] = []
    for date_str in list_snapshot_dates(storage_dir, version):
        if date_str < cutoff:
            continue
        snap = load_snapshot(storage_dir, version, date_str)
        if snap is None:
            continue  # 损坏文件跳过，不炸整条趋势
        snapshots.append(snap)

    all_depts: set[str] = set()
    all_statuses: set[str] = set()
    all_req: set[str] = set()
    for snap in snapshots:
        all_depts.update((snap.get("department_counts") or {}).keys())
        all_statuses.update((snap.get("status_counts") or {}).keys())
        all_req.update((snap.get("requirement_status_counts") or {}).keys())

    trend: dict[str, Any] = {
        "version": version,
        "dates": [snap["date"] for snap in snapshots],
        "total_issues": [int(snap.get("total_issues", 0)) for snap in snapshots],
        "resolved": [],
        "in_progress": [],
        "todo": [],
        "department_trends": {dept: [] for dept in sorted(all_depts)},
        "status_trends": {status: [] for status in sorted(all_statuses)},
        "requirement_status_trends": {req: [] for req in sorted(all_req)},
        "latest": None,
    }
    for snap in snapshots:
        classified = classify_status_counts(snap.get("status_counts") or {}, status_mapping)
        trend["resolved"].append(classified["resolved"])
        trend["in_progress"].append(classified["in_progress"])
        trend["todo"].append(classified["todo"])
        for dept in trend["department_trends"]:
            trend["department_trends"][dept].append(int((snap.get("department_counts") or {}).get(dept, 0)))
        for status in trend["status_trends"]:
            trend["status_trends"][status].append(int((snap.get("status_counts") or {}).get(status, 0)))
        for req in trend["requirement_status_trends"]:
            trend["requirement_status_trends"][req].append(
                int((snap.get("requirement_status_counts") or {}).get(req, 0))
            )
    if snapshots:
        last = snapshots[-1]
        trend["latest"] = {
            "date": last["date"],
            "collected_at": last.get("collected_at"),
            "department_counts": last.get("department_counts") or {},
        }
    return trend


def collect_and_save(
    client: Any,
    cfg: dict[str, Any],
    version: str,
    storage_dir: Path | str | None = None,
) -> dict[str, Any]:
    """采集一个版本的今日快照并落盘。client 需提供 get_issues_by_raw_jql。"""
    vt_cfg = cfg.get("version_tracking") or {}
    targets = vt_cfg.get("target_versions") or []
    if version not in targets:
        raise ValueError(f"Version not in version_tracking.target_versions: {version}")
    jql = build_version_jql(vt_cfg.get("project") or "ZWCAD", version)
    fields = ["summary", "status", "assignee", "fixVersions"]
    task_owner_field = cfg.get("task_owner_field")
    requirement_status_field = vt_cfg.get("requirement_status_field")
    if task_owner_field:
        fields.append(task_owner_field)
    if requirement_status_field:
        fields.append(requirement_status_field)
    issues = client.get_issues_by_raw_jql(jql, fields=fields)
    snapshot = build_snapshot(
        version,
        issues,
        jql=jql,
        task_owner_field=task_owner_field,
        requirement_status_field=requirement_status_field,
        department_mapping=vt_cfg.get("department_mapping") or {},
    )
    save_snapshot(storage_dir or DEFAULT_STORAGE_DIR, snapshot)
    return snapshot
