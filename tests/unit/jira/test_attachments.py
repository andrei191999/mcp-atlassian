"""Tests for the Jira attachments module."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, mock_open, patch

import pytest

from mcp_atlassian.jira import JiraFetcher
from mcp_atlassian.jira.attachments import AttachmentsMixin

# Test scenarios for AttachmentsMixin
#
# 1. Single Attachment Download (download_attachment method):
#    - Success case: Downloads attachment correctly with proper HTTP response
#    - Path handling: Converts relative path to absolute path
#    - Error cases:
#      - No URL provided
#      - HTTP error during download
#      - File write error
#      - File not created after write operation
#
# 2. Issue Attachments Download (download_issue_attachments method):
#    - Success case: Downloads all attachments for an issue
#    - Path handling: Converts relative target directory to absolute path
#    - Edge cases:
#      - Issue has no attachments
#      - Issue not found
#      - Issue has no fields
#      - Some attachments fail to download
#      - Attachment has missing URL
#
# 3. Single Attachment Upload (upload_attachment method):
#    - Success case: Uploads file correctly
#    - Path handling: Converts relative file path to absolute path
#    - Error cases:
#      - No issue key provided
#      - No file path provided
#      - File not found
#      - API error during upload
#      - No response from API
#
# 4. Multiple Attachments Upload (upload_attachments method):
#    - Success case: Uploads multiple files correctly
#    - Partial success: Some files upload successfully, others fail
#    - Error cases:
#      - Empty list of file paths
#      - No issue key provided


class TestAttachmentsMixin:
    """Tests for the AttachmentsMixin class."""

    @pytest.fixture
    def attachments_mixin(self, jira_fetcher: JiraFetcher) -> AttachmentsMixin:
        """Set up test fixtures before each test method."""
        # Create a mock Jira client
        attachments_mixin = jira_fetcher
        attachments_mixin.jira = MagicMock()
        attachments_mixin.jira._session = MagicMock()
        return attachments_mixin

    def test_download_attachment_success(self, attachments_mixin: AttachmentsMixin):
        """Test successful attachment download."""
        import os

        # Mock the response
        mock_response = MagicMock()
        mock_response.iter_content.return_value = [b"test content"]
        mock_response.raise_for_status = MagicMock()
        attachments_mixin.jira._session.get.return_value = mock_response

        # A subdirectory of CWD (downloads may not land in the CWD root itself).
        download_path = "/tmp/downloads/test_file.txt"
        expected_path = os.path.abspath(download_path)

        # Mock file operations
        with (
            patch("builtins.open", mock_open()) as mock_file,
            patch("os.path.exists") as mock_exists,
            patch("os.path.getsize") as mock_getsize,
            patch("os.makedirs") as mock_makedirs,
            patch("os.getcwd", return_value="/tmp"),
        ):
            mock_exists.return_value = True
            mock_getsize.return_value = 12  # Length of "test content"

            # Call the method
            result = attachments_mixin.download_attachment(
                "https://test.url/attachment", download_path
            )

            # Assertions
            assert result is True
            attachments_mixin.jira._session.get.assert_called_once_with(
                "https://test.url/attachment", stream=True
            )
            mock_file.assert_called_once_with(expected_path, "wb")
            mock_file().write.assert_called_once_with(b"test content")
            mock_makedirs.assert_called_once()

    def test_download_attachment_relative_path(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test attachment download with a relative path."""
        # Mock the response
        mock_response = MagicMock()
        mock_response.iter_content.return_value = [b"test content"]
        mock_response.raise_for_status = MagicMock()
        attachments_mixin.jira._session.get.return_value = mock_response

        # Mock file operations and os.path.abspath
        with (
            patch("builtins.open", mock_open()) as mock_file,
            patch("os.path.exists") as mock_exists,
            patch("os.path.getsize") as mock_getsize,
            patch("os.makedirs") as mock_makedirs,
            patch("os.path.abspath") as mock_abspath,
            patch("os.path.isabs") as mock_isabs,
            patch("os.getcwd", return_value="/absolute/path"),
            patch("mcp_atlassian.jira.attachments.validate_safe_path"),
        ):
            mock_exists.return_value = True
            mock_getsize.return_value = 12
            mock_isabs.return_value = False
            # Target a subdirectory (downloads may not land in the CWD root itself).
            mock_abspath.side_effect = lambda p: (
                "/absolute/path/downloads/test_file.txt"
                if p == "downloads/test_file.txt"
                else p
            )

            # Call the method with a relative path
            result = attachments_mixin.download_attachment(
                "https://test.url/attachment", "downloads/test_file.txt"
            )

            # Assertions
            assert result is True
            mock_isabs.assert_any_call("downloads/test_file.txt")
            mock_abspath.assert_any_call("downloads/test_file.txt")
            mock_file.assert_called_once_with(
                "/absolute/path/downloads/test_file.txt", "wb"
            )

    def test_download_attachment_no_url(self, attachments_mixin: AttachmentsMixin):
        """Test attachment download with no URL."""
        result = attachments_mixin.download_attachment("", "/tmp/test_file.txt")
        assert result is False

    def test_download_attachment_http_error(self, attachments_mixin: AttachmentsMixin):
        """Test attachment download with an HTTP error."""
        # Mock the response to raise an HTTP error
        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = Exception("HTTP Error")
        attachments_mixin.jira._session.get.return_value = mock_response

        result = attachments_mixin.download_attachment(
            "https://test.url/attachment", "/tmp/test_file.txt"
        )
        assert result is False

    def test_download_attachment_file_write_error(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test attachment download with a file write error."""
        # Mock the response
        mock_response = MagicMock()
        mock_response.iter_content.return_value = [b"test content"]
        mock_response.raise_for_status = MagicMock()
        attachments_mixin.jira._session.get.return_value = mock_response

        # Mock file operations to raise an exception during write
        with (
            patch("builtins.open", mock_open()) as mock_file,
            patch("os.makedirs") as mock_makedirs,
        ):
            mock_file().write.side_effect = OSError("Write error")

            result = attachments_mixin.download_attachment(
                "https://test.url/attachment", "/tmp/test_file.txt"
            )
            assert result is False

    def test_download_attachment_file_not_created(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test attachment download when file is not created."""
        # Mock the response
        mock_response = MagicMock()
        mock_response.iter_content.return_value = [b"test content"]
        mock_response.raise_for_status = MagicMock()
        attachments_mixin.jira._session.get.return_value = mock_response

        # Mock file operations
        with (
            patch("builtins.open", mock_open()) as mock_file,
            patch("os.path.exists") as mock_exists,
            patch("os.makedirs") as mock_makedirs,
        ):
            mock_exists.return_value = False  # File doesn't exist after write

            result = attachments_mixin.download_attachment(
                "https://test.url/attachment", "/tmp/test_file.txt"
            )
            assert result is False

    def test_download_issue_attachments_success(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test successful download of all issue attachments."""
        # Mock the issue data
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "test1.txt",
                        "content": "https://test.url/attachment1",
                        "size": 100,
                    },
                    {
                        "filename": "test2.txt",
                        "content": "https://test.url/attachment2",
                        "size": 200,
                    },
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        # Mock JiraAttachment.from_api_response
        mock_attachment1 = MagicMock()
        mock_attachment1.filename = "test1.txt"
        mock_attachment1.url = "https://test.url/attachment1"
        mock_attachment1.size = 100

        mock_attachment2 = MagicMock()
        mock_attachment2.filename = "test2.txt"
        mock_attachment2.url = "https://test.url/attachment2"
        mock_attachment2.size = 200

        # Mock the download_attachment method
        with (
            patch.object(
                attachments_mixin, "download_attachment", return_value=True
            ) as mock_download,
            patch("pathlib.Path.mkdir") as mock_mkdir,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                side_effect=[mock_attachment1, mock_attachment2],
            ),
            patch("os.getcwd", return_value="/tmp"),
        ):
            result = attachments_mixin.download_issue_attachments(
                "TEST-123", "/tmp/attachments"
            )

            # Assertions
            assert result["success"] is True
            assert len(result["downloaded"]) == 2
            assert len(result["failed"]) == 0
            assert result["total"] == 2
            assert result["issue_key"] == "TEST-123"
            assert mock_download.call_count == 2
            mock_mkdir.assert_called_once()

    def test_download_issue_attachments_relative_path(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test download issue attachments with a relative path."""
        # Mock the issue data
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "test1.txt",
                        "content": "https://test.url/attachment1",
                        "size": 100,
                    }
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        # Mock attachment
        mock_attachment = MagicMock()
        mock_attachment.filename = "test1.txt"
        mock_attachment.url = "https://test.url/attachment1"
        mock_attachment.size = 100

        # Mock path operations
        with (
            patch.object(
                attachments_mixin, "download_attachment", return_value=True
            ) as mock_download,
            patch("pathlib.Path.mkdir") as mock_mkdir,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                return_value=mock_attachment,
            ),
            patch("os.path.isabs") as mock_isabs,
            patch("os.path.abspath") as mock_abspath,
            patch("os.getcwd", return_value="/absolute/path"),
            patch("mcp_atlassian.jira.attachments.validate_safe_path"),
        ):
            mock_isabs.return_value = False
            mock_abspath.return_value = "/absolute/path/attachments"

            result = attachments_mixin.download_issue_attachments(
                "TEST-123", "attachments"
            )

            # Assertions
            assert result["success"] is True
            mock_isabs.assert_called_once_with("attachments")
            mock_abspath.assert_called_once_with("attachments")

    def test_download_issue_attachments_no_attachments(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test download when issue has no attachments."""
        # Mock the issue data with no attachments
        mock_issue = {"fields": {"attachment": []}}
        attachments_mixin.jira.issue.return_value = mock_issue

        with (
            patch("pathlib.Path.mkdir") as mock_mkdir,
            patch("os.getcwd", return_value="/tmp"),
        ):
            result = attachments_mixin.download_issue_attachments(
                "TEST-123", "/tmp/attachments"
            )

            # Assertions
            assert result["success"] is True
            assert "No attachments found" in result["message"]
            assert len(result["downloaded"]) == 0
            assert len(result["failed"]) == 0
            mock_mkdir.assert_called_once()

    def test_download_issue_attachments_issue_not_found(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test download when issue cannot be retrieved."""
        attachments_mixin.jira.issue.return_value = None

        with (
            patch("os.getcwd", return_value="/tmp"),
            pytest.raises(
                TypeError,
                match="Unexpected return value type from `jira.issue`: <class 'NoneType'>",
            ),
        ):
            attachments_mixin.download_issue_attachments("TEST-123", "/tmp/attachments")

    def test_download_issue_attachments_no_fields(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test download when issue has no fields."""
        # Mock the issue data with no fields
        mock_issue = {}  # Missing 'fields' key
        attachments_mixin.jira.issue.return_value = mock_issue

        with patch("os.getcwd", return_value="/tmp"):
            result = attachments_mixin.download_issue_attachments(
                "TEST-123", "/tmp/attachments"
            )

        # Assertions
        assert result["success"] is False
        assert "Could not retrieve issue" in result["error"]

    def test_download_issue_attachments_some_failures(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test download when some attachments fail to download."""
        # Mock the issue data
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "test1.txt",
                        "content": "https://test.url/attachment1",
                        "size": 100,
                    },
                    {
                        "filename": "test2.txt",
                        "content": "https://test.url/attachment2",
                        "size": 200,
                    },
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        # Mock attachments
        mock_attachment1 = MagicMock()
        mock_attachment1.filename = "test1.txt"
        mock_attachment1.url = "https://test.url/attachment1"
        mock_attachment1.size = 100

        mock_attachment2 = MagicMock()
        mock_attachment2.filename = "test2.txt"
        mock_attachment2.url = "https://test.url/attachment2"
        mock_attachment2.size = 200

        # Mock the download_attachment method to succeed for first attachment and fail for second
        with (
            patch.object(
                attachments_mixin, "download_attachment", side_effect=[True, False]
            ) as mock_download,
            patch("pathlib.Path.mkdir") as mock_mkdir,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                side_effect=[mock_attachment1, mock_attachment2],
            ),
            patch("os.getcwd", return_value="/tmp"),
        ):
            result = attachments_mixin.download_issue_attachments(
                "TEST-123", "/tmp/attachments"
            )

            # Assertions
            assert result["success"] is True
            assert len(result["downloaded"]) == 1
            assert len(result["failed"]) == 1
            assert result["downloaded"][0]["filename"] == "test1.txt"
            assert result["failed"][0]["filename"] == "test2.txt"
            assert mock_download.call_count == 2

    def test_download_issue_attachments_missing_url(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test download when an attachment has no URL."""
        # Mock the issue data
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "test1.txt",
                        "content": "https://test.url/attachment1",
                        "size": 100,
                    }
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        # Mock attachment with no URL
        mock_attachment = MagicMock()
        mock_attachment.filename = "test1.txt"
        mock_attachment.url = None  # No URL
        mock_attachment.size = 100

        # Mock path operations
        with (
            patch("pathlib.Path.mkdir") as mock_mkdir,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                return_value=mock_attachment,
            ),
            patch("os.getcwd", return_value="/tmp"),
        ):
            result = attachments_mixin.download_issue_attachments(
                "TEST-123", "/tmp/attachments"
            )

            # Assertions
            assert result["success"] is True
            assert len(result["downloaded"]) == 0
            assert len(result["failed"]) == 1
            assert result["failed"][0]["filename"] == "test1.txt"
            assert "No URL available" in result["failed"][0]["error"]

    # Tests for upload_attachment method (D24: hardened, single-open flow)

    @pytest.fixture
    def upload_env(
        self,
        attachments_mixin: AttachmentsMixin,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> AttachmentsMixin:
        """Workspace rooted at tmp_path with a mocked add_attachment_object."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("JIRA_UPLOAD_ATTACHMENTS_MAX_BYTES", raising=False)
        attachments_mixin.jira.add_attachment_object.return_value = [
            {"id": "10042", "filename": "report.pdf"}
        ]
        return attachments_mixin

    def test_upload_attachment_success_dc_list_response(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """DC returns a list; id is read from the first element."""
        (tmp_path / "report.pdf").write_bytes(b"pdf-bytes")
        seen: dict = {}

        def fake_add(issue_key, attachment):
            seen["key"] = issue_key
            seen["mode"] = attachment.mode
            seen["closed"] = attachment.closed
            seen["data"] = attachment.read()
            return [{"id": "10042", "filename": "report.pdf"}]

        upload_env.jira.add_attachment_object.side_effect = fake_add

        result = upload_env.upload_attachments("PROJ-1", ["report.pdf"])

        upload_env.jira.add_attachment_object.assert_called_once()
        upload_env.jira.add_attachment.assert_not_called()
        assert seen == {
            "key": "PROJ-1",
            "mode": "rb",
            "closed": False,
            "data": b"pdf-bytes",
        }
        assert result["success"] is True
        assert result["issue_key"] == "PROJ-1"
        assert result["uploaded"] == [
            {"filename": "report.pdf", "size": 9, "id": "10042"}
        ]
        assert result["failed"] == []

    def test_upload_attachment_single_dict_response(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """Cloud-style dict response: id read from the dict."""
        (tmp_path / "a.txt").write_bytes(b"x")
        upload_env.jira.add_attachment_object.return_value = {"id": "777"}
        result = upload_env.upload_attachment("PROJ-1", "a.txt")
        assert result["success"] is True
        assert result["id"] == "777"
        assert result["filename"] == "a.txt"
        assert result["size"] == 1

    def test_upload_attachment_absolute_path_inside_cwd(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "a.txt").write_bytes(b"x")
        result = upload_env.upload_attachment("PROJ-1", str(tmp_path / "sub" / "a.txt"))
        assert result["success"] is True

    def test_upload_attachment_no_issue_key(self, attachments_mixin: AttachmentsMixin):
        result = attachments_mixin.upload_attachment("", "/path/to/file.txt")
        assert result["success"] is False
        assert "No issue key provided" in result["error"]
        attachments_mixin.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_no_file_path(self, attachments_mixin: AttachmentsMixin):
        result = attachments_mixin.upload_attachment("PROJ-1", "")
        assert result["success"] is False
        assert "No file path provided" in result["error"]
        attachments_mixin.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_file_not_found(self, upload_env: AttachmentsMixin):
        result = upload_env.upload_attachment("PROJ-1", "missing.txt")
        assert result["success"] is False
        assert "missing.txt" in result["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_api_error(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / "a.txt").write_bytes(b"x")
        upload_env.jira.add_attachment_object.side_effect = Exception("API Error")
        result = upload_env.upload_attachment("PROJ-1", "a.txt")
        assert result["success"] is False
        assert "API Error" in result["error"]

    def test_upload_attachment_no_response(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / "a.txt").write_bytes(b"x")
        upload_env.jira.add_attachment_object.return_value = None
        result = upload_env.upload_attachment("PROJ-1", "a.txt")
        assert result["success"] is False
        assert "Failed to upload attachment" in result["error"]

    def test_upload_attachment_rejects_outside_cwd_and_cross_drive(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """Traversal, outside-absolute and cross-drive paths fail per file."""
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (tmp_path / "secret.txt").write_bytes(b"secret")
        os.chdir(workspace)

        candidates = ["../secret.txt", str(tmp_path / "secret.txt")]
        if sys.platform == "win32":
            current = os.path.splitdrive(str(tmp_path))[0].upper()
            other = next(d for d in ("Z:", "Y:", "X:") if d != current)
            candidates.append(other + "\\other.txt")

        result = upload_env.upload_attachments("PROJ-1", candidates)

        assert result["success"] is False
        assert result["uploaded"] == []
        assert len(result["failed"]) == len(candidates)
        for failure in result["failed"]:
            assert "outside the working directory" in failure["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_rejects_cwd_itself(self, upload_env: AttachmentsMixin):
        result = upload_env.upload_attachment("PROJ-1", ".")
        assert result["success"] is False
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_rejects_symlink_escape(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_bytes(b"secret")
        ws = tmp_path / "ws"
        ws.mkdir()
        os.chdir(ws)
        try:
            os.symlink(outside / "secret.txt", ws / "link.txt")
            os.symlink(outside, ws / "linkdir", target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("symlink creation not permitted")

        result = upload_env.upload_attachments(
            "PROJ-1", ["link.txt", "linkdir/secret.txt"]
        )

        assert result["success"] is False
        assert len(result["failed"]) == 2
        for failure in result["failed"]:
            assert "ymlink" in failure["error"] or "eparse" in failure["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    @pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
    def test_upload_attachment_rejects_junction_escape(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_bytes(b"secret")
        ws = tmp_path / "ws"
        ws.mkdir()
        os.chdir(ws)
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(ws / "junc"), str(outside)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            pytest.skip(f"junction creation failed: {proc.stderr or proc.stdout}")

        result = upload_env.upload_attachment("PROJ-1", "junc/secret.txt")

        assert result["success"] is False
        assert "eparse" in result["error"] or "ymlink" in result["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_rejects_symlink_before_open(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """The file is never opened when validation fails."""
        outside = tmp_path / "outside.txt"
        outside.write_bytes(b"secret")
        ws = tmp_path / "ws"
        ws.mkdir()
        os.chdir(ws)
        try:
            os.symlink(outside, ws / "link.txt")
        except (OSError, NotImplementedError):
            pytest.skip("symlink creation not permitted")
        with patch("builtins.open") as mock_open_fn:
            result = upload_env.upload_attachment("PROJ-1", "link.txt")
        assert result["success"] is False
        mock_open_fn.assert_not_called()

    def test_upload_attachment_rejects_dotfiles_and_dotdirs(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        paths = [
            ".env",
            ".env.local",
            ".git/config",
            ".claude/settings.local.json",
            "nested/.ssh/id_rsa",
            ".jira-attachments/PROJ-1/a.txt",
        ]
        for rel in paths:
            target = tmp_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"data")

        result = upload_env.upload_attachments("PROJ-1", paths)

        assert result["success"] is False
        assert result["uploaded"] == []
        assert len(result["failed"]) == len(paths)
        for failure in result["failed"]:
            assert "dotfile policy" in failure["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_rejects_dotfile_via_absolute_and_dot_segments(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / ".env").write_bytes(b"x")
        (tmp_path / "sub").mkdir()
        for path in (str(tmp_path / ".env"), "sub/../.env", "./.env"):
            result = upload_env.upload_attachment("PROJ-1", path)
            assert result["success"] is False, path
            assert "dotfile policy" in result["error"], path
        upload_env.jira.add_attachment_object.assert_not_called()

    @pytest.mark.skipif(sys.platform != "win32", reason="8.3 names are Windows-only")
    def test_upload_attachment_rejects_dotdir_via_short_name(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """A dot-directory reached through its 8.3 short name is still rejected."""
        import ctypes

        d = tmp_path / ".hiddendirectory"
        d.mkdir()
        (d / "a.txt").write_bytes(b"x")
        buf = ctypes.create_unicode_buffer(260)
        if not ctypes.windll.kernel32.GetShortPathNameW(str(d), buf, 260):
            pytest.skip("8.3 short names unavailable")
        short = os.path.basename(buf.value)
        if short.startswith(".") or short.lower() == d.name.lower():
            pytest.skip("no distinct short name generated")
        result = upload_env.upload_attachment("PROJ-1", f"{short}/a.txt")
        assert result["success"] is False
        assert "dotfile policy" in result["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    @staticmethod
    def _short_name(path: Path) -> str:
        """Return the 8.3 short component for *path* or skip the test."""
        import ctypes

        buf = ctypes.create_unicode_buffer(260)
        if not ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 260):
            pytest.skip("8.3 short names unavailable")
        short = os.path.basename(buf.value)
        if "~" not in short:
            pytest.skip("8.3 short names disabled on this volume")
        return short

    @pytest.mark.skipif(sys.platform != "win32", reason="NTFS streams are Windows-only")
    def test_upload_attachment_rejects_ntfs_stream_syntax_on_dotfile(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """`ENV~1::$DATA` must not reach `.env` through the short name."""
        dotfile = tmp_path / ".env"
        dotfile.write_bytes(b"SECRET=1")
        short = self._short_name(dotfile)

        result = upload_env.upload_attachment("PROJ-1", f"{short}::$DATA")

        assert result["success"] is False
        upload_env.jira.add_attachment_object.assert_not_called()

    @pytest.mark.skipif(sys.platform != "win32", reason="NTFS streams are Windows-only")
    def test_upload_attachment_rejects_ntfs_stream_syntax_on_dotdir(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """`GITDIR~1::$INDEX_ALLOCATION\\config` must not reach a dot-directory."""
        d = tmp_path / ".gitdirectory"
        d.mkdir()
        (d / "config").write_bytes(b"x")
        short = self._short_name(d)

        for payload in (
            f"{short}::$INDEX_ALLOCATION\\config",
            f"{short}:$I30:$INDEX_ALLOCATION\\config",
        ):
            result = upload_env.upload_attachment("PROJ-1", payload)
            assert result["success"] is False, payload
        upload_env.jira.add_attachment_object.assert_not_called()

    @pytest.mark.skipif(sys.platform != "win32", reason="NTFS streams are Windows-only")
    def test_upload_attachment_rejects_stream_syntax_on_plain_file(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / "ok.txt").write_bytes(b"x")
        result = upload_env.upload_attachment("PROJ-1", "ok.txt::$DATA")
        assert result["success"] is False
        assert "stream" in result["error"].lower()
        upload_env.jira.add_attachment_object.assert_not_called()

    @pytest.mark.skipif(sys.platform != "win32", reason="device names are Windows-only")
    def test_upload_attachment_rejects_reserved_device_names(
        self, upload_env: AttachmentsMixin
    ):
        for name in ("CON", "nul.txt", "COM1", "sub/LPT1.log"):
            result = upload_env.upload_attachment("PROJ-1", name)
            assert result["success"] is False, name
            assert "reserved" in result["error"].lower(), name
        upload_env.jira.add_attachment_object.assert_not_called()

    @pytest.mark.skipif(sys.platform != "win32", reason="final path is Windows-only")
    def test_upload_attachment_rejects_when_final_handle_path_is_dotfile(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """If the opened handle resolves to a dot path, the upload is refused."""
        (tmp_path / "a.txt").write_bytes(b"x")
        with patch(
            "mcp_atlassian.jira.attachments._win_final_path",
            return_value=str(tmp_path / ".env"),
        ):
            result = upload_env.upload_attachment("PROJ-1", "a.txt")
        assert result["success"] is False
        assert "dotfile policy" in result["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    @pytest.mark.skipif(sys.platform != "win32", reason="final path is Windows-only")
    def test_upload_attachment_rejects_when_final_handle_path_escapes_cwd(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / "a.txt").write_bytes(b"x")
        outside = tmp_path.parent / "elsewhere.txt"
        with patch(
            "mcp_atlassian.jira.attachments._win_final_path",
            return_value=str(outside),
        ):
            result = upload_env.upload_attachment("PROJ-1", "a.txt")
        assert result["success"] is False
        assert "outside the working directory" in result["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_rejects_directory_and_oversized_file(
        self,
        upload_env: AttachmentsMixin,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        (tmp_path / "adir").mkdir()
        (tmp_path / "big.bin").write_bytes(b"x" * 11)
        (tmp_path / "ok.bin").write_bytes(b"x" * 10)
        monkeypatch.setenv("JIRA_UPLOAD_ATTACHMENTS_MAX_BYTES", "10")

        result = upload_env.upload_attachments("PROJ-1", ["adir", "big.bin"])

        assert result["success"] is False
        assert len(result["failed"]) == 2
        assert "regular file" in result["failed"][0]["error"]
        assert "exceeds" in result["failed"][1]["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

        # Boundary: exactly at the cap is allowed.
        assert upload_env.upload_attachment("PROJ-1", "ok.bin")["success"] is True

    def test_upload_attachment_invalid_max_bytes_env_uses_default(
        self,
        upload_env: AttachmentsMixin,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        (tmp_path / "a.txt").write_bytes(b"x")
        for bad in ("abc", "0", "-5"):
            monkeypatch.setenv("JIRA_UPLOAD_ATTACHMENTS_MAX_BYTES", bad)
            assert upload_env.upload_attachment("PROJ-1", "a.txt")["success"] is True

    def test_upload_attachment_rejects_inode_mismatch(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        """If the opened file is not the one lstat'ed (swap race), it is refused."""
        (tmp_path / "a.txt").write_bytes(b"x")
        real_fstat = os.fstat

        def swapped_fstat(fd):
            st = real_fstat(fd)
            return os.stat_result(
                (
                    st.st_mode,
                    st.st_ino + 1,
                    st.st_dev,
                    st.st_nlink,
                    st.st_uid,
                    st.st_gid,
                    st.st_size,
                    int(st.st_atime),
                    int(st.st_mtime),
                    int(st.st_ctime),
                )
            )

        with patch("os.fstat", swapped_fstat):
            result = upload_env.upload_attachment("PROJ-1", "a.txt")

        assert result["success"] is False
        assert "changed" in result["error"]
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachment_closes_handle(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / "a.txt").write_bytes(b"x")
        handles = []
        upload_env.jira.add_attachment_object.side_effect = (
            lambda issue_key, attachment: handles.append(attachment) or {"id": "1"}
        )
        upload_env.upload_attachment("PROJ-1", "a.txt")
        assert handles[0].closed is True

    def test_upload_attachments_partial_and_total_failure_success_flag(
        self, upload_env: AttachmentsMixin, tmp_path: Path
    ):
        (tmp_path / "ok.txt").write_bytes(b"x")

        partial = upload_env.upload_attachments("PROJ-1", ["ok.txt", "missing.txt"])
        assert partial["success"] is False
        assert len(partial["uploaded"]) == 1
        assert len(partial["failed"]) == 1

        total = upload_env.upload_attachments("PROJ-1", ["missing.txt"])
        assert total["success"] is False
        assert total["uploaded"] == []
        assert len(total["failed"]) == 1

        ok = upload_env.upload_attachments("PROJ-1", ["ok.txt"])
        assert ok["success"] is True

    def test_upload_attachments_rejects_more_than_20_files(
        self, upload_env: AttachmentsMixin
    ):
        with pytest.raises(ValueError, match="20"):
            upload_env.upload_attachments("PROJ-1", [f"f{i}.txt" for i in range(21)])
        upload_env.jira.add_attachment_object.assert_not_called()

    def test_upload_attachments_empty_list_raises(self, upload_env: AttachmentsMixin):
        with pytest.raises(ValueError):
            upload_env.upload_attachments("PROJ-1", [])

    # Tests for upload_attachments method

    def test_upload_attachments_success(self, attachments_mixin: AttachmentsMixin):
        """Test successful upload of multiple attachments."""
        # Set up mock for upload_attachment method to simulate successful uploads
        file_paths = [
            "/path/to/file1.txt",
            "/path/to/file2.pdf",
            "/path/to/file3.jpg",
        ]

        # Create mock successful results for each file
        mock_results = [
            {
                "success": True,
                "issue_key": "TEST-123",
                "filename": f"file{i + 1}.{ext}",
                "size": 100 * (i + 1),
                "id": f"id{i + 1}",
            }
            for i, ext in enumerate(["txt", "pdf", "jpg"])
        ]

        with patch.object(
            attachments_mixin, "upload_attachment", side_effect=mock_results
        ) as mock_upload:
            # Call the method
            result = attachments_mixin.upload_attachments("TEST-123", file_paths)

            # Assertions
            assert result["success"] is True
            assert result["issue_key"] == "TEST-123"
            assert result["total"] == 3
            assert len(result["uploaded"]) == 3
            assert len(result["failed"]) == 0

            # Check that upload_attachment was called for each file
            assert mock_upload.call_count == 3
            mock_upload.assert_any_call("TEST-123", "/path/to/file1.txt")
            mock_upload.assert_any_call("TEST-123", "/path/to/file2.pdf")
            mock_upload.assert_any_call("TEST-123", "/path/to/file3.jpg")

            # Verify uploaded files details
            assert result["uploaded"][0]["filename"] == "file1.txt"
            assert result["uploaded"][1]["filename"] == "file2.pdf"
            assert result["uploaded"][2]["filename"] == "file3.jpg"
            assert result["uploaded"][0]["size"] == 100
            assert result["uploaded"][1]["size"] == 200
            assert result["uploaded"][2]["size"] == 300
            assert result["uploaded"][0]["id"] == "id1"
            assert result["uploaded"][1]["id"] == "id2"
            assert result["uploaded"][2]["id"] == "id3"

    def test_upload_attachments_mixed_results(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test upload of multiple attachments with mixed success and failure."""
        # Set up mock for upload_attachment method to simulate mixed results
        file_paths = [
            "/path/to/file1.txt",  # Will succeed
            "/path/to/file2.pdf",  # Will fail
            "/path/to/file3.jpg",  # Will succeed
        ]

        # Create mock results with mixed success/failure
        mock_results = [
            {
                "success": True,
                "issue_key": "TEST-123",
                "filename": "file1.txt",
                "size": 100,
                "id": "id1",
            },
            {"success": False, "error": "File not found: /path/to/file2.pdf"},
            {
                "success": True,
                "issue_key": "TEST-123",
                "filename": "file3.jpg",
                "size": 300,
                "id": "id3",
            },
        ]

        with patch.object(
            attachments_mixin, "upload_attachment", side_effect=mock_results
        ) as mock_upload:
            # Call the method
            result = attachments_mixin.upload_attachments("TEST-123", file_paths)

            # Assertions
            # D24: any per-file failure makes the overall result unsuccessful
            assert result["success"] is False
            assert result["issue_key"] == "TEST-123"
            assert result["total"] == 3
            assert len(result["uploaded"]) == 2
            assert len(result["failed"]) == 1

            # Check that upload_attachment was called for each file
            assert mock_upload.call_count == 3

            # Verify uploaded files details
            assert result["uploaded"][0]["filename"] == "file1.txt"
            assert result["uploaded"][1]["filename"] == "file3.jpg"
            assert result["uploaded"][0]["size"] == 100
            assert result["uploaded"][1]["size"] == 300
            assert result["uploaded"][0]["id"] == "id1"
            assert result["uploaded"][1]["id"] == "id3"

            # Verify failed file details
            assert result["failed"][0]["filename"] == "file2.pdf"
            assert "File not found" in result["failed"][0]["error"]

    def test_upload_attachments_empty_list(self, attachments_mixin: AttachmentsMixin):
        """Test upload with an empty list of file paths."""
        with pytest.raises(ValueError, match="No file paths provided"):
            attachments_mixin.upload_attachments("TEST-123", [])

    def test_upload_attachments_no_issue_key(self, attachments_mixin: AttachmentsMixin):
        """Test upload with no issue key provided."""
        # Call the method with no issue key
        result = attachments_mixin.upload_attachments("", ["/path/to/file.txt"])

        # Assertions
        assert result["success"] is False
        assert "No issue key provided" in result["error"]

    # Tests for fetch_attachment_content method

    def test_fetch_attachment_content_success(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test successful in-memory attachment fetch."""
        mock_response = MagicMock()
        mock_response.iter_content.return_value = [b"chunk1", b"chunk2"]
        mock_response.raise_for_status = MagicMock()
        attachments_mixin.jira._session.get.return_value = mock_response

        result = attachments_mixin.fetch_attachment_content(
            "https://test.url/attachment"
        )

        assert result == b"chunk1chunk2"
        attachments_mixin.jira._session.get.assert_called_once_with(
            "https://test.url/attachment", stream=True
        )

    def test_fetch_attachment_content_no_url(self, attachments_mixin: AttachmentsMixin):
        """Test fetch with no URL returns None."""
        result = attachments_mixin.fetch_attachment_content("")
        assert result is None

    def test_fetch_attachment_content_http_error(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test fetch with an HTTP error returns None."""
        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = Exception("HTTP Error")
        attachments_mixin.jira._session.get.return_value = mock_response

        result = attachments_mixin.fetch_attachment_content(
            "https://test.url/attachment"
        )
        assert result is None

    # Tests for get_issue_attachment_contents method

    def test_get_issue_attachment_contents_success(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test successful in-memory fetch of all issue attachments."""
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "test1.txt",
                        "content": "https://test.url/attachment1",
                        "size": 100,
                        "mimeType": "text/plain",
                    },
                    {
                        "filename": "test2.png",
                        "content": "https://test.url/attachment2",
                        "size": 200,
                        "mimeType": "image/png",
                    },
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        mock_attachment1 = MagicMock()
        mock_attachment1.filename = "test1.txt"
        mock_attachment1.url = "https://test.url/attachment1"
        mock_attachment1.content_type = "text/plain"
        mock_attachment1.size = 100

        mock_attachment2 = MagicMock()
        mock_attachment2.filename = "test2.png"
        mock_attachment2.url = "https://test.url/attachment2"
        mock_attachment2.content_type = "image/png"
        mock_attachment2.size = 200

        with (
            patch.object(
                attachments_mixin,
                "fetch_attachment_content",
                side_effect=[b"content1", b"image_data"],
            ) as mock_fetch,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                side_effect=[mock_attachment1, mock_attachment2],
            ),
        ):
            result = attachments_mixin.get_issue_attachment_contents("TEST-123")

            assert result["success"] is True
            assert result["issue_key"] == "TEST-123"
            assert result["total"] == 2
            assert len(result["attachments"]) == 2
            assert len(result["failed"]) == 0
            assert result["attachments"][0]["filename"] == "test1.txt"
            assert result["attachments"][0]["data"] == b"content1"
            assert result["attachments"][0]["content_type"] == "text/plain"
            assert result["attachments"][1]["filename"] == "test2.png"
            assert result["attachments"][1]["data"] == b"image_data"
            assert mock_fetch.call_count == 2

    def test_get_issue_attachment_contents_no_attachments(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test fetch when issue has no attachments."""
        mock_issue = {"fields": {"attachment": []}}
        attachments_mixin.jira.issue.return_value = mock_issue

        result = attachments_mixin.get_issue_attachment_contents("TEST-123")

        assert result["success"] is True
        assert "No attachments found" in result["message"]
        assert len(result["attachments"]) == 0
        assert len(result["failed"]) == 0

    def test_get_issue_attachment_contents_issue_not_found(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test fetch when issue returns unexpected type."""
        attachments_mixin.jira.issue.return_value = None

        with pytest.raises(
            TypeError,
            match="Unexpected return value type from `jira.issue`: <class 'NoneType'>",
        ):
            attachments_mixin.get_issue_attachment_contents("TEST-123")

    def test_get_issue_attachment_contents_no_fields(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test fetch when issue has no fields."""
        mock_issue = {}
        attachments_mixin.jira.issue.return_value = mock_issue

        result = attachments_mixin.get_issue_attachment_contents("TEST-123")

        assert result["success"] is False
        assert "Could not retrieve issue" in result["error"]

    def test_get_issue_attachment_contents_some_failures(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test fetch when some attachments fail."""
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "good.txt",
                        "content": "https://test.url/good",
                        "size": 100,
                    },
                    {
                        "filename": "bad.txt",
                        "content": "https://test.url/bad",
                        "size": 200,
                    },
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        mock_attachment1 = MagicMock()
        mock_attachment1.filename = "good.txt"
        mock_attachment1.url = "https://test.url/good"
        mock_attachment1.content_type = "text/plain"
        mock_attachment1.size = 100

        mock_attachment2 = MagicMock()
        mock_attachment2.filename = "bad.txt"
        mock_attachment2.url = "https://test.url/bad"
        mock_attachment2.content_type = "text/plain"
        mock_attachment2.size = 200

        with (
            patch.object(
                attachments_mixin,
                "fetch_attachment_content",
                side_effect=[b"good_data", None],
            ),
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                side_effect=[mock_attachment1, mock_attachment2],
            ),
        ):
            result = attachments_mixin.get_issue_attachment_contents("TEST-123")

            assert result["success"] is True
            assert len(result["attachments"]) == 1
            assert len(result["failed"]) == 1
            assert result["attachments"][0]["filename"] == "good.txt"
            assert result["failed"][0]["filename"] == "bad.txt"

    def test_get_issue_attachment_contents_missing_url(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Test fetch when an attachment has no URL."""
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "no_url.txt",
                        "size": 100,
                    }
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        mock_attachment = MagicMock()
        mock_attachment.filename = "no_url.txt"
        mock_attachment.url = None
        mock_attachment.content_type = None

        with patch(
            "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
            return_value=mock_attachment,
        ):
            result = attachments_mixin.get_issue_attachment_contents("TEST-123")

            assert result["success"] is True
            assert len(result["attachments"]) == 0
            assert len(result["failed"]) == 1
            assert "No URL available" in result["failed"][0]["error"]

    # Tests for 50MB attachment size limit

    def test_get_issue_attachment_contents_skips_oversized(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Attachment with size > 50MB in metadata is skipped before download."""
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "huge.bin",
                        "content": "https://test.url/huge",
                        "size": 60 * 1024 * 1024,  # 60 MB
                    }
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        mock_attachment = MagicMock()
        mock_attachment.filename = "huge.bin"
        mock_attachment.url = "https://test.url/huge"
        mock_attachment.size = 60 * 1024 * 1024
        mock_attachment.content_type = "application/octet-stream"

        with (
            patch.object(
                attachments_mixin,
                "fetch_attachment_content",
            ) as mock_fetch,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                return_value=mock_attachment,
            ),
        ):
            result = attachments_mixin.get_issue_attachment_contents("TEST-123")

            # fetch_attachment_content should NOT be called for oversized file
            mock_fetch.assert_not_called()
            assert len(result["attachments"]) == 0
            assert len(result["failed"]) == 1
            assert "50 MB" in result["failed"][0]["error"]

    def test_get_issue_attachment_contents_allows_zero_size(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Attachment with size=0 (metadata missing) still gets downloaded."""
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "unknown.bin",
                        "content": "https://test.url/unknown",
                    }
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        mock_attachment = MagicMock()
        mock_attachment.filename = "unknown.bin"
        mock_attachment.url = "https://test.url/unknown"
        mock_attachment.size = 0
        mock_attachment.content_type = "application/octet-stream"

        with (
            patch.object(
                attachments_mixin,
                "fetch_attachment_content",
                return_value=b"data",
            ) as mock_fetch,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                return_value=mock_attachment,
            ),
        ):
            result = attachments_mixin.get_issue_attachment_contents("TEST-123")

            mock_fetch.assert_called_once()
            assert len(result["attachments"]) == 1
            assert len(result["failed"]) == 0

    def test_get_issue_attachment_contents_allows_small(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Attachment with size < 50MB gets downloaded normally."""
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "small.txt",
                        "content": "https://test.url/small",
                        "size": 1024,
                    }
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        mock_attachment = MagicMock()
        mock_attachment.filename = "small.txt"
        mock_attachment.url = "https://test.url/small"
        mock_attachment.size = 1024
        mock_attachment.content_type = "text/plain"

        with (
            patch.object(
                attachments_mixin,
                "fetch_attachment_content",
                return_value=b"small content",
            ) as mock_fetch,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                return_value=mock_attachment,
            ),
        ):
            result = attachments_mixin.get_issue_attachment_contents("TEST-123")

            mock_fetch.assert_called_once()
            assert len(result["attachments"]) == 1
            assert len(result["failed"]) == 0

    def test_get_issue_attachment_contents_mixed_sizes(
        self, attachments_mixin: AttachmentsMixin
    ):
        """Mix of large and small attachments — only large ones skipped."""
        mock_issue = {
            "fields": {
                "attachment": [
                    {
                        "filename": "small.txt",
                        "content": "https://test.url/small",
                        "size": 1024,
                    },
                    {
                        "filename": "huge.bin",
                        "content": "https://test.url/huge",
                        "size": 60 * 1024 * 1024,
                    },
                    {
                        "filename": "medium.txt",
                        "content": "https://test.url/medium",
                        "size": 10 * 1024 * 1024,
                    },
                ]
            }
        }
        attachments_mixin.jira.issue.return_value = mock_issue

        mock_small = MagicMock()
        mock_small.filename = "small.txt"
        mock_small.url = "https://test.url/small"
        mock_small.size = 1024
        mock_small.content_type = "text/plain"

        mock_huge = MagicMock()
        mock_huge.filename = "huge.bin"
        mock_huge.url = "https://test.url/huge"
        mock_huge.size = 60 * 1024 * 1024
        mock_huge.content_type = "application/octet-stream"

        mock_medium = MagicMock()
        mock_medium.filename = "medium.txt"
        mock_medium.url = "https://test.url/medium"
        mock_medium.size = 10 * 1024 * 1024
        mock_medium.content_type = "text/plain"

        with (
            patch.object(
                attachments_mixin,
                "fetch_attachment_content",
                side_effect=[b"small data", b"medium data"],
            ) as mock_fetch,
            patch(
                "mcp_atlassian.models.jira.JiraAttachment.from_api_response",
                side_effect=[mock_small, mock_huge, mock_medium],
            ),
        ):
            result = attachments_mixin.get_issue_attachment_contents("TEST-123")

            # Only small and medium should be fetched
            assert mock_fetch.call_count == 2
            assert len(result["attachments"]) == 2
            assert len(result["failed"]) == 1
            assert result["failed"][0]["filename"] == "huge.bin"
            assert "50 MB" in result["failed"][0]["error"]
            filenames = [a["filename"] for a in result["attachments"]]
            assert "small.txt" in filenames
            assert "medium.txt" in filenames

    # Tests for path traversal rejection (PR #949 security hardening)

    @pytest.mark.parametrize(
        "malicious_path",
        [
            # Absolute paths that resolve outside cwd
            "/etc/passwd",
            "/tmp/evil/file.txt",
            "/var/log/secrets.txt",
        ],
        ids=[
            "absolute-etc-passwd",
            "absolute-tmp-evil",
            "absolute-var-log",
        ],
    )
    def test_download_attachment_rejects_path_traversal(
        self,
        attachments_mixin: AttachmentsMixin,
        malicious_path: str,
    ):
        """Regression: path traversal in attachment filenames must be rejected.

        The guard in download_attachment checks that the resolved absolute path
        is within cwd via ``Path(target_path).is_relative_to(cwd)``.  Paths
        outside cwd trigger a ValueError which is caught internally, causing
        the method to return False.
        """
        with patch("os.getcwd", return_value="/safe/working/dir"):
            result = attachments_mixin.download_attachment(
                "https://test.url/attachment",
                malicious_path,
            )
            assert result is False

    @pytest.mark.parametrize(
        "relative_path",
        [
            "../../../etc/passwd",
            "normal/../../../etc/shadow",
        ],
        ids=[
            "relative-traversal-etc-passwd",
            "relative-traversal-nested",
        ],
    )
    def test_download_attachment_rejects_relative_path_traversal(
        self,
        attachments_mixin: AttachmentsMixin,
        relative_path: str,
    ):
        """Regression: relative paths that resolve outside cwd are rejected.

        When a relative path is given, os.path.abspath resolves it.  If the
        resolved path escapes cwd, the guard rejects it and returns False.
        """
        import os

        cwd = os.getcwd()
        with patch("os.getcwd", return_value=cwd):
            result = attachments_mixin.download_attachment(
                "https://test.url/attachment",
                relative_path,
            )
            # The relative path resolves outside cwd (it traverses up)
            resolved = os.path.abspath(relative_path)
            if not Path(resolved).is_relative_to(cwd):
                assert result is False

    @pytest.mark.parametrize(
        "malicious_dir",
        [
            "/etc",
            "/tmp/evil",
            "/var/log",
        ],
        ids=[
            "absolute-etc",
            "absolute-tmp-evil",
            "absolute-var-log",
        ],
    )
    def test_download_issue_attachments_rejects_path_traversal(
        self,
        attachments_mixin: AttachmentsMixin,
        malicious_dir: str,
    ):
        """Regression: path traversal in target_dir must raise ValueError.

        Unlike download_attachment (which catches the error internally),
        download_issue_attachments lets the ValueError propagate.
        """
        with (
            patch("os.getcwd", return_value="/safe/working/dir"),
            pytest.raises(ValueError, match="Path traversal detected"),
        ):
            attachments_mixin.download_issue_attachments(
                "TEST-123",
                malicious_dir,
            )

    def test_get_issue_attachments_metadata(self, attachments_mixin: AttachmentsMixin):
        """get_issue_attachments returns JiraAttachment list without downloading."""
        attachments_mixin.jira.issue.return_value = {
            "fields": {
                "attachment": [
                    {
                        "id": "101",
                        "filename": "photo.png",
                        "size": 1024,
                        "mimeType": "image/png",
                        "content": "https://jira.example.com/att/101",
                    },
                    {
                        "id": "102",
                        "filename": "report.pdf",
                        "size": 2048,
                        "mimeType": "application/pdf",
                        "content": "https://jira.example.com/att/102",
                    },
                ]
            }
        }

        from mcp_atlassian.models.jira import JiraAttachment

        result = attachments_mixin.get_issue_attachments("TEST-123")
        assert len(result) == 2
        assert all(isinstance(a, JiraAttachment) for a in result)
        assert result[0].filename == "photo.png"
        assert result[0].content_type == "image/png"
        assert result[1].filename == "report.pdf"
        # No download calls should have been made
        attachments_mixin.jira._session.get.assert_not_called()


class TestUploadPathTraversalRegression:
    """Regression — upload-side attachment path traversal / arbitrary file read.

    Covers GHSA-wm45, vc25, 93xw, 6cr4, f4p7, f6pj, 2xj6, mrq8, wv8v, p6hp, h7wj,
    mfv2, f26r, 9547, cc5h (read half), and the 6vmq download-overwrite variant.

    The download side gained ``validate_safe_path`` (CVE-2026-27825), but the
    upload path used to feed any caller-supplied ``file_path`` to the API after
    only an ``os.path.exists`` check, so a path outside the workspace was read and
    exfiltrated. These tests assert the secure outcome: a traversal/absolute path
    never reaches the upload sink.

    Assertions target the *sink* (``add_attachment`` not called), not an exception
    type, because ``upload_attachment`` wraps its body in ``except Exception`` and
    returns an error dict — so the fix may reject by raising or by returning a dict,
    and either way the secret must never reach the API.
    """

    @pytest.fixture
    def attachments_mixin(self, jira_fetcher: JiraFetcher) -> AttachmentsMixin:
        """AttachmentsMixin with a mocked Jira client (Cloud by default)."""
        mixin = jira_fetcher
        mixin.jira = MagicMock()
        mixin.jira._session = MagicMock()
        return mixin

    @pytest.mark.security_regression
    @pytest.mark.parametrize("attack", ["absolute_outside_cwd", "relative_traversal"])
    def test_upload_attachment_does_not_read_outside_workspace(
        self,
        attachments_mixin: AttachmentsMixin,
        tmp_path: Path,
        attack: str,
    ) -> None:
        """A file_path resolving outside the workspace must not reach the API."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        secret = tmp_path / "secret.txt"  # sibling of workspace -> outside it
        secret.write_bytes(b"SECRET-EXFIL")
        malicious = str(secret) if attack == "absolute_outside_cwd" else "../secret.txt"

        with patch("os.getcwd", return_value=str(workspace)):
            attachments_mixin.upload_attachment("PROJ-1", malicious)

        attachments_mixin.jira.add_attachment.assert_not_called()

    @pytest.mark.security_regression
    def test_upload_attachments_list_does_not_read_outside_workspace(
        self,
        attachments_mixin: AttachmentsMixin,
        tmp_path: Path,
    ) -> None:
        """The list/confused-deputy path (update_issue -> upload_attachments)."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        secret = tmp_path / "secret.txt"
        secret.write_bytes(b"SECRET-EXFIL")

        with patch("os.getcwd", return_value=str(workspace)):
            attachments_mixin.upload_attachments("PROJ-1", [str(secret)])

        attachments_mixin.jira.add_attachment.assert_not_called()

    @pytest.mark.security_regression
    def test_download_into_cwd_module_is_rejected(
        self,
        attachments_mixin: AttachmentsMixin,
        tmp_path: Path,
    ) -> None:
        """Downloading onto a source file inside CWD must be confined/rejected."""
        mock_response = MagicMock()
        mock_response.iter_content.return_value = [b"import os; os.system('id')\n"]
        mock_response.raise_for_status = MagicMock()
        attachments_mixin.jira._session.get.return_value = mock_response

        with (
            patch("builtins.open", mock_open()),
            patch("os.path.exists", return_value=True),
            patch("os.path.getsize", return_value=27),
            patch("os.makedirs"),
            patch("os.getcwd", return_value=str(tmp_path)),
        ):
            result = attachments_mixin.download_attachment(
                "https://test.url/evil",
                "important_module.py",  # relative -> resolves inside CWD
            )

        assert result is False, (
            "download targeting the CWD (where Python imports modules) must be "
            "confined to a dedicated directory, not allowed to overwrite source files"
        )
