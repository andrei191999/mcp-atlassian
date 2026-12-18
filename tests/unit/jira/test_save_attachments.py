"""Tests for D15: jira_save_attachments — save to disk, compact manifest."""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from mcp_atlassian.jira import JiraFetcher


def _att(name: str, size: int = 10) -> dict:
    return {"filename": name, "content": f"https://j/att/{name}", "size": size}


@pytest.fixture
def fetcher(jira_fetcher: JiraFetcher, tmp_path: Path, monkeypatch):
    """Fetcher whose HTTP session serves a body derived from the URL's filename."""
    monkeypatch.chdir(tmp_path)
    jira_fetcher.jira = MagicMock()

    def _get(url, **_kwargs):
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
    expected_props = {"issue_key", "filenames", "target_dir"}
    assert set(tool.parameters["properties"]) == expected_props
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

    def _403(url, **_kwargs):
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

    def _fail(url, **_kwargs):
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
    big_skip = next(s for s in result["skipped"] if s["filename"] == "big.bin")
    assert "too large" in big_skip["reason"]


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


# ---------------------------------------------------------------------------
# Security hardening tests (D15 security review)
# ---------------------------------------------------------------------------


def test_issue_key_path_traversal_rejected(fetcher, tmp_path):
    """Traversal characters in issue_key are rejected before any path is built."""
    _issue(fetcher, "a.txt")
    for bad_key in ("../../x", "IMPL-1/../..", "PWD", "-1", "NUL"):
        with pytest.raises(ValueError, match="[Ii]nvalid|key"):
            fetcher.save_issue_attachments(bad_key)


def test_valid_issue_key_accepted(fetcher, tmp_path):
    """Standard issue key format is accepted without error."""
    _issue(fetcher, "a.txt")
    # Should not raise for a valid key (may fail on download, which is fine)
    result = fetcher.save_issue_attachments("PROJ-6110")
    assert "issue_key" in result
    assert result["issue_key"] == "PROJ-6110"


def test_streaming_overflow_no_dest_no_temp(fetcher, tmp_path, monkeypatch):
    """Body exceeding max_bytes: no dest file, no orphaned temp file."""
    cap = 5
    monkeypatch.setenv("JIRA_SAVE_ATTACHMENTS_MAX_BYTES", str(cap))
    _issue(fetcher, ("big.bin", 1))  # Jira metadata says 1 byte

    def _big(url, **_kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.iter_content.return_value = [b"x" * (cap + 10)]
        return resp

    fetcher.jira._session.get.side_effect = _big
    result = fetcher.save_issue_attachments("IMPL-1")

    assert result["saved"] == []
    assert result["failed"], "overflow should be reported as failed"
    target = tmp_path / ".jira-attachments" / "IMPL-1"
    if target.exists():
        assert not list(target.glob("*.part")), "temp .part file must be removed"
        assert not list(target.glob("big.bin")), "dest must not exist"


def test_preexisting_part_file_untouched(fetcher, tmp_path):
    """A pre-existing .part file from another process is NOT overwritten."""
    _issue(fetcher, "a.txt")
    target = tmp_path / ".jira-attachments" / "IMPL-1"
    target.mkdir(parents=True)
    part = target / "a.txt.part"
    part.write_text("previous")

    result = fetcher.save_issue_attachments("IMPL-1")

    # The pre-existing .part file must still contain the original data
    assert part.read_text() == "previous", "pre-existing .part must not be truncated"
    # The download itself may succeed with a different temp name (mkstemp is unique)
    # so just verify the saved entry if any is valid
    for entry in result["saved"]:
        assert Path(entry["path"]).exists()


def test_dest_created_between_check_and_publish_not_overwritten(fetcher, tmp_path):
    """Simulate a race: dest appears after _unique_path but before publish."""
    _issue(fetcher, "a.txt")
    from mcp_atlassian.jira import attachments as att_mod

    orig_unique = att_mod._unique_path

    call_count = [0]

    def _racing_unique(directory, name):
        path = orig_unique(directory, name)
        call_count[0] += 1
        # After the first unique_path call, create the dest to simulate a race
        if call_count[0] == 1:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("concurrent")
        return path

    import unittest.mock
    with unittest.mock.patch.object(att_mod, "_unique_path", _racing_unique):
        result = fetcher.save_issue_attachments("IMPL-1")

    # The concurrent file must still contain "concurrent"
    concurrent = tmp_path / ".jira-attachments" / "IMPL-1" / "a.txt"
    if concurrent.exists():
        assert concurrent.read_text() == "concurrent", (
            "concurrent file must not be overwritten"
        )

    # A collision-resolved file should be in saved
    if result["saved"]:
        actual = Path(result["saved"][0]["path"])
        assert actual.exists()
        assert actual.name != "a.txt" or actual.read_text() != "concurrent"


def test_mid_stream_failure_temp_removed(fetcher, tmp_path):
    """A failure mid-stream removes the temp file, leaving no dest file."""
    _issue(fetcher, "a.txt")

    def _fails_midstream(url, **_kwargs):
        resp = MagicMock()
        resp.status_code = 200
        chunks_sent = [False]

        def _chunks():
            yield b"first chunk"
            chunks_sent[0] = True
            raise RuntimeError("connection reset mid-stream")

        resp.iter_content = lambda chunk_size=8192: _chunks()
        return resp

    fetcher.jira._session.get.side_effect = _fails_midstream
    result = fetcher.save_issue_attachments("IMPL-1")

    assert not result["saved"]
    target = tmp_path / ".jira-attachments" / "IMPL-1"
    if target.exists():
        assert not list(target.glob("*.part")), "temp .part must be removed on failure"
        assert not list(target.glob("a.txt")), "dest must not exist after failure"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="symlinks require elevated privileges on Windows",
)
def test_symlink_ancestor_escape_rejected(fetcher, tmp_path):
    """A symlink in the target path that escapes cwd is rejected."""
    escape_dir = tmp_path.parent / "escape_target"
    escape_dir.mkdir(exist_ok=True)
    link = tmp_path / "link_to_outside"
    link.symlink_to(escape_dir)

    _issue(fetcher, "a.txt")
    with pytest.raises(ValueError, match="traversal|outside|Symlink"):
        fetcher.save_issue_attachments("IMPL-1", target_dir=str(link / "sub"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction test")
def test_windows_external_junction_pointing_into_cwd_rejected(fetcher, tmp_path):
    """Absolute junction OUTSIDE cwd pointing INTO cwd is rejected (lexical check).

    Without the fix (resolving fallback), validate_safe_path resolves the junction
    to a path inside cwd and accepts it. With the fix (lexical containment check),
    the junction's absolute location is outside cwd, so it is rejected before resolution.
    """
    import subprocess
    real_subdir = tmp_path / "real_subdir"
    real_subdir.mkdir()
    # Junction is outside cwd (in tmp_path.parent) but points inside cwd
    external_junction = tmp_path.parent / "ext_junc_to_inside"

    r = subprocess.run(
        f'mklink /J "{external_junction}" "{real_subdir}"',
        shell=True,
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        pytest.skip(f"mklink /J failed: {r.stderr}")

    _issue(fetcher, "a.txt")
    try:
        with pytest.raises(ValueError, match="traversal|lexically"):
            fetcher.save_issue_attachments(
                "IMPL-1", target_dir=str(external_junction)
            )
    finally:
        try:
            external_junction.rmdir()
        except OSError:
            pass


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction test")
def test_windows_junction_within_cwd_rejected(fetcher, tmp_path):
    """Junction WITHIN cwd (pointing inside cwd) rejected by the lexical chain check.

    Exercises the lexical-walk fix: validate_safe_path resolves the junction away
    (the resolved target IS inside cwd), so without the lexical fix the path would be
    accepted. With the lexical fix, the junction component is detected and rejected.
    """
    import subprocess
    # Create a real subdir inside cwd — the junction will point to it
    real_subdir = tmp_path / "real_subdir"
    real_subdir.mkdir()
    # Create a junction INSIDE cwd pointing to another dir inside cwd
    junction = tmp_path / "junction_inside_cwd"

    r = subprocess.run(
        f'mklink /J "{junction}" "{real_subdir}"',
        shell=True,
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        pytest.skip(f"mklink /J failed: {r.stderr}")

    _issue(fetcher, "a.txt")
    try:
        # Saving INTO the junction directory should be rejected (reparse point in chain)
        with pytest.raises(ValueError, match="Reparse|junction|traversal|Symlink"):
            fetcher.save_issue_attachments(
                "IMPL-1", target_dir=str(junction)
            )
    finally:
        try:
            junction.rmdir()
        except OSError:
            pass
