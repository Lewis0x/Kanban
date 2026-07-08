# 版本趋势 Tab 实施计划（Version Trend Tab Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `Lewis/jira` 版本问题追踪（每日快照 + 趋势分析）并入本看板，成为「版本趋势」tab；现有看板功能原样保留为「实时看板」tab。

**Architecture:** 新增 `app/version_tracking.py`（采集/统计/JSON 存取/趋势组装，纯函数为主）+ 4 个 Flask API + 前端 tab 化（vanilla JS + 本地 vendor 的 Chart.js）。快照按 `storage/version_tracking/<版本slug>/<YYYY-MM-DD>.json` 存储。设计全文见 `DESIGN.md`。

**Tech Stack:** Flask 3 / PyYAML / openpyxl（迁移读 Excel）/ Chart.js 4（本地 vendor）/ pytest。

**硬性约束（每个任务都适用）：**
- 工作目录：`D:\Work\Lewis\Kanban`（独立 git 仓库），分支 `feature/version-trend-tab`。**不是**会话 worktree。
- 测试一律用仓库自带 venv：`.venv/Scripts/python.exe -m pytest`（Windows 本机，禁 WSL/Docker/Linux）。
- **绝不 `git push`**、不开 PR；只本地 commit（Conventional Commits）。
- **不改 `D:\Work\Lewis\jira` 任何文件**（双轨过渡，只读参考）。
- 不引入新 Python 依赖（迁移脚本用 openpyxl，不用 pandas）。
- `config/jira_auth.yaml` 已 gitignore（含真实凭据），**不得提交**；可提交的是 `jira_auth.example.yaml`。

---

## Task 1: 配置解析 `version_tracking` 节

**Files:**
- Modify: `app/config.py`（`load_config` 返回 dict 增加 `version_tracking` 键）
- Test: `tests/test_config.py`（追加）

- [ ] **Step 1: 写失败测试**（追加到 `tests/test_config.py` 末尾）

```python
VT_BASE_YAML = """
base_url: https://jira.local/
username: u
password: p
"""


def test_load_config_parses_version_tracking(tmp_path):
    config_file = tmp_path / "auth.yaml"
    config_file.write_text(
        VT_BASE_YAML
        + """
version_tracking:
  target_versions: ["ZWCAD2026 2.0", " ", "ZWCAD2026 1.2"]
  project: ZWCAD
  trend_days: 45
  requirement_status_field: 10303
  department_mapping:
    陈兴: 算法组
    "": 空名字应被丢弃
""",
        encoding="utf-8",
    )
    cfg = load_config(str(config_file))
    vt = cfg["version_tracking"]
    assert vt["target_versions"] == ["ZWCAD2026 2.0", "ZWCAD2026 1.2"]
    assert vt["project"] == "ZWCAD"
    assert vt["trend_days"] == 45
    assert vt["requirement_status_field"] == "customfield_10303"
    assert vt["department_mapping"] == {"陈兴": "算法组"}


def test_load_config_version_tracking_defaults(tmp_path):
    config_file = tmp_path / "auth.yaml"
    config_file.write_text(VT_BASE_YAML, encoding="utf-8")
    cfg = load_config(str(config_file))
    vt = cfg["version_tracking"]
    assert vt["target_versions"] == []
    assert vt["project"] == "ZWCAD"
    assert vt["trend_days"] == 30
    assert vt["requirement_status_field"] is None
    assert vt["department_mapping"] == {}
```

注意：`tests/test_config.py` 现有内容里如果已有 import（`load_config` 等）就复用，不重复 import。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd /d/Work/Lewis/Kanban && .venv/Scripts/python.exe -m pytest tests/test_config.py -q`
Expected: 新增 2 个用例 FAIL（KeyError: 'version_tracking'）

- [ ] **Step 3: 实现**（`app/config.py`）

在 `load_config` 的 `return` 语句**之前**加：

```python
    vt_raw = content.get("version_tracking") or {}
    department_mapping: dict[str, str] = {}
    for name, dept in (vt_raw.get("department_mapping") or {}).items():
        name_s, dept_s = str(name).strip(), str(dept).strip()
        if name_s and dept_s:
            department_mapping[name_s] = dept_s
    version_tracking = {
        "target_versions": [str(v).strip() for v in (vt_raw.get("target_versions") or []) if str(v).strip()],
        "project": str(vt_raw.get("project") or "ZWCAD").strip(),
        "trend_days": int(vt_raw.get("trend_days", 30)),
        "requirement_status_field": normalize_task_owner_field_id(vt_raw.get("requirement_status_field")),
        "department_mapping": department_mapping,
    }
```

并在 return 的 dict 里（`"task_owner_field"` 那行之后）加：

```python
        "version_tracking": version_tracking,
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_config.py -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add app/config.py tests/test_config.py
git commit -m "feat(config): parse version_tracking section"
```

---

## Task 2: `JiraClient.get_issues_by_raw_jql`

**Files:**
- Modify: `app/jira_client.py`
- Create: `tests/test_jira_client.py`

- [ ] **Step 1: 写失败测试**（新文件 `tests/test_jira_client.py`）

```python
from __future__ import annotations

import pytest

from app.jira_client import JiraClient, JiraClientError, JiraConfig


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload
        self.status_code = 200
        self.text = ""

    def json(self):
        return self._payload


class FakeSession:
    """记录每次请求参数，按序返回预置分页。"""

    def __init__(self, pages):
        self.pages = pages
        self.calls: list[dict] = []
        self.headers: dict = {}
        self.auth = None

    def request(self, method, url, params=None, timeout=None, verify=None):
        self.calls.append({"url": url, "params": params})
        return FakeResponse(self.pages[len(self.calls) - 1])


def make_client(pages, jql_filters=None):
    config = JiraConfig(base_url="https://jira.local", username="u", password="p", jql_filters=jql_filters)
    session = FakeSession(pages)
    return JiraClient(config, session=session), session


def test_raw_jql_passes_through_without_config_filters():
    pages = [{"issues": [{"key": "A-1"}], "total": 1}]
    client, session = make_client(pages, jql_filters=["project = OTHER"])
    issues = client.get_issues_by_raw_jql('fixVersion in ("V1")', fields=["summary", "status"])
    assert [i["key"] for i in issues] == ["A-1"]
    params = session.calls[0]["params"]
    assert params["jql"] == 'fixVersion in ("V1")'  # 不掺配置过滤
    assert params["fields"] == "summary,status"
    assert "expand" not in params  # 不拉 changelog


def test_raw_jql_paginates():
    pages = [
        {"issues": [{"key": f"A-{i}"} for i in range(100)], "total": 150},
        {"issues": [{"key": f"A-{i}"} for i in range(100, 150)], "total": 150},
    ]
    client, session = make_client(pages)
    issues = client.get_issues_by_raw_jql("project = X")
    assert len(issues) == 150
    assert len(session.calls) == 2
    assert session.calls[1]["params"]["startAt"] == 100


def test_raw_jql_rejects_empty():
    client, _ = make_client([])
    with pytest.raises(JiraClientError):
        client.get_issues_by_raw_jql("  ")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_jira_client.py -q`
Expected: FAIL（AttributeError: get_issues_by_raw_jql）

- [ ] **Step 3: 实现**（`app/jira_client.py` 末尾、类内追加方法）

```python
    def get_issues_by_raw_jql(self, jql: str, fields: list[str] | None = None) -> list[dict[str, Any]]:
        """按原样执行 JQL（不拼接 config.jql_filters、不拉 changelog）。

        版本趋势采集专用：查询口径必须独立于看板过滤配置。
        """
        if not (jql or "").strip():
            raise JiraClientError("Raw JQL must not be empty")
        issues: list[dict[str, Any]] = []
        start_at = 0
        max_results = 100
        fields_param = ",".join(fields) if fields else "summary,status,assignee"
        while True:
            params: dict[str, Any] = {
                "startAt": start_at,
                "maxResults": max_results,
                "jql": jql,
                "fields": fields_param,
            }
            data = self._request("GET", "/rest/api/2/search", params=params)
            chunk = data.get("issues", [])
            issues.extend(chunk)
            total = int(data.get("total", len(issues)))
            if start_at + max_results >= total or not chunk:
                break
            start_at += max_results
        return issues
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_jira_client.py -q`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add app/jira_client.py tests/test_jira_client.py
git commit -m "feat(jira): add raw-JQL search bypassing board filters"
```

---

## Task 3: 快照统计核心（`app/version_tracking.py` 第一部分）

**Files:**
- Create: `app/version_tracking.py`
- Create: `tests/test_version_tracking.py`

- [ ] **Step 1: 写失败测试**（新文件 `tests/test_version_tracking.py`）

```python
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_tracking.py -q`
Expected: FAIL（ModuleNotFoundError / ImportError）

- [ ] **Step 3: 实现**（新文件 `app/version_tracking.py`）

```python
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
```

（`date_type`、`os`、`_DATE_NAME` 在 Task 4/5 使用，先一并 import。）

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_tracking.py -q`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add app/version_tracking.py tests/test_version_tracking.py
git commit -m "feat(vt): snapshot stats core (slug/jql/extract/build)"
```

---

## Task 4: 快照 JSON 存储（原子写 / 读取 / 列举）

**Files:**
- Modify: `app/version_tracking.py`（追加函数）
- Modify: `tests/test_version_tracking.py`（追加用例）

- [ ] **Step 1: 写失败测试**（追加）

```python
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_tracking.py -q`
Expected: 新增 4 个 FAIL（AttributeError: save_snapshot）

- [ ] **Step 3: 实现**（`app/version_tracking.py` 追加）

```python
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_tracking.py -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add app/version_tracking.py tests/test_version_tracking.py
git commit -m "feat(vt): atomic JSON snapshot storage"
```

---

## Task 5: 趋势组装（status_mapping 归类 + 序列对齐）

**Files:**
- Modify: `app/version_tracking.py`（追加）
- Modify: `tests/test_version_tracking.py`（追加）

- [ ] **Step 1: 写失败测试**（追加）

```python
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_tracking.py -q`
Expected: 新增 3 个 FAIL

- [ ] **Step 3: 实现**（`app/version_tracking.py` 追加）

```python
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_tracking.py -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add app/version_tracking.py tests/test_version_tracking.py
git commit -m "feat(vt): trend assembly with status_mapping buckets"
```

---

## Task 6: `collect_and_save` + CLI 采集入口

**Files:**
- Modify: `app/version_tracking.py`（追加）
- Create: `scripts/collect_version_snapshot.py`
- Modify: `tests/test_version_tracking.py`（追加）

- [ ] **Step 1: 写失败测试**（追加）

```python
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_tracking.py -q`
Expected: 新增 2 个 FAIL

- [ ] **Step 3: 实现**（`app/version_tracking.py` 追加）

```python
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
```

- [ ] **Step 4: CLI 脚本**（新文件 `scripts/collect_version_snapshot.py`）

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""采集 version_tracking.target_versions 的今日快照。

用法（Kanban 根目录）：
  .venv/Scripts/python.exe scripts/collect_version_snapshot.py           # 全部配置版本
  .venv/Scripts/python.exe scripts/collect_version_snapshot.py --version "ZWCAD2026 2.0"
任一版本失败退出码非零，供计划任务判断。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

from app import version_tracking
from app.config import load_config
from app.jira_client import JiraClient, JiraClientError, JiraConfig


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="采集版本趋势每日快照")
    parser.add_argument("--version", action="append", help="指定版本（可重复）；缺省采集配置的全部版本")
    parser.add_argument("--config", default=None, help="jira_auth.yaml 路径（缺省用 config/jira_auth.yaml）")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    targets = args.version or (cfg.get("version_tracking") or {}).get("target_versions") or []
    if not targets:
        print("未配置 version_tracking.target_versions，无事可做")
        return 2

    client = JiraClient(
        JiraConfig(
            base_url=cfg["base_url"],
            username=cfg["username"],
            password=cfg["password"],
            verify_ssl=cfg["verify_ssl"],
            timeout_seconds=cfg["request_timeout_seconds"],
            task_owner_field=cfg.get("task_owner_field"),
        )
    )
    failures = 0
    for version in targets:
        try:
            snap = version_tracking.collect_and_save(client, cfg, version)
            print(f"[OK] {version}: {snap['total_issues']} issues @ {snap['date']}")
        except (JiraClientError, ValueError) as error:
            failures += 1
            print(f"[FAIL] {version}: {error}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: 跑全部测试 + CLI 冒烟**

Run: `.venv/Scripts/python.exe -m pytest tests/ -q`
Expected: 全部 PASS（现有 54 + 新增）

Run: `.venv/Scripts/python.exe scripts/collect_version_snapshot.py --help`
Expected: 打印 usage，退出码 0

- [ ] **Step 6: Commit**

```bash
git add app/version_tracking.py scripts/collect_version_snapshot.py tests/test_version_tracking.py
git commit -m "feat(vt): collect_and_save plus CLI entry for scheduled runs"
```

---

## Task 7: Flask 路由（4 个端点）+ `create_app` 扩展

**Files:**
- Modify: `app/main.py`
- Create: `tests/test_version_routes.py`

- [ ] **Step 1: 写失败测试**（新文件 `tests/test_version_routes.py`）

```python
from __future__ import annotations

import pytest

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
    app = create_app(config_path=str(config_file), jira_client=fake, vt_storage_dir=tmp_path / "vt")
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


def test_versions_endpoint_empty_when_unconfigured():
    # 只注入 client、不给 config → cfg 为 None → 功能禁用态
    app = create_app(jira_client=FakeVtJira())
    response = app.test_client().get("/api/version_tracking/versions")
    assert response.status_code == 200
    assert response.get_json()["versions"] == []
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_version_routes.py -q`
Expected: FAIL（TypeError: unexpected keyword 'vt_storage_dir' / 404）

- [ ] **Step 3: 实现**（`app/main.py`）

3a. imports 区加：

```python
from . import version_tracking
```

3b. 签名与 cfg 初始化改为（原第 22-24 行）：

```python
def create_app(
    config_path: str | None = None,
    jira_client: JiraClient | None = None,
    vt_storage_dir: str | Path | None = None,
) -> Flask:
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    # 显式给了 config_path 时总是加载（便于测试同时注入 fake client 与配置）
    cfg = load_config(config_path) if (jira_client is None or config_path is not None) else None
```

3c. 在 `cache_dir = ...` 附近加：

```python
    vt_dir = Path(vt_storage_dir) if vt_storage_dir else version_tracking.DEFAULT_STORAGE_DIR
```

3d. 在 `@app.get("/")` 之前加 4 个路由：

```python
    @app.get("/api/version_tracking/versions")
    def api_vt_versions():
        runtime_cfg = get_runtime_config() or {}
        vt_cfg = runtime_cfg.get("version_tracking") or {}
        versions = []
        for version in vt_cfg.get("target_versions") or []:
            dates = version_tracking.list_snapshot_dates(vt_dir, version)
            latest = None
            if dates:
                snap = version_tracking.load_snapshot(vt_dir, version, dates[-1]) or {}
                latest = {"date": dates[-1], "collected_at": snap.get("collected_at")}
            versions.append({"version": version, "snapshot_days": len(dates), "latest": latest})
        return jsonify({"versions": versions, "trend_days": int(vt_cfg.get("trend_days", 30))})

    @app.post("/api/version_tracking/collect")
    def api_vt_collect():
        confirmed = (request.args.get("confirmed") or "").strip().lower() == "true"
        if not confirmed:
            return jsonify({"error": "Collect requires confirmation. Set confirmed=true."}), 400
        version = (request.args.get("version") or "").strip()
        runtime_cfg = get_runtime_config() or {}
        targets = (runtime_cfg.get("version_tracking") or {}).get("target_versions") or []
        if version not in targets:
            return jsonify({"error": f"version must be one of configured target_versions: {targets}"}), 400
        try:
            snapshot = version_tracking.collect_and_save(
                get_runtime_client(runtime_cfg), runtime_cfg, version, storage_dir=vt_dir
            )
        except JiraClientError as error:
            return jsonify({"error": str(error)}), 502
        return jsonify(
            {
                "version": snapshot["version"],
                "date": snapshot["date"],
                "collected_at": snapshot["collected_at"],
                "total_issues": snapshot["total_issues"],
            }
        )

    @app.get("/api/version_tracking/trend")
    def api_vt_trend():
        version = (request.args.get("version") or "").strip()
        runtime_cfg = get_runtime_config() or {}
        vt_cfg = runtime_cfg.get("version_tracking") or {}
        if version not in (vt_cfg.get("target_versions") or []):
            return jsonify({"error": "unknown version"}), 400
        try:
            days = int(request.args.get("days") or vt_cfg.get("trend_days", 30))
        except ValueError:
            return jsonify({"error": "days must be an integer"}), 400
        trend = version_tracking.build_trend_data(
            vt_dir, version, days=days, status_mapping=runtime_cfg.get("status_mapping") or {}
        )
        if not trend["dates"]:
            return jsonify({"error": "No snapshots for this version. Collect first."}), 404
        return jsonify(trend)

    @app.get("/api/version_tracking/snapshot")
    def api_vt_snapshot():
        version = (request.args.get("version") or "").strip()
        date_str = (request.args.get("date") or "").strip()
        runtime_cfg = get_runtime_config() or {}
        snap = version_tracking.load_snapshot(vt_dir, version, date_str)
        if snap is None:
            return jsonify({"error": "Snapshot not found"}), 404
        base_url = (runtime_cfg.get("base_url") or "https://jira.local").rstrip("/")
        rows = [dict(row, url=f"{base_url}/browse/{row.get('key', '')}") for row in snap.get("issues_detail") or []]
        return jsonify(
            {
                "version": snap["version"],
                "date": snap["date"],
                "collected_at": snap.get("collected_at"),
                "total_issues": snap.get("total_issues", 0),
                "issues_detail": rows,
            }
        )
```

注意 `Path` 需在 `app/main.py` 已有 import（第 7 行已有 `from pathlib import Path`，无需新增）。

- [ ] **Step 4: 跑全部测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/ -q`
Expected: 全部 PASS（含既有 54 个——`create_app` 兼容性回归重点看 `test_routes.py`）

- [ ] **Step 5: Commit**

```bash
git add app/main.py tests/test_version_routes.py
git commit -m "feat(api): version_tracking endpoints (versions/collect/trend/snapshot)"
```

---

## Task 8: Excel→JSON 迁移脚本

**Files:**
- Create: `scripts/migrate_version_tracking_excel.py`
- Create: `tests/test_migrate.py`

- [ ] **Step 1: 写失败测试**（新文件 `tests/test_migrate.py`）

```python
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_migrate.py -q`
Expected: FAIL（ModuleNotFoundError: migrate_version_tracking_excel）

- [ ] **Step 3: 实现**（新文件 `scripts/migrate_version_tracking_excel.py`）

```python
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_migrate.py -q`
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add scripts/migrate_version_tracking_excel.py tests/test_migrate.py
git commit -m "feat(vt): one-off Excel-to-JSON migration script"
```

---

## Task 9: Vendor Chart.js（本地静态资源）

**Files:**
- Create: `static/vendor/chart.umd.js`

- [ ] **Step 1: 下载**（走系统代理；若网络失败**停下汇报**，不得放假文件顶替）

```bash
cd /d/Work/Lewis/Kanban
mkdir -p static/vendor
curl -L --fail -o static/vendor/chart.umd.js "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.js"
```

- [ ] **Step 2: 校验**

```bash
wc -c static/vendor/chart.umd.js   # 期望 > 150000 字节
head -c 200 static/vendor/chart.umd.js   # 期望含 Chart.js 版权/UMD 头，而非 HTML 错误页
```

- [ ] **Step 3: Commit**

```bash
git add static/vendor/chart.umd.js
git commit -m "chore(vendor): add Chart.js 4.4.1 UMD bundle (local, no CDN at runtime)"
```

---

## Task 10: 前端 tab 结构（index.html + styles.css）

**Files:**
- Modify: `templates/index.html`
- Modify: `static/styles.css`（追加）

- [ ] **Step 1: index.html 加 tab 栏与容器**

10a. 在 `</header>`（第 23 行）之后、`<section class="filters-panel">` 之前插入：

```html
  <nav class="tab-bar">
    <button class="tab-btn active" data-tab="board" type="button">实时看板</button>
    <button class="tab-btn" data-tab="trend" type="button">版本趋势</button>
  </nav>

  <div id="tab-board" class="tab-panel">
```

10b. 在现有最后一个 `</section>`（analysis-panel 结束，第 153 行）之后、`<script>` 之前插入：

```html
  </div>

  <div id="tab-trend" class="tab-panel hidden">
    <section class="trend-controls">
      <select id="vtVersionSelect"></select>
      <select id="vtDaysSelect">
        <option value="30">最近30天</option>
        <option value="60">最近60天</option>
        <option value="90">最近90天</option>
      </select>
      <button id="vtCollectBtn" type="button">采集今日快照</button>
      <span id="vtLastCollected" class="status-text">最近采集：-</span>
      <span id="vtHint" class="status-text"></span>
    </section>
    <p id="vtEmptyHint" class="status-text hidden" style="padding: 0 16px;">
      未配置目标版本：请在 config/jira_auth.yaml 的 version_tracking.target_versions 中添加版本后重启。
    </p>
    <section class="trend-charts">
      <div class="chart-box"><h3>总量与解决进度</h3><canvas id="vtTotalChart"></canvas></div>
      <div class="chart-box"><h3>部门趋势</h3><canvas id="vtDeptChart"></canvas></div>
      <div class="chart-box"><h3>当前部门分布</h3><canvas id="vtDeptPie"></canvas></div>
      <div class="chart-box"><h3>状态分布</h3><canvas id="vtStatusChart"></canvas></div>
      <div class="chart-box"><h3>需求状态分布</h3><canvas id="vtReqChart"></canvas></div>
    </section>
    <section class="trend-detail">
      <h3>当日明细 <select id="vtDateSelect"></select></h3>
      <table id="vtDetailTable">
        <thead>
          <tr>
            <th>问题</th>
            <th>摘要</th>
            <th>状态</th>
            <th>部门</th>
            <th>需求状态</th>
            <th>经办人</th>
          </tr>
        </thead>
        <tbody></tbody>
      </table>
    </section>
  </div>
```

10c. 把 `<script src="/static/app.js"></script>` 替换为：

```html
  <script src="/static/vendor/chart.umd.js"></script>
  <script src="/static/app.js"></script>
  <script src="/static/trend.js"></script>
```

（`trend.js` 在 Task 11 创建；本任务结束时页面加载它会 404，属预期中间态，Task 11 立刻补上——两个任务连续执行不插入验证真机的步骤。）

- [ ] **Step 2: styles.css 追加**（文件末尾；如与现有配色变量冲突，以现有风格为准微调）

```css
/* ===== tabs ===== */
.tab-bar {
  display: flex;
  gap: 4px;
  padding: 8px 16px 0;
  border-bottom: 1px solid #d0d7de;
  background: #fff;
}
.tab-btn {
  padding: 8px 20px;
  border: 1px solid #d0d7de;
  border-bottom: none;
  border-radius: 6px 6px 0 0;
  background: #f6f8fa;
  cursor: pointer;
  font-size: 14px;
}
.tab-btn.active {
  background: #fff;
  font-weight: 600;
}
.hidden {
  display: none !important;
}

/* ===== version trend tab ===== */
.trend-controls {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 12px 16px;
  flex-wrap: wrap;
}
.trend-charts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
  gap: 16px;
  padding: 0 16px;
}
.chart-box {
  background: #fff;
  border: 1px solid #e1e4e8;
  border-radius: 8px;
  padding: 12px;
}
.chart-box h3 {
  margin: 0 0 8px;
  font-size: 14px;
}
.trend-detail {
  padding: 12px 16px;
}
.trend-detail table {
  width: 100%;
  border-collapse: collapse;
}
.trend-detail th,
.trend-detail td {
  border-bottom: 1px solid #e1e4e8;
  padding: 6px 8px;
  text-align: left;
  font-size: 13px;
}
```

- [ ] **Step 3: Commit**

```bash
git add templates/index.html static/styles.css
git commit -m "feat(ui): tab bar and version-trend tab skeleton"
```

---

## Task 11: 趋势前端逻辑（trend.js）

**Files:**
- Create: `static/trend.js`

- [ ] **Step 1: 实现**（新文件 `static/trend.js`，完整内容）

```javascript
// 版本趋势 tab：tab 切换 + 趋势图渲染。依赖全局 Chart（static/vendor/chart.umd.js）。
const vtElements = {
  tabButtons: document.querySelectorAll(".tab-btn"),
  panels: {
    board: document.getElementById("tab-board"),
    trend: document.getElementById("tab-trend"),
  },
  versionSelect: document.getElementById("vtVersionSelect"),
  daysSelect: document.getElementById("vtDaysSelect"),
  collectBtn: document.getElementById("vtCollectBtn"),
  lastCollected: document.getElementById("vtLastCollected"),
  hint: document.getElementById("vtHint"),
  emptyHint: document.getElementById("vtEmptyHint"),
  dateSelect: document.getElementById("vtDateSelect"),
  detailBody: document.querySelector("#vtDetailTable tbody"),
};

const vtState = {
  initialized: false,
  charts: {},
};

const VT_COLORS = [
  "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
  "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
];

function vtActivateTab(name) {
  Object.entries(vtElements.panels).forEach(([key, panel]) => {
    if (panel) panel.classList.toggle("hidden", key !== name);
  });
  vtElements.tabButtons.forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === name));
  if (window.location.hash !== `#${name}`) {
    history.replaceState(null, "", `#${name}`);
  }
  if (name === "trend" && !vtState.initialized) {
    vtState.initialized = true;
    vtInit();
  }
}

async function vtInit() {
  const response = await fetch("/api/version_tracking/versions");
  const data = await response.json();
  const versions = data.versions || [];
  if (!versions.length) {
    vtElements.emptyHint.classList.remove("hidden");
    vtElements.collectBtn.disabled = true;
    return;
  }
  vtElements.versionSelect.innerHTML = "";
  versions.forEach((entry) => {
    const option = document.createElement("option");
    option.value = entry.version;
    option.textContent = `${entry.version}（${entry.snapshot_days}天快照）`;
    vtElements.versionSelect.appendChild(option);
  });
  const configured = String(data.trend_days || 30);
  if ([...vtElements.daysSelect.options].some((o) => o.value === configured)) {
    vtElements.daysSelect.value = configured;
  }
  await vtRefreshTrend();
}

function vtSetHint(text) {
  vtElements.hint.textContent = text || "";
}

function vtClearCharts() {
  Object.values(vtState.charts).forEach((chart) => chart.destroy());
  vtState.charts = {};
  vtElements.detailBody.innerHTML = "";
  vtElements.dateSelect.innerHTML = "";
}

function vtMakeChart(canvasId, config) {
  if (vtState.charts[canvasId]) {
    vtState.charts[canvasId].destroy();
  }
  vtState.charts[canvasId] = new Chart(document.getElementById(canvasId), config);
}

function vtLineDatasets(seriesMap) {
  return Object.entries(seriesMap).map(([label, values], index) => ({
    label,
    data: values,
    borderColor: VT_COLORS[index % VT_COLORS.length],
    backgroundColor: VT_COLORS[index % VT_COLORS.length],
    fill: false,
    tension: 0.2,
  }));
}

function vtStackedBarConfig(labels, seriesMap) {
  return {
    type: "bar",
    data: {
      labels,
      datasets: Object.entries(seriesMap).map(([label, values], index) => ({
        label,
        data: values,
        backgroundColor: VT_COLORS[index % VT_COLORS.length],
      })),
    },
    options: {
      responsive: true,
      scales: { x: { stacked: true }, y: { stacked: true } },
    },
  };
}

function vtRenderCharts(trend) {
  vtMakeChart("vtTotalChart", {
    type: "line",
    data: {
      labels: trend.dates,
      datasets: vtLineDatasets({
        总问题数: trend.total_issues,
        已解决: trend.resolved,
        进行中: trend.in_progress,
        待处理: trend.todo,
      }),
    },
    options: { responsive: true },
  });
  vtMakeChart("vtDeptChart", {
    type: "line",
    data: { labels: trend.dates, datasets: vtLineDatasets(trend.department_trends || {}) },
    options: { responsive: true },
  });
  const latestDepts = trend.latest?.department_counts || {};
  vtMakeChart("vtDeptPie", {
    type: "pie",
    data: {
      labels: Object.keys(latestDepts),
      datasets: [
        {
          data: Object.values(latestDepts),
          backgroundColor: Object.keys(latestDepts).map((_, i) => VT_COLORS[i % VT_COLORS.length]),
        },
      ],
    },
    options: { responsive: true },
  });
  vtMakeChart("vtStatusChart", vtStackedBarConfig(trend.dates, trend.status_trends || {}));
  vtMakeChart("vtReqChart", vtStackedBarConfig(trend.dates, trend.requirement_status_trends || {}));
}

async function vtRefreshDetail() {
  const version = vtElements.versionSelect.value;
  const date = vtElements.dateSelect.value;
  vtElements.detailBody.innerHTML = "";
  if (!version || !date) return;
  const response = await fetch(
    `/api/version_tracking/snapshot?version=${encodeURIComponent(version)}&date=${encodeURIComponent(date)}`
  );
  if (!response.ok) return;
  const data = await response.json();
  (data.issues_detail || []).forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><a href="${row.url || "#"}" target="_blank">${row.key || "-"}</a></td>
      <td>${row.summary || "-"}</td>
      <td>${row.status || "-"}</td>
      <td>${row.department || "-"}</td>
      <td>${row.requirement_status || "-"}</td>
      <td>${row.assignee || "-"}</td>
    `;
    vtElements.detailBody.appendChild(tr);
  });
}

async function vtRefreshTrend() {
  const version = vtElements.versionSelect.value;
  if (!version) return;
  const days = vtElements.daysSelect.value;
  const response = await fetch(
    `/api/version_tracking/trend?version=${encodeURIComponent(version)}&days=${encodeURIComponent(days)}`
  );
  if (response.status === 404) {
    vtClearCharts();
    vtElements.lastCollected.textContent = "最近采集：-";
    vtSetHint("该版本暂无快照，请点「采集今日快照」。");
    return;
  }
  if (!response.ok) {
    const error = await response.json();
    vtSetHint(error.error || "趋势加载失败");
    return;
  }
  vtSetHint("");
  const trend = await response.json();
  vtRenderCharts(trend);
  vtElements.lastCollected.textContent = `最近采集：${trend.latest?.collected_at || "-"}`;
  vtElements.dateSelect.innerHTML = "";
  [...trend.dates].reverse().forEach((date) => {
    const option = document.createElement("option");
    option.value = date;
    option.textContent = date;
    vtElements.dateSelect.appendChild(option);
  });
  await vtRefreshDetail();
}

async function vtCollect() {
  const version = vtElements.versionSelect.value;
  if (!version) return;
  const confirmed = window.confirm(`将连接 JIRA 采集「${version}」今日快照，继续？`);
  if (!confirmed) return;
  const previousLabel = vtElements.collectBtn.textContent;
  vtElements.collectBtn.disabled = true;
  vtElements.collectBtn.textContent = "采集中...";
  try {
    const response = await fetch(
      `/api/version_tracking/collect?version=${encodeURIComponent(version)}&confirmed=true`,
      { method: "POST" }
    );
    if (!response.ok) {
      const error = await response.json();
      vtSetHint(error.error || "采集失败");
      return;
    }
    await vtRefreshTrend();
  } finally {
    vtElements.collectBtn.disabled = false;
    vtElements.collectBtn.textContent = previousLabel;
  }
}

vtElements.tabButtons.forEach((btn) => {
  btn.addEventListener("click", () => vtActivateTab(btn.dataset.tab));
});
vtElements.versionSelect.addEventListener("change", vtRefreshTrend);
vtElements.daysSelect.addEventListener("change", vtRefreshTrend);
vtElements.dateSelect.addEventListener("change", vtRefreshDetail);
vtElements.collectBtn.addEventListener("click", vtCollect);

window.addEventListener("load", () => {
  vtActivateTab(window.location.hash === "#trend" ? "trend" : "board");
});
```

- [ ] **Step 2: 手动冒烟**（Flask dev server 若在跑会自动 reload；否则先起服务）

```bash
curl -s http://127.0.0.1:5000/ | grep -c "tab-btn"        # 期望 2
curl -s http://127.0.0.1:5000/static/trend.js | head -1    # 期望是 JS 注释而非 404
curl -s http://127.0.0.1:5000/static/vendor/chart.umd.js | head -c 60
curl -s http://127.0.0.1:5000/api/version_tracking/versions
```

- [ ] **Step 3: Commit**

```bash
git add static/trend.js
git commit -m "feat(ui): trend tab charts, detail table, collect action"
```

---

## Task 12: 配置样例、gitignore、文档 + 全量回归

**Files:**
- Modify: `config/jira_auth.example.yaml`（追加 version_tracking 节）
- Modify: `config/jira_auth.yaml`（本地实配，**不提交**——已被 gitignore）
- Modify: `.gitignore`
- Modify: `README.md`
- Modify: `DEVELOPMENT_LOG.md`

- [ ] **Step 1: `.gitignore` 追加**

```
# 版本趋势快照（本地生成，勿入库）
storage/version_tracking/
```

- [ ] **Step 2: `config/jira_auth.example.yaml` 末尾追加**

```yaml
# 版本趋势追踪（「版本趋势」tab + scripts/collect_version_snapshot.py）
version_tracking:
  target_versions:
    - ZWCAD2026 2.0
  project: ZWCAD
  trend_days: 30
  # Requirement Status 自定义字段 id（数字或 customfield_*）
  requirement_status_field: customfield_10303
  # Task Owner → 部门映射（完整名单参考 D:/Work/Lewis/jira/config/jira_export_config.json 的 classify_rules.mapping）
  department_mapping:
    陈兴: 算法组
    曹辛笛: DB组
```

- [ ] **Step 3: 本地 `config/jira_auth.yaml` 追加同名节**（真实配置：`target_versions` 填 `ZWCAD2026 2.0`；`department_mapping` 从 `D:/Work/Lewis/jira/config/jira_export_config.json` 的 `classify_rules.mapping` **全量**复制，YAML 化为 `姓名: 部门` 行）。该文件已 gitignore，确认 `git status` 中不出现它。

- [ ] **Step 4: README.md 在「缓存汇总」小节后追加**

```markdown
### 版本趋势（Version Trend）

「版本趋势」tab 跟踪指定 fixVersion 的问题总量 / 部门 / 状态 / 需求状态随日期变化（数据来自每日快照，存 `storage/version_tracking/`）。

- 配置：`config/jira_auth.yaml` 的 `version_tracking` 节（见 example 文件）。
- 页面采集：趋势 tab 点「采集今日快照」（连 JIRA，需确认）。
- 定时采集（Windows 计划任务示例，每日 09:30）：

  ```powershell
  schtasks /Create /TN "KanbanVersionSnapshot" /SC DAILY /ST 09:30 ^
    /TR "D:\Work\Lewis\Kanban\.venv\Scripts\python.exe D:\Work\Lewis\Kanban\scripts\collect_version_snapshot.py"
  ```

- 老数据迁移（从 Lewis/jira 的 Excel，一次性）：

  ```powershell
  .\.venv\Scripts\python.exe scripts\migrate_version_tracking_excel.py --input "D:/Work/Lewis/jira/report/version_tracking_*.xlsx"
  ```
```

- [ ] **Step 5: DEVELOPMENT_LOG.md 末尾追加一节**（日期 2026-07-08，标题「版本趋势 tab（合并 Lewis/jira 追踪器）」，5-8 行：动机=两工具合一入口、要点=JSON 快照/status_mapping 归类口径/凭据收敛/双轨过渡，指向 DESIGN.md）

- [ ] **Step 6: 全量回归**

Run: `.venv/Scripts/python.exe -m pytest tests/ -q`
Expected: 全部 PASS（≥ 74 个）

- [ ] **Step 7: Commit**

```bash
git add .gitignore config/jira_auth.example.yaml README.md DEVELOPMENT_LOG.md
git commit -m "docs(vt): config example, migration/schtasks docs, gitignore"
```

（再次确认 `git status` 里没有 `config/jira_auth.yaml` 和 `storage/version_tracking/`。）

---

## Task 13: 产物层验证（主会话执行，不派子 agent）

- [ ] 确认 Flask dev server 运行中（`http://127.0.0.1:5000`，--debug 自动 reload）
- [ ] 迁移真实历史：跑 Task 12 Step 4 里的迁移命令，确认 `storage/version_tracking/` 生成 JSON
- [ ] `curl /api/version_tracking/versions | trend | snapshot` 逐个验证真实数据
- [ ] 浏览器/预览工具打开页面：两个 tab 切换正常、看板 tab 原功能无回归、趋势 tab 图表渲染、明细表下钻、hash 刷新保持
- [ ] 汇报「N commits ready on feature/version-trend-tab，未推送」
