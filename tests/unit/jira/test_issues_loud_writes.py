"""Tests for D20a: create/update report ignored fields, status key rejected."""

from unittest.mock import MagicMock

import pytest

from mcp_atlassian.jira import JiraFetcher


@pytest.fixture
def fetcher(jira_fetcher: JiraFetcher) -> JiraFetcher:
    """JiraFetcher with field map returning one known field."""
    jira_fetcher._generate_field_map = MagicMock(return_value={"summary": "summary"})
    jira_fetcher.get_field_by_id = MagicMock(return_value=None)
    return jira_fetcher


def _make_issue(key: str = "TEST-1") -> MagicMock:
    mock = MagicMock()
    mock.key = key
    mock.to_simplified_dict.return_value = {"key": key, "summary": "test"}
    return mock


def test_create_reports_unknown_additional_field(fetcher):
    """An unrecognized additional field appears in the returned ignored_fields."""
    fetcher.jira.create_issue.return_value = {"key": "TEST-1", "id": "1", "self": "x"}
    fetcher.jira.get_issue.return_value = {
        "id": "1",
        "key": "TEST-1",
        "fields": {
            "summary": "Test",
            "status": {"id": "1", "name": "Open",
                       "statusCategory": {"id": 4, "key": "new",
                                         "colorName": "blue-gray", "name": "To Do"}},
            "issuetype": {"name": "Task"},
            "comment": {"comments": []},
        },
    }

    issue = fetcher.create_issue(
        project_key="TEST",
        summary="Test",
        issue_type="Task",
        customfield_99999="x",
    )

    ignored = issue.custom_fields.get("ignored_fields", [])
    field_names = [f["field"] for f in ignored]
    assert "customfield_99999" in field_names, (
        f"Expected customfield_99999 in ignored_fields; got {ignored}"
    )


def test_create_reports_unformattable_value(fetcher):
    """A known field whose value cannot be formatted goes to ignored_fields."""
    fetcher.jira.create_issue.return_value = {
        "key": "TEST-1", "id": "1", "self": "x",
    }
    fetcher.jira.get_issue.return_value = {
        "id": "1", "key": "TEST-1",
        "fields": {
            "summary": "Test",
            "status": {"id": "1", "name": "Open",
                       "statusCategory": {"id": 4, "key": "new",
                                         "colorName": "blue-gray", "name": "To Do"}},
            "issuetype": {"name": "Task"},
            "comment": {"comments": []},
        },
    }
    # "priority" is known (in map) but _format_field_value_for_write returns None
    # to simulate an unformattable value → should go to ignored_fields.
    fetcher._generate_field_map = MagicMock(
        return_value={"priority": "priority"}
    )
    fetcher.get_field_by_id = MagicMock(
        return_value={"id": "priority", "name": "priority",
                      "schema": {"type": "option"}}
    )
    fetcher._format_field_value_for_write = MagicMock(return_value=None)

    issue = fetcher.create_issue(
        project_key="TEST",
        summary="Test",
        issue_type="Task",
        priority="invalid_priority_format",
    )

    ignored = issue.custom_fields.get("ignored_fields", [])
    field_names = [f["field"] for f in ignored]
    assert "priority" in field_names, (
        f"Expected priority in ignored_fields for unformattable value; got {ignored}"
    )


def test_create_reports_unresolved_assignee(fetcher):
    """When assignee lookup fails, issue is created; ignored_fields names assignee."""
    fetcher.jira.create_issue.return_value = {"key": "TEST-1", "id": "1", "self": "x"}
    fetcher.jira.get_issue.return_value = {
        "id": "1",
        "key": "TEST-1",
        "fields": {
            "summary": "Test",
            "status": {"id": "1", "name": "Open",
                       "statusCategory": {"id": 4, "key": "new",
                                         "colorName": "blue-gray", "name": "To Do"}},
            "issuetype": {"name": "Task"},
            "comment": {"comments": []},
        },
    }
    fetcher._get_account_id = MagicMock(side_effect=ValueError("user not found"))

    issue = fetcher.create_issue(
        project_key="TEST",
        summary="Test",
        issue_type="Task",
        assignee="nobody",
    )

    # Issue must still be created (no exception)
    assert issue.key == "TEST-1"
    ignored = issue.custom_fields.get("ignored_fields", [])
    assert any(f["field"] == "assignee" for f in ignored), (
        f"Expected assignee in ignored_fields; got {ignored}"
    )


@pytest.mark.anyio
async def test_update_rejects_status_key_async(monkeypatch, jira_fetcher):
    """Async version: status key in additional_fields raises ToolError."""
    from unittest.mock import AsyncMock

    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    from mcp_atlassian.servers.jira import jira_mcp

    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=jira_fetcher),
    )

    with pytest.raises(ToolError, match="transition"):
        async with Client(jira_mcp) as client:
            await client.call_tool(
                "update_issue",
                {
                    "issue_key": "TEST-1",
                    "fields": "{}",
                    "additional_fields": '{"status": "Done"}',
                },
            )


@pytest.mark.anyio
async def test_update_default_return_fields_small(monkeypatch, jira_fetcher):
    """update_issue default return_fields is 'key,summary,status,assignee'."""
    from unittest.mock import AsyncMock

    from fastmcp import Client

    from mcp_atlassian.servers.jira import jira_mcp

    mock_issue = MagicMock()
    mock_issue.to_simplified_dict.return_value = {
        "key": "TEST-1",
        "summary": "Test",
        "status": {"name": "Open"},
        "ignored_fields": [],
    }
    mock_issue.custom_fields = {"ignored_fields": []}
    jira_fetcher.update_issue = MagicMock(return_value=mock_issue)

    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=jira_fetcher),
    )

    async with Client(jira_mcp) as client:
        await client.call_tool(
            "update_issue",
            {"issue_key": "TEST-1", "fields": '{"summary": "Updated"}'},
        )

    call_args = jira_fetcher.update_issue.call_args
    return_fields_arg = call_args[1].get("return_fields")
    _expected = ["key", "summary", "status", "assignee"]
    assert return_fields_arg == _expected, (
        f"Expected default return_fields {_expected}; got {return_fields_arg}"
    )


@pytest.mark.anyio
async def test_update_reports_ignored_fields(monkeypatch, jira_fetcher):
    """update_issue response always includes ignored_fields (empty list here)."""
    import json
    from unittest.mock import AsyncMock

    from fastmcp import Client

    from mcp_atlassian.servers.jira import jira_mcp

    mock_issue = MagicMock()
    mock_issue.to_simplified_dict.return_value = {
        "key": "TEST-1",
        "summary": "Updated",
        "status": {"name": "Open"},
    }
    mock_issue.custom_fields = {"ignored_fields": []}
    jira_fetcher.update_issue = MagicMock(return_value=mock_issue)

    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=jira_fetcher),
    )

    async with Client(jira_mcp) as client:
        result = await client.call_tool(
            "update_issue",
            {"issue_key": "TEST-1", "fields": '{"summary": "Updated"}'},
        )

    data = json.loads(result.content[0].text)
    assert "ignored_fields" in data, "ignored_fields must always be in update response"
    assert isinstance(data["ignored_fields"], list)
