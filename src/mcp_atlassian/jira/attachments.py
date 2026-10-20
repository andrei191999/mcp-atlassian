"""Attachment operations for Jira API."""

import logging
import mimetypes
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

import requests

from ..models.jira import JiraAttachment
from ..utils.io import validate_safe_path
from ..utils.media import ATTACHMENT_MAX_BYTES
from ..utils.strict import raise_if_strict
from .client import JiraClient
from .protocols import AttachmentsOperationsProto

# Configure logging
logger = logging.getLogger("mcp-jira")

# Default size cap for save_issue_attachments (50 MB).
_SAVE_DEFAULT_MAX_BYTES = 50 * 1024 * 1024
_SAVE_MAX_BYTES_ENV = "JIRA_SAVE_ATTACHMENTS_MAX_BYTES"

# Characters Windows forbids in file names (also replaced on POSIX for portability).
_UNSAFE_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Windows reserved device names (case-insensitive, with optional extension).
# Includes superscript digit variants (¹²³ = \xb9\xb2\xb3) for completeness.
_WIN_RESERVED = re.compile(
    r"^(CON|PRN|AUX|NUL|COM[\d\xb9\xb2\xb3]|LPT[\d\xb9\xb2\xb3])([\. ].*|$)",
    re.IGNORECASE,
)
DEFAULT_ATTACHMENTS_DIR = ".jira-attachments"
# Keep full paths under this to stay clear of Windows MAX_PATH (260).
_MAX_PATH_LENGTH = 240


def _save_max_bytes() -> int:
    """Return the per-file byte cap, from env or the 50 MB default."""
    raw = os.environ.get(_SAVE_MAX_BYTES_ENV, "")
    try:
        return int(raw) if raw.strip() else _SAVE_DEFAULT_MAX_BYTES
    except ValueError:
        return _SAVE_DEFAULT_MAX_BYTES


def _apply_reserved_prefix(base: str) -> str:
    """Prepend '_' when *base* is a Windows reserved device name."""
    stem, ext = os.path.splitext(base)
    # Strip trailing spaces/dots from stem before checking (reserved names match these)
    clean_stem = stem.rstrip(". ")
    if _WIN_RESERVED.match(clean_stem + ext):
        return "_" + base
    return base


def _safe_filename(name: str, target_dir: Path) -> str:
    """Reduce a Jira-supplied filename to a safe, portable path component.

    Steps (in order):
    1. Take basename only (no path traversal)
    2. Replace Windows-illegal chars with '_'
    3. Strip leading/trailing spaces and trailing dots
    4. Truncate stem so full path fits in _MAX_PATH_LENGTH
    5. Re-check reserved names on the FINAL (post-truncation) stem
    """
    base = Path(name.replace("\\", "/")).name
    base = _UNSAFE_FILENAME_CHARS.sub("_", base).strip().rstrip(".") or "attachment"
    # Truncate
    prefix = str(target_dir) + os.sep
    stem, ext = os.path.splitext(base)
    max_stem = _MAX_PATH_LENGTH - len(prefix) - len(ext)
    if max_stem < 1:
        max_stem = 1
    if len(stem) > max_stem:
        stem = stem[:max_stem]
    # Strip trailing dots/spaces that truncation may have exposed, then fall back.
    stem = stem.rstrip(" .") or "attachment"
    # Re-check reserved names on the final name (truncation may expose a reserved stem)
    final = stem + ext
    final = _apply_reserved_prefix(final)
    return final


def _check_no_symlinks_in_chain(cwd: Path, target: Path) -> None:
    """Raise ValueError if any LEXICAL component from *cwd* to *target* is a symlink.

    Walks the unresolved path so that symlinks resolved away by Path.resolve()
    are still caught.  The caller is responsible for ensuring *target* is
    lexically within *cwd* (via the normcase containment check) BEFORE calling
    this helper; if it is not, we return without checking.
    On Windows, also rejects reparse points (FILE_ATTRIBUTE_REPARSE_POINT = 0x400).
    """
    # Walk the unresolved path — realpath would erase in-cwd symlinks before we inspect
    try:
        rel = target.relative_to(cwd)
    except ValueError:
        # target is not lexically under cwd — lexical containment check should have
        # rejected it already; nothing to walk here.
        return
    current = cwd
    for part in rel.parts:
        current = current / part
        try:
            st = os.lstat(current)
        except OSError:
            break  # path doesn't exist yet — nothing to reject
        if os.path.islink(current):
            msg = f"Symlink detected in path chain: {current}"
            raise ValueError(msg)
        if sys.platform == "win32":
            reparse_flag = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
            if st.st_file_attributes & reparse_flag:
                msg = f"Reparse point (junction/symlink) detected: {current}"
                raise ValueError(msg)


def _check_dir_safe(directory: Path, cwd: Path) -> None:
    """Re-resolve *directory* and raise ValueError if outside *cwd* or equal to it.

    Also rejects any symlink or Windows reparse point in the path chain between
    *cwd* and *directory* to guard against post-check path swaps.

    Residual race: an ancestor created AFTER this check but BEFORE the write can
    still redirect it. Full handle-anchored writes are out of scope for this tool.
    """
    resolved = directory.resolve()
    if resolved == cwd:
        raise ValueError(
            "Refusing to save into the working-directory root; use a subdirectory"
        )
    if not str(resolved).startswith(str(cwd) + os.sep):
        msg = f"Path traversal detected: {directory} resolves outside {cwd}"
        raise ValueError(msg)
    # Walk the LEXICAL path first (before resolving) so in-cwd symlinks are caught.
    _check_no_symlinks_in_chain(cwd, directory)


def _publish_no_overwrite(tmp: str, dest: Path) -> None:
    """Move *tmp* to *dest* without overwriting; raises FileExistsError on collision."""
    if sys.platform == "win32":
        # os.rename on Windows raises FileExistsError when dest already exists.
        os.rename(tmp, dest)
    else:
        # POSIX os.rename silently overwrites; os.link is atomic and non-overwriting.
        os.link(tmp, dest)
        os.unlink(tmp)


def _unique_path(directory: Path, name: str) -> Path:
    """Return directory/name, or 'stem (N).ext' when that already exists."""
    candidate = directory / name
    if not os.path.lexists(candidate):
        return candidate
    stem, ext = os.path.splitext(name)
    n = 1
    while os.path.lexists(directory / f"{stem} ({n}){ext}"):
        n += 1
    return directory / f"{stem} ({n}){ext}"


def _stream_to_path(
    url: str,
    dest: Path,
    session: Any,
    max_bytes: int,
    cwd: Path,
) -> tuple[Path | None, str | None]:
    """Stream *url* to *dest* exclusively, without overwriting.

    Uses mkstemp for exclusive temp-file creation and a no-overwrite publish.
    Re-resolves the destination directory before and after writing.

    Returns ``(actual_path, None)`` on success or ``(None, reason)`` on failure.
    The actual path may differ from dest when a collision was resolved.
    """
    dest_dir = dest.parent
    tmp_fd: int | None = None
    tmp_path: str | None = None
    # Saved (st_dev, st_ino) for owned-file verification before cleanup.
    tmp_dev: int = -1
    tmp_ino: int = -1
    try:
        # Re-resolve the destination directory before opening any file.
        _check_dir_safe(dest_dir, cwd)
        dest_dir.mkdir(parents=True, exist_ok=True)

        # Exclusive temp file (O_CREAT|O_EXCL) — never truncates an existing file.
        tmp_fd, tmp_path = tempfile.mkstemp(dir=dest_dir, suffix=".part")
        # Record inode before transferring fd ownership, so cleanup can verify.
        try:
            _st = os.fstat(tmp_fd)
            tmp_dev, tmp_ino = _st.st_dev, _st.st_ino
        except OSError:
            pass

        resp = session.get(url, stream=True)
        resp.raise_for_status()
        written = 0
        with os.fdopen(tmp_fd, "wb") as fh:
            tmp_fd = None  # ownership transferred to fh
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    written += len(chunk)
                    if written > max_bytes:
                        return None, f"exceeded size cap of {max_bytes} bytes"
                    fh.write(chunk)

        # Re-resolve before publish to catch any path-swap between check and write.
        _check_dir_safe(dest_dir, cwd)

        # Non-overwriting publish; retry with next unique name on collision.
        for _attempt in range(10):
            try:
                _publish_no_overwrite(tmp_path, dest)
                tmp_path = None  # ownership transferred, no cleanup needed
                return dest, None
            except (FileExistsError, PermissionError):
                dest = _unique_path(dest_dir, dest.name)
        return None, "could not find a unique destination after 10 attempts"
    except requests.HTTPError as exc:
        resp_obj = exc.response
        if resp_obj is not None:
            reason = f"HTTP {resp_obj.status_code}"
        else:
            reason = str(exc) or "HTTPError"
    except OSError as exc:
        reason = str(exc)
    except ValueError:
        raise  # re-raise path-safety errors as-is
    except Exception as exc:  # noqa: BLE001
        reason = str(exc)
    finally:
        if tmp_fd is not None:
            try:
                os.close(tmp_fd)
            except OSError:
                pass
        if tmp_path is not None:
            # Only remove the temp file if we still own it (compare inodes).
            try:
                _path_st = os.lstat(tmp_path)
                if (tmp_ino != -1
                        and _path_st.st_ino == tmp_ino
                        and _path_st.st_dev == tmp_dev):
                    os.remove(tmp_path)
            except OSError:
                pass
    return None, reason


class AttachmentsMixin(JiraClient, AttachmentsOperationsProto):
    """Mixin for Jira attachment operations."""

    def download_attachment(self, url: str, target_path: str) -> bool:
        """
        Download a Jira attachment to the specified path.

        Args:
            url: The URL of the attachment to download
            target_path: The path where the attachment should be saved

        Returns:
            True if successful, False otherwise
        """
        if not url:
            logger.error("No URL provided for attachment download")
            return False

        try:
            # Convert to absolute path if relative
            if not os.path.isabs(target_path):
                target_path = os.path.abspath(target_path)

            # Guard against path traversal (resolves symlinks)
            validate_safe_path(target_path)

            # Do not write into the working-directory root itself: that is where
            # Python resolves imports first, so a download landing there could
            # overwrite an importable module and gain code execution (GHSA-6vmq).
            # Attachments must be saved into a subdirectory.
            resolved = Path(target_path).resolve()
            if resolved.parent == Path(os.getcwd()).resolve():
                logger.error(
                    f"Refusing to download into the working-directory root: {target_path}"
                )
                return False

            logger.info(f"Downloading attachment from {url} to {target_path}")

            # Create the directory if it doesn't exist
            os.makedirs(os.path.dirname(target_path), exist_ok=True)

            # Use the Jira session to download the file
            response = self.jira._session.get(url, stream=True)
            response.raise_for_status()

            # Write the file to disk
            with open(target_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)

            # Verify the file was created
            if os.path.exists(target_path):
                file_size = os.path.getsize(target_path)
                logger.info(
                    f"Successfully downloaded attachment to {target_path} (size: {file_size} bytes)"
                )
                return True
            else:
                logger.error(f"File was not created at {target_path}")
                return False

        except Exception as e:
            logger.error(f"Error downloading attachment: {str(e)}")
            return False

    def fetch_attachment_content(self, url: str) -> bytes | None:
        """
        Fetch attachment content into memory.

        Args:
            url: The URL of the attachment to download

        Returns:
            The raw bytes of the attachment, or None on failure
        """
        if not url:
            logger.error("No URL provided for attachment fetch")
            return None

        try:
            logger.info(f"Fetching attachment from {url}")
            response = self.jira._session.get(url, stream=True)
            response.raise_for_status()

            chunks: list[bytes] = []
            for chunk in response.iter_content(chunk_size=8192):
                chunks.append(chunk)

            data = b"".join(chunks)
            logger.info(
                f"Successfully fetched attachment from {url} (size: {len(data)} bytes)"
            )
            return data

        except Exception as e:
            logger.error(f"Error fetching attachment: {str(e)}")
            return None

    def get_issue_attachments(self, issue_key: str) -> list[JiraAttachment]:
        """Return attachment metadata for a Jira issue without downloading.

        Args:
            issue_key: The Jira issue key (e.g., 'PROJ-123').

        Returns:
            A list of JiraAttachment instances.
        """
        logger.info(f"Fetching attachment metadata for {issue_key}")
        issue_data = self.jira.issue(issue_key, fields="attachment")

        if not isinstance(issue_data, dict):
            msg = f"Unexpected return value type from `jira.issue`: {type(issue_data)}"
            logger.error(msg)
            raise TypeError(msg)

        if "fields" not in issue_data:
            msg = f"Issue {issue_key}: response missing 'fields' key"
            logger.error(msg)
            raise_if_strict(RuntimeError(msg))
            return []

        attachment_data = issue_data.get("fields", {}).get("attachment", [])
        return [
            JiraAttachment.from_api_response(item)
            for item in attachment_data
            if isinstance(item, dict)
        ]

    def get_issue_attachment_contents(self, issue_key: str) -> dict[str, Any]:
        """
        Fetch all attachment contents for a Jira issue into memory.

        Unlike download_issue_attachments, this method does not write to
        the filesystem.  Each attachment is returned as raw bytes so the
        caller (e.g. the MCP server layer) can serialise them however it
        needs (base64 embedded resources, etc.).

        Args:
            issue_key: The Jira issue key (e.g., 'PROJ-123')

        Returns:
            A dictionary with:
                success (bool)
                issue_key (str)
                total (int)
                attachments (list[dict]): each dict has 'filename',
                    'content_type', 'size', and 'data' (bytes)
                failed (list[dict]): each dict has 'filename' and 'error'
        """
        logger.info(f"Fetching attachment contents for {issue_key}")

        issue_data = self.jira.issue(issue_key, fields="attachment")

        if not isinstance(issue_data, dict):
            msg = f"Unexpected return value type from `jira.issue`: {type(issue_data)}"
            logger.error(msg)
            raise TypeError(msg)

        if "fields" not in issue_data:
            logger.error(f"Could not retrieve issue {issue_key}")
            return {
                "success": False,
                "error": f"Could not retrieve issue {issue_key}",
            }

        attachment_data = issue_data.get("fields", {}).get("attachment", [])

        if not attachment_data:
            return {
                "success": True,
                "message": f"No attachments found for issue {issue_key}",
                "attachments": [],
                "failed": [],
            }

        attachments: list[JiraAttachment] = []
        for item in attachment_data:
            if isinstance(item, dict):
                attachments.append(JiraAttachment.from_api_response(item))

        if not attachments:
            return {
                "success": True,
                "message": f"No attachments found for issue {issue_key}",
                "attachments": [],
                "failed": [],
            }

        fetched: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []

        for attachment in attachments:
            if not attachment.url:
                logger.warning(f"No URL for attachment {attachment.filename}")
                failed.append(
                    {"filename": attachment.filename, "error": "No URL available"}
                )
                continue

            if attachment.size > ATTACHMENT_MAX_BYTES:
                logger.warning(
                    f"Skipping attachment {attachment.filename}: "
                    f"{attachment.size} bytes exceeds 50 MB limit"
                )
                failed.append(
                    {
                        "filename": attachment.filename,
                        "error": (
                            f"Attachment '{attachment.filename}' is "
                            f"{attachment.size} bytes which exceeds "
                            "the 50 MB inline limit. Retrieve it "
                            "directly from Jira."
                        ),
                    }
                )
                continue

            data = self.fetch_attachment_content(attachment.url)
            if data is not None:
                content_type = (
                    attachment.content_type
                    or mimetypes.guess_type(attachment.filename)[0]
                    or "application/octet-stream"
                )
                fetched.append(
                    {
                        "filename": attachment.filename,
                        "content_type": content_type,
                        "size": len(data),
                        "data": data,
                    }
                )
            else:
                failed.append(
                    {"filename": attachment.filename, "error": "Fetch failed"}
                )

        return {
            "success": True,
            "issue_key": issue_key,
            "total": len(attachments),
            "attachments": fetched,
            "failed": failed,
        }

    def download_issue_attachments(
        self, issue_key: str, target_dir: str
    ) -> dict[str, Any]:
        """
        Download all attachments for a Jira issue.

        Args:
            issue_key: The Jira issue key (e.g., 'PROJ-123')
            target_dir: The directory where attachments should be saved

        Returns:
            A dictionary with download results
        """
        # Convert to absolute path if relative
        if not os.path.isabs(target_dir):
            target_dir = os.path.abspath(target_dir)

        # Guard against path traversal (resolves symlinks)
        validate_safe_path(target_dir)

        logger.info(
            f"Downloading attachments for {issue_key} to directory: {target_dir}"
        )

        # Create the target directory if it doesn't exist
        target_path = Path(target_dir)
        target_path.mkdir(parents=True, exist_ok=True)

        # Get the issue with attachments
        logger.info(f"Fetching issue {issue_key} with attachments")
        issue_data = self.jira.issue(issue_key, fields="attachment")

        if not isinstance(issue_data, dict):
            msg = f"Unexpected return value type from `jira.issue`: {type(issue_data)}"
            logger.error(msg)
            raise TypeError(msg)

        if "fields" not in issue_data:
            logger.error(f"Could not retrieve issue {issue_key}")
            return {"success": False, "error": f"Could not retrieve issue {issue_key}"}

        # Process attachments
        attachments = []
        results = []

        # Extract attachments from the API response
        attachment_data = issue_data.get("fields", {}).get("attachment", [])

        if not attachment_data:
            return {
                "success": True,
                "message": f"No attachments found for issue {issue_key}",
                "downloaded": [],
                "failed": [],
            }

        # Create JiraAttachment objects for each attachment
        for attachment in attachment_data:
            if isinstance(attachment, dict):
                attachments.append(JiraAttachment.from_api_response(attachment))

        # Download each attachment
        downloaded = []
        failed = []

        for attachment in attachments:
            if not attachment.url:
                logger.warning(f"No URL for attachment {attachment.filename}")
                failed.append(
                    {"filename": attachment.filename, "error": "No URL available"}
                )
                continue

            # Create a safe filename
            safe_filename = Path(attachment.filename).name
            file_path = target_path / safe_filename

            # Download the attachment
            success = self.download_attachment(attachment.url, str(file_path))

            if success:
                downloaded.append(
                    {
                        "filename": attachment.filename,
                        "path": str(file_path),
                        "size": attachment.size,
                    }
                )
            else:
                failed.append(
                    {"filename": attachment.filename, "error": "Download failed"}
                )

        return {
            "success": True,
            "issue_key": issue_key,
            "total": len(attachments),
            "downloaded": downloaded,
            "failed": failed,
        }

    def save_issue_attachments(
        self,
        issue_key: str,
        target_dir: str | None = None,
        filenames: list[str] | None = None,
    ) -> dict[str, Any]:
        """Save (optionally a subset of) an issue's attachments to disk.

        Never overwrites: a name clash is saved as ``name (1).ext`` etc.
        Returns only metadata (no file content).

        Raises:
            ValueError: target_dir escapes the working directory or is the cwd root.
        """
        _issue_key_re = re.compile(r"^[A-Za-z][A-Za-z0-9_]*-\d+$")
        if not _issue_key_re.match(issue_key):
            msg = f"Invalid issue key: {issue_key!r}"
            raise ValueError(msg)

        cwd = Path(os.getcwd()).resolve()
        if target_dir:
            lexical = Path(os.path.normpath(os.path.abspath(target_dir)))
        else:
            # normpath resolves '..', preventing issue_key path traversal
            lexical = Path(os.path.normpath(cwd / DEFAULT_ATTACHMENTS_DIR / issue_key))

        # Lexical containment: path must start with cwd (rejects external junctions).
        _lex_str = os.path.normcase(str(lexical))
        _cwd_str = os.path.normcase(str(cwd))
        if not _lex_str.startswith(_cwd_str + os.sep):
            msg = f"Path traversal: {lexical} is not lexically within {cwd}"
            raise ValueError(msg)

        # Symlink/junction chain check on the LEXICAL (unresolved) path,
        # before validate_safe_path resolves symlinks away.
        _check_no_symlinks_in_chain(cwd, lexical)

        # Containment and traversal check via resolve; raises ValueError if outside cwd.
        validate_safe_path(lexical)

        target = lexical  # keep unresolved; _stream_to_path re-checks at write time
        if target.resolve() == cwd:
            raise ValueError(
                "Refusing to save into the working-directory root; use a subdirectory"
            )

        max_bytes = _save_max_bytes()
        attachments = self.get_issue_attachments(issue_key)
        wanted = set(filenames) if filenames else None
        saved: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        failed: list[dict[str, str]] = []
        available: list[dict[str, Any]] | None = None

        if wanted is not None:
            present = {a.filename for a in attachments}
            missing = sorted(wanted - present)
            for n in missing:
                skipped.append({"filename": n, "reason": "not found on issue"})
            if missing:
                available = [
                    {"filename": a.filename, "size": a.size} for a in attachments
                ]

        for att in attachments:
            if wanted is not None and att.filename not in wanted:
                continue
            if not att.url:
                failed.append({"filename": att.filename, "error": "No URL available"})
                continue
            if att.size > max_bytes:
                skipped.append(
                    {
                        "filename": att.filename,
                        "reason": f"too large ({att.size} bytes > {max_bytes} cap)",
                    }
                )
                continue
            safe_name = _safe_filename(att.filename, target)
            dest = _unique_path(target, safe_name)
            actual, reason = _stream_to_path(
                att.url, dest, self.jira._session, max_bytes, cwd
            )
            if actual is None:
                failed.append({
                    "filename": att.filename,
                    "error": reason or "Download failed",
                })
                continue
            entry: dict[str, Any] = {
                "filename": actual.name,
                "path": str(actual),
                "size": actual.stat().st_size,
            }
            orig = att.filename
            if actual.name != orig:
                entry["renamed_from"] = orig
            saved.append(entry)

        result: dict[str, Any] = {
            "issue_key": issue_key,
            "saved": saved,
            "skipped": skipped,
            "failed": failed,
        }
        if available is not None:
            result["available"] = available
        return result

    def upload_attachment(self, issue_key: str, file_path: str) -> dict[str, Any]:
        """
        Upload a single attachment to a Jira issue.

        Args:
            issue_key: The Jira issue key (e.g., 'PROJ-123')
            file_path: The path to the file to upload

        Returns:
            A dictionary with upload result information
        """
        if not issue_key:
            logger.error("No issue key provided for attachment upload")
            return {"success": False, "error": "No issue key provided"}

        if not file_path:
            logger.error("No file path provided for attachment upload")
            return {"success": False, "error": "No file path provided"}

        try:
            # Confine the upload source to the workspace before it is read: reject
            # traversal/absolute paths that escape CWD (arbitrary file read /
            # exfiltration via a caller-supplied file_path).
            file_path = str(validate_safe_path(file_path))

            # Check if file exists
            if not os.path.exists(file_path):
                logger.error(f"File not found: {file_path}")
                return {"success": False, "error": f"File not found: {file_path}"}

            logger.info(f"Uploading attachment from {file_path} to issue {issue_key}")

            # Use the Jira API to upload the file
            filename = os.path.basename(file_path)
            with open(file_path, "rb") as file:
                attachment = self.jira.add_attachment(
                    issue_key=issue_key, filename=file_path
                )

            if attachment:
                file_size = os.path.getsize(file_path)
                logger.info(
                    f"Successfully uploaded attachment {filename} to {issue_key} (size: {file_size} bytes)"
                )
                return {
                    "success": True,
                    "issue_key": issue_key,
                    "filename": filename,
                    "size": file_size,
                    "id": attachment.get("id")
                    if isinstance(attachment, dict)
                    else None,
                }
            else:
                logger.error(f"Failed to upload attachment {filename} to {issue_key}")
                return {
                    "success": False,
                    "error": f"Failed to upload attachment {filename} to {issue_key}",
                }

        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error uploading attachment: {error_msg}")
            return {"success": False, "error": error_msg}

    def upload_attachments(
        self, issue_key: str, file_paths: list[str]
    ) -> dict[str, Any]:
        """
        Upload multiple attachments to a Jira issue.

        Args:
            issue_key: The Jira issue key (e.g., 'PROJ-123')
            file_paths: List of paths to files to upload

        Returns:
            A dictionary with upload results
        """
        if not issue_key:
            logger.error("No issue key provided for attachment upload")
            return {"success": False, "error": "No issue key provided"}

        if not file_paths:
            logger.error("No file paths provided for attachment upload")
            return {"success": False, "error": "No file paths provided"}

        logger.info(f"Uploading {len(file_paths)} attachments to issue {issue_key}")

        # Upload each attachment
        uploaded = []
        failed = []

        for file_path in file_paths:
            result = self.upload_attachment(issue_key, file_path)

            if result.get("success"):
                uploaded.append(
                    {
                        "filename": result.get("filename"),
                        "size": result.get("size"),
                        "id": result.get("id"),
                    }
                )
            else:
                failed.append(
                    {
                        "filename": os.path.basename(file_path),
                        "error": result.get("error"),
                    }
                )

        return {
            "success": True,
            "issue_key": issue_key,
            "total": len(file_paths),
            "uploaded": uploaded,
            "failed": failed,
        }
