from pathlib import Path

import pytest

from app.config import load_config, normalize_task_owner_field_id


def test_load_config_reads_password_and_jql_filters(tmp_path: Path):
    file = tmp_path / "jira_auth.yaml"
    file.write_text(
        """
base_url: https://jira.example.com/
username: alice
password: secret
verify_ssl: false
request_timeout_seconds: 15
status_mapping:
    todo:
        - Open
        - 已分配
    in_progress:
        - In Progress
        - 开发中
    review:
        - 审核中
        - In Review
    done:
        - Done
        - 已关闭
role_settings:
    product_manager_roles:
        - humeng
        - 胡梦
    dev_manager_roles:
        - hushengquan
        - 胡圣泉
    developer_roles:
        - xieyi
        - 谢屹
    quality_roles:
        - humeng
        - 胡梦
filter_settings:
    allowed_filter_ids:
        - 1001
        - 1002
    default_filter_id: 1002
jql_filters:
  - project = CAD
  - status not in (Closed)
""".strip(),
        encoding="utf-8",
    )

    cfg = load_config(str(file))
    assert cfg["username"] == "alice"
    assert cfg["password"] == "secret"
    assert cfg["verify_ssl"] is False
    assert cfg["request_timeout_seconds"] == 15
    assert cfg["status_mapping"]["todo"] == ["Open", "已分配"]
    assert cfg["status_mapping"]["in_progress"] == ["In Progress", "开发中"]
    assert cfg["status_mapping"]["review"] == ["审核中", "In Review"]
    assert cfg["status_mapping"]["done"] == ["Done", "已关闭"]
    assert cfg["role_settings"]["product_manager_roles"] == ["humeng", "胡梦"]
    assert cfg["role_settings"]["dev_manager_roles"] == ["hushengquan", "胡圣泉"]
    assert cfg["role_settings"]["developer_roles"] == ["xieyi", "谢屹"]
    assert cfg["role_settings"]["quality_roles"] == ["humeng", "胡梦"]
    assert cfg["filter_settings"]["allowed_filter_ids"] == ["1001", "1002"]
    assert cfg["filter_settings"]["default_filter_id"] == "1002"
    assert cfg["jql_filters"] == ["project = CAD", "status not in (Closed)"]


def test_load_config_requires_password(tmp_path: Path):
    file = tmp_path / "jira_auth.yaml"
    file.write_text(
        """
base_url: https://jira.example.com/
username: alice
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_config(str(file))


def test_load_config_parses_teams(tmp_path: Path):
    file = tmp_path / "jira_auth.yaml"
    file.write_text(
        """
base_url: https://jira.example.com/
username: alice
password: secret
teams:
  - id: algo
    name: 算法组
    owner: 陈兴
    members:
      - 谢屹
      - 张锐岩
      - 陈兴
""".strip(),
        encoding="utf-8",
    )

    cfg = load_config(str(file))
    assert len(cfg["teams"]) == 1
    assert cfg["teams"][0]["id"] == "algo"
    assert cfg["teams"][0]["owner"] == "陈兴"
    assert "谢屹" in cfg["teams"][0]["members"]


def test_load_config_auto_derives_developer_roles_from_teams(tmp_path: Path):
    """When developer_roles is empty, members minus PM/DM/QA are used."""
    file = tmp_path / "jira_auth.yaml"
    file.write_text(
        """
base_url: https://jira.example.com/
username: alice
password: secret
role_settings:
  product_manager_roles:
    - 产品A
  dev_manager_roles:
    - 陈兴
  quality_roles:
    - 测试A
teams:
  - id: algo
    name: 算法组
    owner: 陈兴
    members:
      - 谢屹
      - 张锐岩
      - 陈兴
""".strip(),
        encoding="utf-8",
    )

    cfg = load_config(str(file))
    dev_roles = cfg["role_settings"]["developer_roles"]
    assert "谢屹" in dev_roles
    assert "张锐岩" in dev_roles
    # DM (陈兴) should be excluded from auto-derived developer_roles
    assert "陈兴" not in dev_roles


def test_load_config_explicit_developer_roles_not_overridden(tmp_path: Path):
    """When developer_roles is explicitly set, teams.members should not overwrite it."""
    file = tmp_path / "jira_auth.yaml"
    file.write_text(
        """
base_url: https://jira.example.com/
username: alice
password: secret
role_settings:
  developer_roles:
    - 开发X
teams:
  - id: algo
    name: 算法组
    owner: 陈兴
    members:
      - 谢屹
      - 张锐岩
""".strip(),
        encoding="utf-8",
    )

    cfg = load_config(str(file))
    assert cfg["role_settings"]["developer_roles"] == ["开发X"]


def test_normalize_task_owner_field_id_numeric_and_explicit():
    assert normalize_task_owner_field_id("12345") == "customfield_12345"
    assert normalize_task_owner_field_id("customfield_12345") == "customfield_12345"


def test_normalize_task_owner_field_id_empty_and_auto():
    assert normalize_task_owner_field_id(None) is None
    assert normalize_task_owner_field_id("") is None
    assert normalize_task_owner_field_id("auto") is None


def test_load_config_normalizes_task_owner_field(tmp_path: Path):
    file = tmp_path / "jira_auth.yaml"
    file.write_text(
        """
base_url: https://jira.example.com/
username: u
password: p
task_owner_field: "12345"
jql_filters:
  - project = X
""".strip(),
        encoding="utf-8",
    )
    cfg = load_config(str(file))
    assert cfg["task_owner_field"] == "customfield_12345"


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
    assert vt["uncovered_requirement_statuses"] == ["UNCOVERED", "未设置"]
    assert vt["milestones"] == {}


def test_load_config_parses_uncovered_statuses_and_milestones(tmp_path):
    config_file = tmp_path / "auth.yaml"
    config_file.write_text(
        VT_BASE_YAML
        + """
version_tracking:
  uncovered_requirement_statuses: [" UNCOVERED ", "", "未设置", "NOK"]
  milestones:
    "ZWCAD2026 2.0":
      - {name: RC, date: 2026-08-15}
      - {name: GA, date: 2026-09-01}
""",
        encoding="utf-8",
    )
    cfg = load_config(str(config_file))
    vt = cfg["version_tracking"]
    assert vt["uncovered_requirement_statuses"] == ["UNCOVERED", "未设置", "NOK"]
    assert vt["milestones"] == {
        "ZWCAD2026 2.0": [
            {"name": "RC", "date": "2026-08-15"},
            {"name": "GA", "date": "2026-09-01"},
        ]
    }


def test_load_config_milestones_drop_invalid_entries(tmp_path):
    config_file = tmp_path / "auth.yaml"
    config_file.write_text(
        VT_BASE_YAML
        + """
version_tracking:
  milestones:
    "ZWCAD2026 2.0":
      - {name: RC, date: "2026-13-40"}
      - {name: "", date: 2026-08-15}
      - {date: 2026-08-15}
      - {name: GA, date: not-a-date}
      - not-a-dict
    "EMPTY_VERSION": []
""",
        encoding="utf-8",
    )
    cfg = load_config(str(config_file))
    vt = cfg["version_tracking"]
    assert vt["milestones"] == {}


def test_load_config_parses_proxy(tmp_path):
    config_file = tmp_path / "auth.yaml"
    config_file.write_text(VT_BASE_YAML + "proxy: http://127.0.0.1:7897\n", encoding="utf-8")
    assert load_config(str(config_file))["proxy"] == "http://127.0.0.1:7897"


def test_load_config_proxy_default_none(tmp_path):
    config_file = tmp_path / "auth.yaml"
    config_file.write_text(VT_BASE_YAML, encoding="utf-8")
    assert load_config(str(config_file))["proxy"] is None
