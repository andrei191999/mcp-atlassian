"""Tests for mcp_atlassian.utils.compact (D17)."""

from mcp_atlassian.utils.compact import compact_components, compact_projects


class TestCompactComponents:
    def test_keeps_only_allowed_keys(self):
        item = {
            "id": "1",
            "name": "Backend",
            "description": "Backend component",
            "lead": {"name": "Alice"},
            "assigneeType": "PROJECT_DEFAULT",
            "self": "https://jira.example.com/...",
            "project": "BTX",
            "projectId": "10001",
            "archived": False,
            "deleted": False,
        }
        result = compact_components([item])
        expected = [{"id": "1", "name": "Backend", "description": "Backend component"}]
        assert result == expected

    def test_drops_empty_description(self):
        item = {"id": "2", "name": "Frontend", "description": ""}
        result = compact_components([item])
        assert "description" not in result[0]

    def test_drops_null_description(self):
        item = {"id": "3", "name": "API", "description": None}
        result = compact_components([item])
        assert "description" not in result[0]

    def test_keeps_archived_true_only(self):
        item_archived = {"id": "4", "name": "Old", "archived": True}
        item_not_archived = {"id": "5", "name": "New", "archived": False}
        r = compact_components([item_archived, item_not_archived])
        assert r[0].get("archived") is True
        assert "archived" not in r[1]

    def test_unknown_keys_ignored(self):
        item = {"id": "6", "name": "X", "realAssigneeType": "foo",
                "isAssigneeTypeValid": True}
        result = compact_components([item])
        assert set(result[0].keys()) == {"id", "name"}

    def test_non_dict_items_skipped(self):
        result = compact_components([None, "str", {"id": "7", "name": "Y"}])  # type: ignore[list-item]
        assert len(result) == 1
        assert result[0]["id"] == "7"


class TestCompactProjects:
    def test_keeps_key_name_id_category(self):
        item = {
            "key": "BTX",
            "name": "BTX Project",
            "id": "10001",
            "category": "Internal",
            "description": "Long description",
            "avatar_url": "https://...",
            "projectTypeKey": "software",
        }
        result = compact_projects([item])
        expected = [
            {"key": "BTX", "name": "BTX Project", "id": "10001", "category": "Internal"}
        ]
        assert result == expected

    def test_drops_description_and_avatar(self):
        item = {"key": "A", "name": "Alpha", "description": "desc", "avatar_url": "url"}
        result = compact_projects([item])
        assert "description" not in result[0]
        assert "avatar_url" not in result[0]

    def test_omits_id_when_absent(self):
        item = {"key": "B", "name": "Beta"}
        result = compact_projects([item])
        assert "id" not in result[0]

    def test_omits_category_when_absent(self):
        item = {"key": "C", "name": "Gamma", "id": "2"}
        result = compact_projects([item])
        assert "category" not in result[0]

    def test_unknown_keys_ignored(self):
        item = {"key": "D", "name": "Delta", "expand": "something"}
        result = compact_projects([item])
        assert set(result[0].keys()) == {"key", "name"}
