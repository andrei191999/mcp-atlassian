"""Tests for D16: server-level strict read tool behavior."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
import requests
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


# ---------------------------------------------------------------------------
# Real mixin-path tests (D16 review gaps 1 and 2)
# ---------------------------------------------------------------------------


@pytest.fixture
def real_jira_fetcher():
    """JiraFetcher with a mocked jira client — real mixin code runs."""
    from unittest.mock import patch

    from mcp_atlassian.jira import JiraFetcher
    from mcp_atlassian.jira.config import JiraConfig

    config = JiraConfig(
        url="https://test.atlassian.net",
        auth_type="basic",
        username="test_user",
        api_token="test_token",
    )
    mock_jira = MagicMock()
    with patch("atlassian.Jira") as _cls:
        _cls.return_value = mock_jira
        fetcher = JiraFetcher(config=config)
        fetcher.jira = mock_jira
        yield fetcher


@pytest.mark.anyio
async def test_read_tool_real_mixin_backend_failure_is_error(
    real_jira_fetcher: JiraFetcher, monkeypatch
):
    """Gap-2 (revised): backend jira API failure propagates via real mixin as ToolError.

    jira_mcp is an ErrorPreservingFastMCP — the strict_reads wrapper is applied
    when tools are registered on it. Tools are dispatched on jira_mcp both directly
    and when jira_mcp is mounted on main_mcp (namespace='jira'), so Client(jira_mcp)
    exercises the exact same code path as the production stack.
    """
    from mcp_atlassian.servers.error_handling import ErrorPreservingFastMCP

    assert isinstance(jira_mcp, ErrorPreservingFastMCP), (
        "jira_mcp must be ErrorPreservingFastMCP so the strict_reads wrapper applies"
    )
    _expected_reason = "No project could be found with key 'NOPE'"
    real_jira_fetcher.jira.get_project_components = MagicMock(
        side_effect=requests.HTTPError(_expected_reason)
    )
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=real_jira_fetcher),
    )

    with pytest.raises(ToolError) as exc:
        async with Client(jira_mcp) as client:
            await client.call_tool("get_project_components", {"project_key": "NOPE"})

    assert _expected_reason in str(exc.value), (
        f"Expected exact backend reason in ToolError; got: {exc.value}"
    )


@pytest.mark.anyio
async def test_write_tool_real_mixin_soft_fallback(
    real_jira_fetcher: JiraFetcher, monkeypatch
):
    """Gap-1: write tool does NOT run in strict_reads; raise_if_strict is a no-op.

    Using 'Epic' triggers _find_epic_issue_type_id → get_project_issue_types →
    HTTPError → raise_if_strict. Spy confirms _STRICT_READS is False at that site.
    """
    from mcp_atlassian.utils.strict import _STRICT_READS
    from mcp_atlassian.utils.strict import raise_if_strict as _orig_rifs

    strict_values: list[bool] = []

    def _spy_raise_if_strict(exc: BaseException) -> None:
        strict_values.append(_STRICT_READS.get())
        _orig_rifs(exc)

    monkeypatch.setattr(
        "mcp_atlassian.jira.projects.raise_if_strict", _spy_raise_if_strict
    )

    # Backend get_project_issue_types call raises
    real_jira_fetcher.jira.issue_createmeta_issuetypes = MagicMock(
        side_effect=requests.HTTPError("boom")
    )
    # Actual create_issue API call succeeds
    real_jira_fetcher.jira.create_issue = MagicMock(
        return_value={"id": "1", "key": "TEST-1", "self": "https://jira.example.com/1"}
    )
    # Re-fetch after create (issues.py calls self.jira.get_issue, not self.get_issue)
    status_cat = {
        "id": 4,
        "key": "indeterminate",
        "colorName": "yellow",
        "name": "In Progress",
    }
    real_jira_fetcher.jira.get_issue = MagicMock(
        return_value={
            "id": "1",
            "key": "TEST-1",
            "fields": {
                "summary": "Epic test",
                "status": {"id": "1", "name": "Open", "statusCategory": status_cat},
                "issuetype": {"name": "Epic"},
                "comment": {"comments": []},
            },
        }
    )

    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=real_jira_fetcher),
    )

    async with Client(jira_mcp) as client:
        result = await client.call_tool(
            "create_issue",
            {"project_key": "TEST", "summary": "Epic test", "issue_type": "Epic"},
        )

    # Write tool must NOT raise despite the internal get_project_issue_types failure
    assert result.content is not None
    # The real code path must have been reached (not a mock bypass)
    real_jira_fetcher.jira.issue_createmeta_issuetypes.assert_called()
    # Confirm strict flag was False when raise_if_strict was called from the write path
    assert strict_values, "raise_if_strict must be called from the write tool path"
    assert all(v is False for v in strict_values), (
        f"Write tool ran with strict_reads=True at some point: {strict_values}"
    )
