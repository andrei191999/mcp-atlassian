"""Compact payload helpers for D17: components and projects."""

from typing import Any


def compact_components(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a slim view of a component list.

    Keeps: id, name, description (when non-empty), archived (when True only).
    Drops: lead, assignee, self, project, projectId, deleted, assigneeType, etc.
    """
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        compact: dict[str, Any] = {
            "id": item.get("id", ""),
            "name": item.get("name", ""),
        }
        description = item.get("description") or ""
        if description:
            compact["description"] = description
        if item.get("archived"):
            compact["archived"] = True
        result.append(compact)
    return result


def compact_projects(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a slim view of a project list.

    Keeps: key, name, id (when present), category (when present).
    Drops: description, avatar_url, projectTypeKey, etc.
    """
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        compact: dict[str, Any] = {
            "key": item.get("key", ""),
            "name": item.get("name", ""),
        }
        if "id" in item:
            compact["id"] = item["id"]
        category = item.get("category") or item.get("projectCategory")
        if category:
            compact["category"] = category
        result.append(compact)
    return result
