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
    """按 affectedVersion 过滤，与实时看板 config.jql_filters 的口径保持一致
    （不用 fixVersion：那是"目标修复版本"，跟看板统计的是同一批问题才有意义）。"""
    escaped = str(version).replace('"', '\\"')
    return f'project = {project} AND affectedVersion = "{escaped}"'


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


STATUS_BUCKET_NAMES = ["待处理", "进行中", "审核中", "已解决", "其他"]


def classify_status_counts_5bucket(status_counts: dict[str, int], status_mapping: dict[str, list[str]]) -> dict[str, int]:
    """按看板 status_mapping 把状态计数归为 待处理/进行中/审核中/已解决/其他 五桶（未匹配状态落入「其他」）。"""
    done = set(status_mapping.get("done") or [])
    todo = set(status_mapping.get("todo") or [])
    review = set(status_mapping.get("review") or [])
    wip = set(status_mapping.get("in_progress") or [])
    result = {name: 0 for name in STATUS_BUCKET_NAMES}
    for status, count in (status_counts or {}).items():
        count = int(count)
        if status in done:
            result["已解决"] += count
        elif status in review:
            result["审核中"] += count
        elif status in wip:
            result["进行中"] += count
        elif status in todo:
            result["待处理"] += count
        else:
            result["其他"] += count
    return result


def compute_open_remaining(total_issues: list[int], resolved: list[int]) -> list[int]:
    """未解决余量 = total − resolved（resolved 按 status_mapping done 桶）。"""
    return [int(total) - int(r) for total, r in zip(total_issues, resolved)]


def compute_unclassified(
    total_issues: list[int], resolved: list[int], in_progress: list[int], todo: list[int]
) -> list[int]:
    """未归类数量 = total − (resolved+in_progress+todo)，clamp 到非负。"""
    result = []
    for total, r, ip, t in zip(total_issues, resolved, in_progress, todo):
        result.append(max(0, int(total) - (int(r) + int(ip) + int(t))))
    return result


def compute_dept_open_counts(
    issues_detail: list[dict[str, Any]], status_mapping: dict[str, list[str]]
) -> dict[str, int]:
    """逐条 issues_detail 按部门统计未解决（非 done 桶）数量。"""
    done = set(status_mapping.get("done") or [])
    counts: Counter = Counter()
    for row in issues_detail or []:
        if row.get("status") in done:
            continue
        dept = row.get("department") or "其他"
        counts[dept] += 1
    return dict(counts)


def compute_requirement_pct(requirement_status_counts: dict[str, int], total: int) -> dict[str, float]:
    """需求状态占比（百分比，保留 1 位小数）；total=0 时全部为 0.0，避免除零。"""
    if not total:
        return {status: 0.0 for status in (requirement_status_counts or {})}
    return {
        status: round(int(count) / total * 100, 1) for status, count in (requirement_status_counts or {}).items()
    }


def compute_coverage_rate(
    requirement_status_counts: dict[str, int], total: int, uncovered_statuses: list[str]
) -> float:
    """验证覆盖率 = (total − Σ uncovered 状态) / total × 100；total=0 时返回 0.0。"""
    if not total:
        return 0.0
    uncovered_set = set(uncovered_statuses or [])
    uncovered_count = sum(
        int(count) for status, count in (requirement_status_counts or {}).items() if status in uncovered_set
    )
    return round((total - uncovered_count) / total * 100, 1)


def compute_flow(
    prev_snapshot: dict[str, Any], curr_snapshot: dict[str, Any], status_mapping: dict[str, list[str]]
) -> dict[str, Any]:
    """相邻两个快照 issues_detail 的 key 集合差：added/removed/resolved_new + inflow/outflow 计数。

    - added：今日有昨日无（不过滤）
    - removed：昨日有今日无，且昨日状态非 done（昨日已 done 的消失不算流出）
    - resolved_new：两日都在，昨日非 done、今日 done
    - inflow：added 中今日状态非 done 的条数
    - outflow：resolved_new 条数 + removed 条数
    """
    done = set(status_mapping.get("done") or [])
    prev_rows = {row["key"]: row for row in (prev_snapshot.get("issues_detail") or []) if row.get("key")}
    curr_rows = {row["key"]: row for row in (curr_snapshot.get("issues_detail") or []) if row.get("key")}
    prev_keys = set(prev_rows)
    curr_keys = set(curr_rows)

    added = sorted(curr_keys - prev_keys)
    removed = sorted(key for key in (prev_keys - curr_keys) if prev_rows[key].get("status") not in done)
    resolved_new = sorted(
        key
        for key in (prev_keys & curr_keys)
        if prev_rows[key].get("status") not in done and curr_rows[key].get("status") in done
    )
    inflow = sum(1 for key in added if curr_rows[key].get("status") not in done)
    outflow = len(resolved_new) + len(removed)

    return {
        "date": curr_snapshot.get("date"),
        "inflow": inflow,
        "outflow": outflow,
        "added": added,
        "removed": removed,
        "resolved_new": resolved_new,
    }


def _linear_slope(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    denominator = sum((x - mean_x) ** 2 for x in xs)
    if denominator == 0:
        return 0.0
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    return numerator / denominator


def compute_forecast(dates: list[str], open_remaining: list[int]) -> dict[str, Any] | None:
    """对最近 min(7, N) 天 open_remaining 做线性拟合。快照 <2 天 → None。

    slope ≥ 0 → diverging=True，eta_date=None；slope < 0 → eta_date = 末日 + open/|slope|（四舍五入天）。
    """
    n = len(dates)
    if n < 2:
        return None
    window = min(7, n)
    window_dates = dates[-window:]
    window_values = [float(v) for v in open_remaining[-window:]]
    xs = [float(i) for i in range(window)]
    slope = _linear_slope(xs, window_values)
    if slope >= 0:
        return {"slope_per_day": round(slope, 2), "eta_date": None, "diverging": True, "window_days": window}
    last_open = window_values[-1]
    days_to_zero = round(last_open / abs(slope))
    last_date = datetime.strptime(window_dates[-1], "%Y-%m-%d").date()
    eta_date = (last_date + timedelta(days=days_to_zero)).strftime("%Y-%m-%d")
    return {"slope_per_day": round(slope, 2), "eta_date": eta_date, "diverging": False, "window_days": window}


def select_next_milestone(milestones: list[dict[str, str]], today: date_type) -> dict[str, Any] | None:
    """从里程碑列表中取「未来最近一个」（日期 >= today），无匹配返回 None。"""
    upcoming: list[tuple[date_type, dict[str, str]]] = []
    for milestone in milestones or []:
        date_str = milestone.get("date")
        if not date_str:
            continue
        try:
            m_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if m_date >= today:
            upcoming.append((m_date, milestone))
    if not upcoming:
        return None
    upcoming.sort(key=lambda pair: pair[0])
    m_date, milestone = upcoming[0]
    return {
        "name": milestone.get("name"),
        "date": milestone.get("date"),
        "days_to_milestone": (m_date - today).days,
    }


def build_insights(
    storage_dir: Path | str,
    version: str,
    *,
    days: int,
    status_mapping: dict[str, list[str]],
    vt_cfg: dict[str, Any],
    today: date_type | None = None,
) -> dict[str, Any]:
    """组装版本驾驶舱 /insights 端点的完整分析结果（见 DESIGN.md 附：版本驾驶舱）。"""
    today = today or datetime.now(BEIJING_TZ).date()
    cutoff = (today - timedelta(days=days)).strftime("%Y-%m-%d")
    snapshots: list[dict[str, Any]] = []
    for date_str in list_snapshot_dates(storage_dir, version):
        if date_str < cutoff:
            continue
        snap = load_snapshot(storage_dir, version, date_str)
        if snap is None:
            continue
        snapshots.append(snap)

    dates = [snap["date"] for snap in snapshots]
    total_issues = [int(snap.get("total_issues", 0)) for snap in snapshots]

    resolved: list[int] = []
    in_progress: list[int] = []
    todo: list[int] = []
    for snap in snapshots:
        classified = classify_status_counts(snap.get("status_counts") or {}, status_mapping)
        resolved.append(classified["resolved"])
        in_progress.append(classified["in_progress"])
        todo.append(classified["todo"])

    open_remaining = compute_open_remaining(total_issues, resolved)
    unclassified = compute_unclassified(total_issues, resolved, in_progress, todo)
    stacked_status = {
        "resolved": resolved,
        "in_progress": in_progress,
        "todo": todo,
        "other": unclassified,
    }

    status_bucket_trends: dict[str, list[int]] = {name: [] for name in STATUS_BUCKET_NAMES}
    for snap in snapshots:
        bucketed = classify_status_counts_5bucket(snap.get("status_counts") or {}, status_mapping)
        for name in STATUS_BUCKET_NAMES:
            status_bucket_trends[name].append(bucketed[name])

    all_depts: set[str] = set()
    dept_open_per_day: list[dict[str, int]] = []
    for snap in snapshots:
        counts = compute_dept_open_counts(snap.get("issues_detail") or [], status_mapping)
        dept_open_per_day.append(counts)
        all_depts.update(counts.keys())
    dept_open_trends = {dept: [day.get(dept, 0) for day in dept_open_per_day] for dept in sorted(all_depts)}
    dept_open_latest = dict(dept_open_per_day[-1]) if dept_open_per_day else {}

    all_req: set[str] = set()
    req_pct_per_day: list[dict[str, float]] = []
    for snap, total in zip(snapshots, total_issues):
        pct = compute_requirement_pct(snap.get("requirement_status_counts") or {}, total)
        req_pct_per_day.append(pct)
        all_req.update(pct.keys())
    requirement_pct_trends = {
        req: [day.get(req, 0.0) for day in req_pct_per_day] for req in sorted(all_req)
    }

    flow: list[dict[str, Any]] = [
        compute_flow(snapshots[i - 1], snapshots[i], status_mapping) for i in range(1, len(snapshots))
    ]

    forecast = compute_forecast(dates, open_remaining)

    uncovered_statuses = vt_cfg.get("uncovered_requirement_statuses") or ["UNCOVERED", "未设置"]
    coverage_rate = (
        compute_coverage_rate(snapshots[-1].get("requirement_status_counts") or {}, total_issues[-1], uncovered_statuses)
        if snapshots
        else 0.0
    )

    milestones_cfg = (vt_cfg.get("milestones") or {}).get(version) or []
    milestone = select_next_milestone(milestones_cfg, today)

    open_now = open_remaining[-1] if open_remaining else 0
    net_change = (open_remaining[-1] - open_remaining[-2]) if len(open_remaining) >= 2 else 0
    resolved_now = resolved[-1] if resolved else 0
    total_now = total_issues[-1] if total_issues else 0
    resolution_rate = round(resolved_now / total_now * 100, 1) if total_now else 0.0

    kpis = {
        "total": total_now,
        "open": open_now,
        "net_change": net_change,
        "resolution_rate": resolution_rate,
        "coverage_rate": coverage_rate,
        "milestone_name": milestone["name"] if milestone else None,
        "days_to_milestone": milestone["days_to_milestone"] if milestone else None,
    }

    return {
        "version": version,
        "jql": snapshots[-1].get("jql") if snapshots else None,
        "dates": dates,
        "open_remaining": open_remaining,
        "unclassified": unclassified,
        "stacked_status": stacked_status,
        "status_bucket_trends": status_bucket_trends,
        "dept_open_trends": dept_open_trends,
        "dept_open_latest": dept_open_latest,
        "requirement_pct_trends": requirement_pct_trends,
        "flow": flow,
        "forecast": forecast,
        "kpis": kpis,
        "milestones": milestones_cfg,
    }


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
    fields = ["summary", "status", "assignee", "versions"]  # versions = Affects Version/s（对应 JQL 的 affectedVersion）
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
