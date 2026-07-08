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


def extract_issue_row(
    issue: dict[str, Any],
    *,
    task_owner_field: str | None,
    requirement_status_field: str | None,
    department_mapping: dict[str, str],
) -> dict[str, str]:
    fields = issue.get("fields") or {}
    status = ((fields.get("status") or {}).get("name")) or "未知"
    assignee = ((fields.get("assignee") or {}).get("displayName")) or "未分配"
    task_owner = _stringify_custom_value(fields.get(task_owner_field)) if task_owner_field else ""
    requirement_status = (
        _stringify_custom_value(fields.get(requirement_status_field)) if requirement_status_field else ""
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
