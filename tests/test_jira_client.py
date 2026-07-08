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


def test_explicit_proxy_pins_session_and_disables_env():
    config = JiraConfig(
        base_url="https://jira.local", username="u", password="p",
        proxy="http://127.0.0.1:7897",
    )
    import requests

    client = JiraClient(config)
    assert isinstance(client.session, requests.Session)
    assert client.session.proxies == {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"}
    assert client.session.trust_env is False  # 显式代理时不受 NO_PROXY 等 env 干扰


def test_no_proxy_keeps_default_session_behavior():
    config = JiraConfig(base_url="https://jira.local", username="u", password="p")
    client = JiraClient(config)
    assert client.session.proxies == {}
    assert client.session.trust_env is True
