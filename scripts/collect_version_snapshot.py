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
            proxy=cfg.get("proxy"),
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
