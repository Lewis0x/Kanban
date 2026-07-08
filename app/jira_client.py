from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests


class JiraClientError(Exception):
    pass


@dataclass
class JiraConfig:
    base_url: str
    username: str
    password: str
    verify_ssl: bool = True
    timeout_seconds: int = 30
    jql_filters: list[str] | None = None
    # 仅填写 customfield_xxx；同步 issue 时附加到 fields（不发起 /field 等额外请求）
    task_owner_field: str | None = None
    # 显式代理（如 http://127.0.0.1:7897）。fake-IP DNS 环境下必须强制走代理，
    # 且屏蔽 NO_PROXY 等 env（否则域名被 NO_PROXY 排除后会直连假 IP）
    proxy: str | None = None


class JiraClient:
    def __init__(self, config: JiraConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.session = session or requests.Session()
        self.session.auth = (config.username, config.password)
        self.session.headers.update({"Accept": "application/json"})
        if config.proxy:
            self.session.proxies = {"http": config.proxy, "https": config.proxy}
            self.session.trust_env = False

    def _request(self, method: str, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.config.base_url}{endpoint}"
        try:
            response = self.session.request(
                method=method,
                url=url,
                params=params,
                timeout=self.config.timeout_seconds,
                verify=self.config.verify_ssl,
            )
        except requests.RequestException as error:
            raise JiraClientError(f"Failed to call Jira API: {error}") from error

        if response.status_code in (401, 403):
            raise JiraClientError("Authentication or permission denied by Jira API")
        if response.status_code == 429:
            raise JiraClientError("Jira API rate limit reached")
        if response.status_code >= 500:
            raise JiraClientError("Jira API server error")
        if response.status_code >= 400:
            raise JiraClientError(f"Jira API request failed: {response.status_code} {response.text}")

        return response.json()

    def build_search_jql(self, jql: str | None = None) -> str:
        clauses: list[str] = []
        if self.config.jql_filters:
            clauses.extend(f"({part})" for part in self.config.jql_filters)
        if jql:
            clauses.append(f"({jql})")
        if not clauses:
            raise JiraClientError("At least one JQL clause is required")
        return " AND ".join(clauses)

    def get_issues_by_jql(self, jql: str | None = None) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        start_at = 0
        max_results = 50
        search_jql = self.build_search_jql(jql=jql)
        while True:
            base_fields = (
                "summary,status,priority,assignee,created,updated,resolutiondate,description,issuetype,sprint"
            )
            fields_param = base_fields
            extra = (self.config.task_owner_field or "").strip()
            if extra:
                fields_param = f"{base_fields},{extra}"

            params: dict[str, Any] = {
                "startAt": start_at,
                "maxResults": max_results,
                "expand": "changelog",
                "jql": search_jql,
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
