"""Tests for D17: compact components and projects server tools."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastmcp import Client

from mcp_atlassian.jira import JiraFetcher
from mcp_atlassian.servers.jira import jira_mcp

_FULL_COMPONENT = {
    "id": "1",
    "name": "Backend",
    "description": "Backend services",
    "lead": {"name": "alice"},
    "assigneeType": "PROJECT_DEFAULT",
    "self": "https://jira.example.com/rest/api/2/component/1",
    "project": "BTX",
    "projectId": "10001",
    "archived": False,
    "deleted": False,
}

_FULL_PROJECT = {
    "key": "BTX",
    "name": "BTX Project",
    "id": "10001",
    "description": "Long project description here",
    "avatar_url": "https://jira.example.com/secure/projectavatar",
    "projectTypeKey": "software",
}


def _make_fetcher(**overrides) -> MagicMock:
    mock = MagicMock(spec=JiraFetcher)
    mock.config = MagicMock()
    mock.config.read_only = False
    mock.config.url = "https://test.atlassian.net"
    mock.config.projects_filter = None
    for k, v in overrides.items():
        setattr(mock, k, v)
    return mock


@pytest.mark.anyio
async def test_get_project_components_default_compact(monkeypatch):
    """Default: compact shape — no lead, no self."""
    fetcher = _make_fetcher(
        get_project_components=MagicMock(return_value=[_FULL_COMPONENT])
    )
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    async with Client(jira_mcp) as client:
        result = await client.call_tool(
            "get_project_components", {"project_key": "BTX"}
        )

    data = json.loads(result.content[0].text)
    assert isinstance(data, list)
    assert len(data) == 1
    item = data[0]
    assert "lead" not in item
    assert "self" not in item
    assert item["id"] == "1"
    assert item["name"] == "Backend"
    assert item["description"] == "Backend services"
    assert "archived" not in item  # False → omitted


@pytest.mark.anyio
async def test_get_project_components_verbose_raw(monkeypatch):
    """verbose=True: full Jira object is returned."""
    fetcher = _make_fetcher(
        get_project_components=MagicMock(return_value=[_FULL_COMPONENT])
    )
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    async with Client(jira_mcp) as client:
        result = await client.call_tool(
            "get_project_components", {"project_key": "BTX", "verbose": True}
        )

    data = json.loads(result.content[0].text)
    assert "lead" in data[0]
    assert "self" in data[0]


@pytest.mark.anyio
async def test_get_all_projects_default_compact(monkeypatch):
    """Default: compact shape — no description, no avatar_url."""
    fetcher = _make_fetcher(
        get_all_projects=MagicMock(return_value=[_FULL_PROJECT])
    )
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    async with Client(jira_mcp) as client:
        result = await client.call_tool("get_all_projects", {})

    data = json.loads(result.content[0].text)
    assert isinstance(data, list)
    assert len(data) == 1
    item = data[0]
    assert "description" not in item
    assert "avatar_url" not in item
    assert item["key"] == "BTX"
    assert item["name"] == "BTX Project"
    assert item["id"] == "10001"


@pytest.mark.anyio
async def test_get_all_projects_verbose_raw(monkeypatch):
    """verbose=True: full project object returned."""
    fetcher = _make_fetcher(
        get_all_projects=MagicMock(return_value=[_FULL_PROJECT])
    )
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    async with Client(jira_mcp) as client:
        result = await client.call_tool("get_all_projects", {"verbose": True})

    data = json.loads(result.content[0].text)
    assert "description" in data[0]
    assert "avatar_url" in data[0]
