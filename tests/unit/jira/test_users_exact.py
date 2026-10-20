"""Tests for D20b: exact user resolution, dict assignee on create."""

from unittest.mock import MagicMock

import pytest

from mcp_atlassian.jira import JiraFetcher


def _user(name: str, display: str, account_id: str = "") -> dict:
    return {
        "name": name,
        "key": name,
        "displayName": display,
        "emailAddress": f"{name}@example.com",
        "accountId": account_id or name,
    }


def _dc_config(jira_fetcher: JiraFetcher) -> None:
    """Replace config with a MagicMock that reports is_cloud=False."""
    jira_fetcher.config = MagicMock()
    jira_fetcher.config.is_cloud = False
    jira_fetcher.config.url = "https://jira.example.com"


def test_permission_lookup_requires_exact_match(jira_fetcher: JiraFetcher):
    """Two candidates, neither an exact match → ValueError listing usernames."""
    _dc_config(jira_fetcher)
    # Neither user matches "alice" exactly (both partial matches)
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "users": [_user("alice_b", "Alice Baker"), _user("alice_c", "Alice Cook")]
    }
    jira_fetcher.jira._session.get.return_value = resp

    with pytest.raises(ValueError, match="alice_b|alice_c"):
        jira_fetcher._lookup_user_by_permissions("alice")


def test_permission_lookup_single_exact_ok(jira_fetcher: JiraFetcher):
    """Single exact match (by name) succeeds."""
    _dc_config(jira_fetcher)
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"users": [_user("alice", "Alice")]}
    jira_fetcher.jira._session.get.return_value = resp

    result = jira_fetcher._lookup_user_by_permissions("alice")
    assert result == "alice"


def test_direct_lookup_raises_limit_ten(jira_fetcher: JiraFetcher):
    """_lookup_user_directly uses limit=10 to find exact match among candidates."""
    _dc_config(jira_fetcher)
    candidates = [_user(f"user{i}", f"User {i}") for i in range(8)]
    candidates.append(_user("jdoe", "Jane Doe"))  # exact match

    jira_fetcher.jira.user_find_by_user_string.return_value = candidates

    result = jira_fetcher._lookup_user_directly("jdoe")
    assert result == "jdoe"

    # Verify limit=10 was passed
    call_kwargs = jira_fetcher.jira.user_find_by_user_string.call_args[1]
    assert call_kwargs.get("limit", 0) >= 10


@pytest.mark.anyio
async def test_create_issue_assignee_dict_string(monkeypatch, jira_fetcher):
    """Assignee as JSON object string bypasses lookup and sends the dict directly."""
    from unittest.mock import AsyncMock

    from fastmcp import Client

    from mcp_atlassian.servers.jira import jira_mcp

    status_cat = {"id": 4, "key": "new", "colorName": "blue-gray", "name": "To Do"}
    jira_fetcher.jira.create_issue.return_value = {
        "id": "1", "key": "TEST-1", "self": "x",
    }
    jira_fetcher.jira.get_issue.return_value = {
        "id": "1", "key": "TEST-1",
        "fields": {
            "summary": "Test",
            "status": {"id": "1", "name": "Open", "statusCategory": status_cat},
            "issuetype": {"name": "Task"},
            "comment": {"comments": []},
        },
    }
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=jira_fetcher),
    )

    async with Client(jira_mcp) as client:
        await client.call_tool(
            "create_issue",
            {
                "project_key": "TEST",
                "summary": "Test",
                "issue_type": "Task",
                "assignee": '{"name": "jdoe"}',
            },
        )

    # The assignee should be passed as a dict, not looked up
    create_call = jira_fetcher.jira.create_issue.call_args
    fields_arg = create_call[1].get("fields", {})
    assert fields_arg.get("assignee") == {"name": "jdoe"}, (
        f"Expected assignee dict; got {fields_arg.get('assignee')}"
    )
    # No user lookup should have been made
    jira_fetcher.jira.user_find_by_user_string.assert_not_called()

    # D20b fix 2: post-create assignment must be called with the dict identifier
    # (DC may ignore the assignee on create; assign_issue is the safety net)
    # jira.assign_issue should have been called with "jdoe" (from {"name":"jdoe"})
    jira_fetcher.jira.assign_issue.assert_called_once()
    assign_args = jira_fetcher.jira.assign_issue.call_args
    assert assign_args[0][0] == "TEST-1"  # issue_key
    assert assign_args[0][1] in ("jdoe", {"name": "jdoe"})  # identifier


def test_direct_lookup_multiple_exact_raises(jira_fetcher: JiraFetcher):
    """D20b fix 1: multiple exact matches in _lookup_user_directly → ValueError."""
    _dc_config(jira_fetcher)
    # Both users have the same displayName → ambiguous
    jira_fetcher.jira.user_find_by_user_string.return_value = [
        _user("alice1", "alice", "acc-1"),
        _user("alice2", "alice", "acc-2"),
    ]

    with pytest.raises(ValueError, match="alice1|alice2|Ambiguous"):
        jira_fetcher._lookup_user_directly("alice")
