"""Tests for D15: jira_save_attachments — save to disk, compact manifest."""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mcp_atlassian.jira import JiraFetcher


def _att(name: str, size: int = 10) -> dict:
    return {"filename": name, "content": f"https://j/att/{name}", "size": size}


@pytest.fixture
def fetcher(jira_fetcher: JiraFetcher, tmp_path: Path, monkeypatch):
    """Fetcher whose HTTP session serves a body derived from the URL's filename."""
    monkeypatch.chdir(tmp_path)
    jira_fetcher.jira = MagicMock()

    def _get(url, stream=True):
        resp = MagicMock()
        name = url.rsplit("/", 1)[-1]
        resp.status_code = 200
        resp.iter_content.return_value = [f"body:{name}".encode()]
        return resp

    jira_fetcher.jira._session.get.side_effect = _get
    return jira_fetcher


def _issue(fetcher, *items):
    """items: either plain name str or (name, size) tuple."""
    atts = []
    for item in items:
        if isinstance(item, str):
            atts.append(_att(item))
        else:
            name, size = item
            atts.append(_att(name, size))
    fetcher.jira.issue.return_value = {
        "fields": {"attachment": atts}
    }


# ---------------------------------------------------------------------------
# Ported from the spike (7 original tests)
# ---------------------------------------------------------------------------


def test_default_dir_and_compact_result(fetcher, tmp_path):
    _issue(fetcher, "a.txt")
    result = fetcher.save_issue_attachments("IMPL-1")

    assert set(result.keys()) >= {"issue_key", "saved", "skipped", "failed"}
    (entry,) = result["saved"]
    expected = tmp_path / ".jira-attachments" / "IMPL-1" / "a.txt"
    assert Path(entry["path"]) == expected.resolve()
    assert entry["filename"] == "a.txt" and "renamed_from" not in entry
    assert entry["size"] == expected.stat().st_size
    # No file content in the result
    import json
    assert "body:" not in json.dumps(result)


def test_filenames_filter_reports_missing(fetcher, tmp_path):
    _issue(fetcher, "a.txt", "b.txt")
    result = fetcher.save_issue_attachments("IMPL-1", filenames=["b.txt", "zzz.txt"])

    assert [e["filename"] for e in result["saved"]] == ["b.txt"]
    assert result["skipped"] == [
        {"filename": "zzz.txt", "reason": "not found on issue"}
    ]
    assert not (tmp_path / ".jira-attachments" / "IMPL-1" / "a.txt").exists()


def test_never_overwrites_existing_files(fetcher, tmp_path):
    target = tmp_path / "dl"
    target.mkdir()
    (target / "a.txt").write_text("precious")
    _issue(fetcher, "a.txt", "a.txt")  # duplicate name on the issue

    result = fetcher.save_issue_attachments("IMPL-1", target_dir=str(target))

    assert (target / "a.txt").read_text() == "precious"
    assert [e["filename"] for e in result["saved"]] == ["a (1).txt", "a (2).txt"]
    assert all(e["renamed_from"] == "a.txt" for e in result["saved"])


def test_rejects_target_outside_cwd_and_cwd_root(fetcher, tmp_path):
    _issue(fetcher, "a.txt")
    outside = tmp_path.parent / "elsewhere"
    for bad in (str(outside), "../escape", str(tmp_path), "."):
        with pytest.raises(ValueError):
            fetcher.save_issue_attachments("IMPL-1", target_dir=bad)
    assert not outside.exists()
    fetcher.jira._session.get.assert_not_called()


def test_hostile_and_windows_unsafe_filenames_stay_in_target(fetcher, tmp_path):
    _issue(fetcher, "../evil.txt", "we:ird?.txt")
    result = fetcher.save_issue_attachments("IMPL-1")

    target = tmp_path / ".jira-attachments" / "IMPL-1"
    saved_names = sorted(os.listdir(target))
    assert "evil.txt" in saved_names
    assert "we_ird_.txt" in saved_names
    # Nothing escaped into tmp_path root
    assert not (tmp_path / "evil.txt").exists()
    assert {e["renamed_from"] for e in result["saved"]} == {
        "../evil.txt",
        "we:ird?.txt",
    }


def test_failed_download_reported(fetcher, tmp_path):
    _issue(fetcher, "a.txt")
    fetcher.jira._session.get.side_effect = RuntimeError("boom")
    result = fetcher.save_issue_attachments("IMPL-1")

    assert result["saved"] == []
    assert result["failed"][0]["filename"] == "a.txt"


@pytest.mark.anyio
async def test_tool_is_read_tagged_without_write_meta():
    from mcp_atlassian.servers.jira import jira_mcp

    tools = {t.name: t for t in await jira_mcp.list_tools()}
    tool = tools["save_attachments"]
    assert {"jira", "read", "toolset:jira_attachments"} <= set(tool.tags)
    assert "write" not in tool.tags
    assert (tool.meta or {}).get("anthropic/requiresUserInteraction") is not True
    assert set(tool.parameters["properties"]) == {"issue_key", "filenames", "target_dir"}
    assert tool.parameters["required"] == ["issue_key"]


# ---------------------------------------------------------------------------
# New hardening tests (D15 plan requirements)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_bad_target_dir_raises_tool_error(fetcher, monkeypatch, tmp_path):
    """Tool raises ToolError (isError=true) for path violations."""
    from unittest.mock import AsyncMock

    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    from mcp_atlassian.servers.jira import jira_mcp

    _issue(fetcher, "a.txt")
    monkeypatch.setattr(
        "mcp_atlassian.servers.jira.get_jira_fetcher",
        AsyncMock(return_value=fetcher),
    )

    bad_dirs = [str(tmp_path.parent), "../escape", str(tmp_path), "."]
    for bad in bad_dirs:
        with pytest.raises(ToolError):
            async with Client(jira_mcp) as client:
                await client.call_tool(
                    "save_attachments",
                    {"issue_key": "IMPL-1", "target_dir": bad},
                )


def test_failed_download_reports_http_reason(fetcher, tmp_path):
    """A 403 response gives failed[0].error containing the HTTP status."""
    _issue(fetcher, "secret.pdf")

    def _403(url, stream=True):
        resp = MagicMock()
        resp.status_code = 403
        resp.raise_for_status.side_effect = __import__("requests").HTTPError(
            response=resp
        )
        return resp

    fetcher.jira._session.get.side_effect = _403
    result = fetcher.save_issue_attachments("IMPL-1")

    assert result["failed"]
    error_text = result["failed"][0]["error"]
    assert "403" in error_text, f"Expected 403 in error; got: {error_text}"


def test_part_file_removed_on_failure(fetcher, tmp_path):
    """A failed download leaves no .part file on disk."""
    _issue(fetcher, "a.txt")

    def _fail(url, stream=True):
        resp = MagicMock()
        resp.status_code = 500
        resp.raise_for_status.side_effect = __import__("requests").HTTPError(
            response=resp
        )
        return resp

    fetcher.jira._session.get.side_effect = _fail
    fetcher.save_issue_attachments("IMPL-1")

    target = tmp_path / ".jira-attachments" / "IMPL-1"
    if target.exists():
        part_files = list(target.glob("*.part"))
        assert not part_files, f"Found orphan .part files: {part_files}"


def test_size_cap_skips_large(fetcher, tmp_path, monkeypatch):
    """Files exceeding the cap go to skipped, reason='too large'."""
    cap = 20
    monkeypatch.setenv("JIRA_SAVE_ATTACHMENTS_MAX_BYTES", str(cap))
    _issue(fetcher, ("big.bin", cap + 1), ("small.txt", cap - 1))
    result = fetcher.save_issue_attachments("IMPL-1")

    skipped_names = [s["filename"] for s in result["skipped"]]
    saved_names = [s["filename"] for s in result["saved"]]
    assert "big.bin" in skipped_names
    assert "small.txt" in saved_names
    assert any("too large" in s["reason"] for s in result["skipped"] if s["filename"] == "big.bin")


def test_windows_reserved_names(fetcher, tmp_path):
    """CON.txt is saved as _CON.txt with renamed_from set."""
    _issue(fetcher, "CON.txt", "NUL", "COM1.csv")
    result = fetcher.save_issue_attachments("IMPL-1")

    saved = {e["filename"]: e for e in result["saved"]}
    assert "_CON.txt" in saved, f"Expected _CON.txt; got {list(saved)}"
    assert saved["_CON.txt"]["renamed_from"] == "CON.txt"
    assert "_NUL" in saved
    assert "_COM1.csv" in saved


def test_long_filename_truncated(fetcher, tmp_path):
    """A very long base name is truncated so the full path stays under 240 chars."""
    long_name = "x" * 300 + ".txt"
    _issue(fetcher, long_name)
    result = fetcher.save_issue_attachments("IMPL-1")

    (entry,) = result["saved"]
    assert len(entry["path"]) <= 240, f"Path too long: {len(entry['path'])} chars"
    assert entry.get("renamed_from") == long_name


def test_available_listed_when_name_missing(fetcher, tmp_path):
    """When a requested filename is not found, available lists what the issue has."""
    _issue(fetcher, "report.pdf", "data.csv")
    result = fetcher.save_issue_attachments("IMPL-1", filenames=["missing.txt"])

    assert "available" in result, "available field should be present when name missing"
    available_names = [a["filename"] for a in result["available"]]
    assert "report.pdf" in available_names
    assert "data.csv" in available_names
