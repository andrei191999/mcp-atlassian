"""Tests for D16: server-level strict read tool behavior."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_atlassian.jira import JiraFetcher
from mcp_atlassian.servers.jira import jira_mcp


def _make_fetcher(**overrides) -> MagicMock:
    """Minimal JiraFetcher mock for tool-level tests."""
    mock = MagicMock(spec=JiraFetcher)
    mock.config = MagicMock()
    mock.config.read_only = False
    mock.config.url = "https://test.atlassian.net"
    mock.config.projects_filter = None
    mock.config.is_cloud = False
    mock.get_project_components.return_value = []
    for k, v in overrides.items():
        setattr(mock, k, v)
    return mock


@pytest.mark.anyio
async def test_read_tool_failure_is_error(monkeypatch):
    """A read tool whose fetcher raises gives ToolError with the real reason."""
    import requests

    fetcher = _make_fetcher(
        get_project_components=MagicMock(
            side_effect=requests.HTTPError("No project could be found")
        )
    )
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    with pytest.raises(ToolError) as exc:
        async with Client(jira_mcp) as client:
            await client.call_tool("get_project_components", {"project_key": "NOPE"})

    assert "No project could be found" in str(exc.value) or "Error" in str(exc.value)


@pytest.mark.anyio
async def test_read_tool_empty_success_not_error(monkeypatch):
    """A read tool returning [] is isError=false (empty ≠ failure)."""
    fetcher = _make_fetcher(get_project_components=MagicMock(return_value=[]))
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    async with Client(jira_mcp) as client:
        result = await client.call_tool(
            "get_project_components", {"project_key": "BTX"}
        )
    # No ToolError means isError=false — the client would have raised otherwise
    assert result.content is not None


@pytest.mark.anyio
async def test_write_tool_keeps_soft_fallback(monkeypatch):
    """Write tools run outside strict_reads: internal fallbacks still work."""
    import requests

    fetcher = _make_fetcher()
    fetcher.get_project_issue_types = MagicMock(
        side_effect=requests.HTTPError("issue types unavailable")
    )
    mock_issue = MagicMock()
    mock_issue.to_simplified_dict.return_value = {
        "key": "TEST-1",
        "summary": "Test",
        "status": {"name": "Open"},
        "ignored_fields": [],
    }
    fetcher.create_issue = MagicMock(return_value=mock_issue)

    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    # Should not raise; the write path's internal get_project_issue_types fallback is
    # soft (raise_if_strict is a no-op for write tools).
    async with Client(jira_mcp) as client:
        result = await client.call_tool(
            "create_issue",
            {"project_key": "TEST", "summary": "Test", "issue_type": "Task"},
        )
    assert result.content is not None


@pytest.mark.anyio
async def test_get_issue_include_errors(monkeypatch):
    """A failing include gives the issue back plus include_errors.<name>."""
    import requests

    from mcp_atlassian.models.jira import JiraIssue, JiraStatus, JiraStatusCategory

    issue = JiraIssue(
        id="1",
        key="TEST-1",
        summary="Test",
        status=JiraStatus(
            id="1",
            name="Open",
            category=JiraStatusCategory(
                id=1, key="new", name="To Do", color_name="blue-gray"
            ),
        ),
    )
    fetcher = _make_fetcher(
        get_issue=MagicMock(return_value=issue),
        get_remote_issue_links=MagicMock(return_value=[]),
        get_available_transitions=MagicMock(
            side_effect=requests.HTTPError("transitions call failed")
        ),
        get_issue_watchers=MagicMock(return_value={}),
        get_worklogs=MagicMock(return_value=[]),
    )
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    # Should NOT raise; the issue is returned even if includes fail
    async with Client(jira_mcp) as client:
        result = await client.call_tool(
            "get_issue",
            {"issue_key": "TEST-1", "include": "transitions"},
        )

    data = json.loads(result.content[0].text)
    assert "include_errors" in data, "include_errors key must be present"
    assert "transitions" in data["include_errors"], (
        "include_errors.transitions should record the failure reason"
    )
