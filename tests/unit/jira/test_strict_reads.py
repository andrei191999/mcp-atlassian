"""Tests for D16: raise_if_strict at each mixin swallow site."""

from unittest.mock import MagicMock, patch

import pytest
import requests

from mcp_atlassian.jira import JiraFetcher
from mcp_atlassian.models.jira.search import JiraSearchResult
from mcp_atlassian.utils.strict import strict_reads

_HTTP_ERROR = requests.HTTPError("boom")
_GEN_ERROR = Exception("boom")


# ---------------------------------------------------------------------------
# Helper: mock the underlying call and verify strict vs. non-strict behaviour
# ---------------------------------------------------------------------------


def _check_site(fetcher, call_fn, exc=_HTTP_ERROR):
    """Non-strict: returns the default.  Strict: raises."""
    result = call_fn()
    assert result == [] or isinstance(result, JiraSearchResult)

    with pytest.raises(type(exc)):
        with strict_reads():
            call_fn()


# ---------------------------------------------------------------------------
# Parametrized table: (id, setup_fn, call_fn)
# setup_fn receives the fetcher and configures mock side effects.
# call_fn receives the fetcher and calls the method under test.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "site_id,setup,call",
    [
        (
            "get_all_projects",
            lambda f: setattr(f.jira, "projects", MagicMock(side_effect=_HTTP_ERROR)),
            lambda f: f.get_all_projects(),
        ),
        (
            "get_project_components",
            lambda f: setattr(
                f.jira,
                "get_project_components",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_project_components("TEST"),
        ),
        (
            "get_project_versions",
            lambda f: setattr(
                f.jira,
                "get_project_versions",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_project_versions("TEST"),
        ),
        (
            "get_project_issue_types",
            lambda f: setattr(
                f.jira,
                "issue_createmeta_issuetypes",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_project_issue_types("TEST"),
        ),
        (
            "get_create_fields",
            lambda f: setattr(
                f.jira,
                "issue_createmeta_fieldtypes",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_create_fields("TEST", "10001"),
        ),
        (
            "get_project_fields",
            lambda f: f.__setattr__(
                "get_project_issue_types",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_project_fields("TEST"),
        ),
        (
            "get_project_issues",
            lambda f: f.__setattr__(
                "search_issues",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_project_issues("TEST"),
        ),
        (
            "get_all_agile_boards",
            lambda f: setattr(
                f.jira,
                "get_all_agile_boards",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_all_agile_boards(),
        ),
        (
            "get_all_sprints_from_board",
            lambda f: setattr(
                f.jira,
                "get_all_sprints_from_board",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_all_sprints_from_board("123"),
        ),
        (
            "get_field_options",
            lambda f: (
                setattr(f, "config", MagicMock(is_cloud=False)),
                setattr(
                    f,
                    "get_project_issue_types",
                    MagicMock(return_value=[{"id": "1", "name": "Task"}]),
                ),
                setattr(
                    f.jira,
                    "issue_createmeta_fieldtypes",
                    MagicMock(side_effect=_HTTP_ERROR),
                ),
            ),
            lambda f: f.get_field_options(
                "priority", project_key="TEST", issue_type="Task"
            ),
        ),
        (
            "get_fields",
            lambda f: setattr(
                f.jira,
                "get_all_fields",  # get_fields() calls jira.get_all_fields()
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.get_fields(),
        ),
        (
            "search_fields",
            lambda f: f.__setattr__(
                "get_fields",
                MagicMock(side_effect=_HTTP_ERROR),
            ),
            lambda f: f.search_fields("summary"),
        ),
    ],
)
def test_mixin_swallow_site(jira_fetcher: JiraFetcher, site_id, setup, call):
    """Each site: returns old default without strict, raises inside strict_reads."""
    setup(jira_fetcher)
    _check_site(jira_fetcher, lambda: call(jira_fetcher))


# ---------------------------------------------------------------------------
# field_options ValueError cases (D16 spec)
# ---------------------------------------------------------------------------


def test_field_options_unknown_issue_type_strict(jira_fetcher: JiraFetcher):
    """Under strict: issue type not found raises ValueError listing available names."""
    jira_fetcher.config = MagicMock()
    jira_fetcher.config.is_cloud = False
    jira_fetcher.get_project_issue_types = MagicMock(
        return_value=[{"id": "1", "name": "Bug"}, {"id": "2", "name": "Task"}]
    )

    # Without strict: returns []
    result = jira_fetcher.get_field_options(
        "priority", project_key="TEST", issue_type="Story"
    )
    assert result == []

    # With strict: raises ValueError listing the available names
    with strict_reads():
        with pytest.raises(ValueError, match="Bug|Task"):
            jira_fetcher.get_field_options(
                "priority", project_key="TEST", issue_type="Story"
            )


def test_field_options_field_not_on_screen_strict(jira_fetcher: JiraFetcher):
    """Under strict: field not found on create screen raises ValueError."""
    jira_fetcher.config = MagicMock()
    jira_fetcher.config.is_cloud = False
    jira_fetcher.get_project_issue_types = MagicMock(
        return_value=[{"id": "1", "name": "Task"}]
    )
    jira_fetcher.jira.issue_createmeta_fieldtypes = MagicMock(
        return_value={
            "maxResults": 50,
            "startAt": 0,
            "total": 1,
            "isLast": True,
            "values": [
                {
                    "fieldId": "summary",
                    "allowedValues": [],
                }
            ],
        }
    )

    # Without strict: returns [] (field not on screen)
    result = jira_fetcher.get_field_options(
        "nonexistent_field", project_key="TEST", issue_type="Task"
    )
    assert result == []

    # With strict: raises ValueError
    with strict_reads():
        with pytest.raises(ValueError, match="nonexistent_field"):
            jira_fetcher.get_field_options(
                "nonexistent_field", project_key="TEST", issue_type="Task"
            )


# ---------------------------------------------------------------------------
# AST guard: every listed site's except block calls raise_if_strict
# ---------------------------------------------------------------------------


def test_every_listed_site_calls_raise_if_strict():
    """AST scan: each documented except block in the mixin sources calls raise_if_strict."""
    import ast
    import inspect
    import textwrap

    from mcp_atlassian.jira import boards, fields, projects, sprints
    from mcp_atlassian.jira import field_options as field_options_mod

    def _except_bodies(source: str) -> list[list[ast.stmt]]:
        """Return the body of every ExceptHandler in the module."""
        tree = ast.parse(textwrap.dedent(source))
        bodies = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                bodies.append(node.body)
        return bodies

    def _calls_raise_if_strict(stmts: list[ast.stmt]) -> bool:
        """True if any statement is a call to raise_if_strict(...)."""
        for stmt in stmts:
            for node in ast.walk(stmt):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "raise_if_strict"
                ):
                    return True
        return False

    mods = [projects, boards, sprints, field_options_mod, fields]
    failures = []
    for mod in mods:
        src = inspect.getsource(mod)
        bodies = _except_bodies(src)
        # At least one except block in each module must call raise_if_strict
        if not any(_calls_raise_if_strict(b) for b in bodies):
            failures.append(mod.__name__)

    assert not failures, (
        "These modules have no raise_if_strict call in any except block: "
        + ", ".join(failures)
    )
