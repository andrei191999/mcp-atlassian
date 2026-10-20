"""Tests for the Jira Worklog mixin."""

from unittest.mock import MagicMock, Mock

import pytest

from mcp_atlassian.jira.worklog import WorklogMixin


class TestWorklogMixin:
    """Tests for the WorklogMixin class."""

    @pytest.fixture
    def worklog_mixin(self, jira_client):
        """Create a WorklogMixin instance with mocked dependencies."""
        mixin = WorklogMixin(config=jira_client.config)
        mixin.jira = jira_client.jira

        # Mock methods that are typically provided by other mixins
        mixin._clean_text = MagicMock(side_effect=lambda text: text if text else "")

        return mixin

    def test_parse_time_spent_with_seconds(self, worklog_mixin):
        """D22: 's' unit no longer accepted — raises ValueError."""
        with pytest.raises(ValueError):
            worklog_mixin._parse_time_spent("60s")

    def test_parse_time_spent_with_minutes(self, worklog_mixin):
        """D22: returns validated string, not seconds."""
        assert worklog_mixin._parse_time_spent("1m") == "1m"
        assert worklog_mixin._parse_time_spent("30m") == "30m"

    def test_parse_time_spent_with_hours(self, worklog_mixin):
        """D22: returns validated string."""
        assert worklog_mixin._parse_time_spent("1h") == "1h"
        assert worklog_mixin._parse_time_spent("2h") == "2h"

    def test_parse_time_spent_with_days(self, worklog_mixin):
        """D22: returns validated string."""
        assert worklog_mixin._parse_time_spent("1d") == "1d"
        assert worklog_mixin._parse_time_spent("2d") == "2d"

    def test_parse_time_spent_with_weeks(self, worklog_mixin):
        """D22: returns validated string."""
        assert worklog_mixin._parse_time_spent("1w") == "1w"
        assert worklog_mixin._parse_time_spent("2w") == "2w"

    def test_parse_time_spent_with_mixed_units(self, worklog_mixin):
        """D22: returns validated string for mixed units."""
        assert worklog_mixin._parse_time_spent("1h 30m") == "1h 30m"
        assert worklog_mixin._parse_time_spent("1d 6h") == "1d 6h"
        assert worklog_mixin._parse_time_spent("1w 2d 3h 4m") == "1w 2d 3h 4m"

    def test_parse_time_spent_with_invalid_input(self, worklog_mixin):
        """D22: invalid input raises ValueError (was: defaulted to 60 seconds)."""
        with pytest.raises(ValueError):
            worklog_mixin._parse_time_spent("invalid")

    def test_parse_time_spent_with_numeric_input(self, worklog_mixin):
        """D22: unitless number raises ValueError (was: treated as seconds)."""
        with pytest.raises(ValueError):
            worklog_mixin._parse_time_spent("60")
        with pytest.raises(ValueError):
            worklog_mixin._parse_time_spent("3600")

    def test_get_worklogs_basic(self, worklog_mixin):
        """Test basic functionality of get_worklogs."""
        mock_result = {
            "total": 1,
            "worklogs": [
                {
                    "id": "10001",
                    "comment": "Work item 1",
                    "created": "2024-01-01T10:00:00.000+0000",
                    "updated": "2024-01-01T10:30:00.000+0000",
                    "started": "2024-01-01T09:00:00.000+0000",
                    "timeSpent": "1h",
                    "timeSpentSeconds": 3600,
                    "author": {"displayName": "Test User"},
                }
            ],
        }
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        worklog_mixin.jira.get.return_value = mock_result

        result = worklog_mixin.get_worklogs("TEST-123")

        worklog_mixin.jira.get.assert_called_once_with(
            "https://jira.example.com/rest/api/2/issue/TEST-123/worklog",
            params={"maxResults": 100, "startAt": 0},
        )
        assert len(result) == 1
        assert result[0]["id"] == "10001"
        assert result[0]["comment"] == "Work item 1"
        assert result[0]["time_spent"] == "1h"
        assert result[0]["time_spent_seconds"] == 3600
        assert result[0]["author"] == "Test User"

    def test_get_worklogs_with_multiple_entries(self, worklog_mixin):
        """Test get_worklogs with multiple worklog entries."""
        mock_result = {
            "total": 2,
            "worklogs": [
                {
                    "id": "10001",
                    "comment": "Work item 1",
                    "created": "2024-01-01T10:00:00.000+0000",
                    "timeSpent": "1h",
                    "timeSpentSeconds": 3600,
                    "author": {"displayName": "User 1"},
                },
                {
                    "id": "10002",
                    "comment": "Work item 2",
                    "created": "2024-01-02T10:00:00.000+0000",
                    "timeSpent": "2h",
                    "timeSpentSeconds": 7200,
                    "author": {"displayName": "User 2"},
                },
            ],
        }
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        worklog_mixin.jira.get.return_value = mock_result

        result = worklog_mixin.get_worklogs("TEST-123")

        assert len(result) == 2
        assert result[0]["id"] == "10001"
        assert result[1]["id"] == "10002"
        assert result[0]["time_spent_seconds"] == 3600
        assert result[1]["time_spent_seconds"] == 7200

    def test_get_worklogs_with_missing_fields(self, worklog_mixin):
        """Test get_worklogs with missing fields."""
        mock_result = {
            "total": 1,
            "worklogs": [
                {
                    "id": "10001",
                    # Missing comment
                    "created": "2024-01-01T10:00:00.000+0000",
                    # Missing other fields
                }
            ],
        }
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        worklog_mixin.jira.get.return_value = mock_result

        result = worklog_mixin.get_worklogs("TEST-123")

        assert len(result) == 1
        assert result[0]["id"] == "10001"
        assert result[0]["comment"] == ""
        assert result[0]["time_spent"] == ""
        assert result[0]["time_spent_seconds"] == 0
        assert result[0]["author"] == "Unknown"

    def test_get_worklogs_with_empty_response(self, worklog_mixin):
        """Test get_worklogs with empty response."""
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        worklog_mixin.jira.get.return_value = {"total": 0, "worklogs": []}

        result = worklog_mixin.get_worklogs("TEST-123")

        assert isinstance(result, list)
        assert len(result) == 0

    def test_get_worklogs_paginates_multiple_pages(self, worklog_mixin):
        """Test that get_worklogs fetches all pages when total exceeds page size."""
        page1 = {
            "total": 3,
            "worklogs": [
                {
                    "id": "1",
                    "timeSpent": "1h",
                    "timeSpentSeconds": 3600,
                    "author": {"displayName": "U"},
                },
                {
                    "id": "2",
                    "timeSpent": "1h",
                    "timeSpentSeconds": 3600,
                    "author": {"displayName": "U"},
                },
            ],
        }
        page2 = {
            "total": 3,
            "worklogs": [
                {
                    "id": "3",
                    "timeSpent": "1h",
                    "timeSpentSeconds": 3600,
                    "author": {"displayName": "U"},
                },
            ],
        }
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        worklog_mixin.jira.get.side_effect = [page1, page2]

        result = worklog_mixin.get_worklogs("TEST-123")

        assert len(result) == 3
        assert worklog_mixin.jira.get.call_count == 2

    def test_get_worklogs_with_error(self, worklog_mixin):
        """Test get_worklogs error handling."""
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        worklog_mixin.jira.get.side_effect = Exception("Worklog fetch error")

        with pytest.raises(
            Exception, match="Error getting worklogs: Worklog fetch error"
        ):
            worklog_mixin.get_worklogs("TEST-123")

    def test_add_worklog_basic(self, worklog_mixin):
        """Test basic functionality of add_worklog."""
        # Setup mock response
        mock_result = {
            "id": "10001",
            "comment": "Added work",
            "created": "2024-01-01T10:00:00.000+0000",
            "updated": "2024-01-01T10:00:00.000+0000",
            "started": "2024-01-01T09:00:00.000+0000",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
            "author": {"displayName": "Test User"},
        }
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        # Mock _markdown_to_jira to return plain string (v2 path)
        worklog_mixin._markdown_to_jira = MagicMock(return_value="Added work")

        # Call the method
        result = worklog_mixin.add_worklog("TEST-123", "1h", comment="Added work")

        # Verify
        worklog_mixin.jira.resource_url.assert_called_once_with("issue")
        worklog_mixin.jira.post.assert_called_once()
        assert result["id"] == "10001"
        assert result["comment"] == "Added work"
        assert result["time_spent"] == "1h"
        assert result["time_spent_seconds"] == 3600
        assert result["author"] == "Test User"
        assert result["original_estimate_updated"] is False
        assert result["remaining_estimate_updated"] is False

    def test_add_worklog_with_original_estimate(self, worklog_mixin):
        """Test add_worklog with original estimate update."""
        # Setup mocks
        mock_result = {
            "id": "10001",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
        }
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        # Call the method
        result = worklog_mixin.add_worklog("TEST-123", "1h", original_estimate="4h")

        # Verify
        worklog_mixin.jira.edit_issue.assert_called_once_with(
            issue_id_or_key="TEST-123",
            fields={"timetracking": {"originalEstimate": "4h"}},
        )
        assert result["original_estimate_updated"] is True

    def test_add_worklog_with_remaining_estimate(self, worklog_mixin):
        """Test add_worklog with remaining estimate update."""
        # Setup mocks
        mock_result = {
            "id": "10001",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
        }
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        # Call the method
        result = worklog_mixin.add_worklog("TEST-123", "1h", remaining_estimate="3h")

        # Verify post call has correct parameters
        call_args = worklog_mixin.jira.post.call_args
        assert call_args is not None
        args, kwargs = call_args

        # Check that adjustEstimate=new and newEstimate=3h are in params
        assert "params" in kwargs
        assert kwargs["params"]["adjustEstimate"] == "new"
        assert kwargs["params"]["newEstimate"] == "3h"

        assert result["remaining_estimate_updated"] is True

    def test_add_worklog_with_started_time(self, worklog_mixin):
        """Test add_worklog with started time."""
        # Setup mocks
        mock_result = {
            "id": "10001",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
        }
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        # Setup started time
        started_time = "2024-01-01T09:00:00.000+0000"

        # Call the method
        worklog_mixin.add_worklog("TEST-123", "1h", started=started_time)

        # Verify worklog data contains started time
        call_args = worklog_mixin.jira.post.call_args
        assert call_args is not None
        args, kwargs = call_args

        assert "data" in kwargs
        assert kwargs["data"]["started"] == started_time

    def test_add_worklog_with_markdown_to_jira_available(self, worklog_mixin):
        """Test add_worklog with _markdown_to_jira conversion."""
        # Setup mocks
        mock_result = {
            "id": "10001",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
        }
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        # Add _markdown_to_jira method
        worklog_mixin._markdown_to_jira = MagicMock(return_value="Converted comment")

        # Call the method
        worklog_mixin.add_worklog("TEST-123", "1h", comment="**Markdown** comment")

        # Verify _markdown_to_jira was called
        worklog_mixin._markdown_to_jira.assert_called_once_with("**Markdown** comment")

        # Verify converted comment was used
        call_args = worklog_mixin.jira.post.call_args
        assert call_args is not None
        args, kwargs = call_args

        assert "data" in kwargs
        assert kwargs["data"]["comment"] == "Converted comment"

    def test_add_worklog_with_error(self, worklog_mixin):
        """Test add_worklog error handling."""
        # Setup mock to raise exception
        worklog_mixin.jira.post.side_effect = Exception("Worklog add error")
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        # Call the method and verify exception
        with pytest.raises(Exception, match="Error adding worklog: Worklog add error"):
            worklog_mixin.add_worklog("TEST-123", "1h")

    def test_add_worklog_with_original_estimate_error(self, worklog_mixin):
        """Test add_worklog with original estimate update error."""
        # Setup mocks
        mock_result = {
            "id": "10001",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
        }
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        # Make edit_issue raise an exception
        worklog_mixin.jira.edit_issue.side_effect = Exception("Estimate update error")

        # Call the method - should continue despite estimate update error
        result = worklog_mixin.add_worklog("TEST-123", "1h", original_estimate="4h")

        # Verify post was still called (worklog added despite estimate error)
        worklog_mixin.jira.post.assert_called_once()
        assert result["original_estimate_updated"] is False

    # --- ADF routing tests (Cloud v3 vs Server/DC v2) ---

    @pytest.fixture
    def server_worklog_mixin(self, jira_config_factory):
        """Create a WorklogMixin configured for Server/DC."""
        config = jira_config_factory(url="https://jira.example.com")
        mixin = WorklogMixin(config=config)
        mixin.jira = MagicMock()
        mixin._clean_text = MagicMock(side_effect=lambda text: text if text else "")
        mixin._markdown_to_jira = MagicMock(return_value="wiki markup comment")
        return mixin

    def test_add_worklog_cloud_adf_uses_v3_api(self, worklog_mixin):
        """Cloud + ADF dict comment routes through _post_api3."""
        adf_comment = {
            "type": "doc",
            "version": 1,
            "content": [],
        }
        mock_result = {
            "id": "10001",
            "comment": adf_comment,
            "created": "2024-01-01T10:00:00.000+0000",
            "updated": "2024-01-01T10:00:00.000+0000",
            "started": "2024-01-01T09:00:00.000+0000",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
            "author": {"displayName": "Test User"},
        }
        worklog_mixin._markdown_to_jira = Mock(return_value=adf_comment)
        worklog_mixin._post_api3 = Mock(return_value=mock_result)

        result = worklog_mixin.add_worklog("TEST-123", "1h", comment="test")

        worklog_mixin._post_api3.assert_called_once_with(
            "issue/TEST-123/worklog",
            data={
                "timeSpent": "1h",  # D22: string, not timeSpentSeconds
                "comment": adf_comment,
            },
            params=None,
        )
        worklog_mixin.jira.post.assert_not_called()
        assert result["id"] == "10001"

    def test_add_worklog_cloud_adf_with_remaining_estimate(self, worklog_mixin):
        """Cloud + ADF + remaining_estimate passes params to v3."""
        adf_comment = {
            "type": "doc",
            "version": 1,
            "content": [],
        }
        mock_result = {
            "id": "10002",
            "comment": adf_comment,
            "created": "2024-01-01T10:00:00.000+0000",
            "updated": "2024-01-01T10:00:00.000+0000",
            "started": "2024-01-01T09:00:00.000+0000",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
            "author": {"displayName": "Test User"},
        }
        worklog_mixin._markdown_to_jira = Mock(return_value=adf_comment)
        worklog_mixin._post_api3 = Mock(return_value=mock_result)

        result = worklog_mixin.add_worklog(
            "TEST-123",
            "1h",
            comment="test",
            remaining_estimate="3h",
        )

        worklog_mixin._post_api3.assert_called_once_with(
            "issue/TEST-123/worklog",
            data={
                "timeSpent": "1h",  # D22: string, not timeSpentSeconds
                "comment": adf_comment,
            },
            params={
                "adjustEstimate": "new",
                "newEstimate": "3h",
            },
        )
        assert result["remaining_estimate_updated"] is True

    def test_add_worklog_server_uses_v2_api(self, server_worklog_mixin):
        """Server/DC + wiki string routes through jira.post (v2)."""
        mock_result = {
            "id": "10003",
            "comment": "wiki markup comment",
            "created": "2024-01-01T10:00:00.000+0000",
            "updated": "2024-01-01T10:00:00.000+0000",
            "started": "2024-01-01T09:00:00.000+0000",
            "timeSpent": "1h",
            "timeSpentSeconds": 3600,
            "author": {"displayName": "Test User"},
        }
        server_worklog_mixin.jira.post.return_value = mock_result
        server_worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )
        server_worklog_mixin._post_api3 = Mock()

        result = server_worklog_mixin.add_worklog("TEST-123", "1h", comment="test")

        server_worklog_mixin.jira.post.assert_called_once()
        server_worklog_mixin.jira.resource_url.assert_called_with("issue")
        server_worklog_mixin._post_api3.assert_not_called()
        assert result["id"] == "10003"

    # D22 tests

    def test_time_spent_sent_as_string(self, worklog_mixin):
        """D22: add_worklog posts timeSpent as a string, not timeSpentSeconds."""
        mock_result = {
            "id": "10001",
            "timeSpent": "1h 30m",
            "timeSpentSeconds": 5400,
        }
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        worklog_mixin.add_worklog("TEST-123", "1h 30m")

        call_data = worklog_mixin.jira.post.call_args[1]["data"]
        assert call_data.get("timeSpent") == "1h 30m", (
            f"Expected timeSpent='1h 30m'; got {call_data}"
        )
        assert "timeSpentSeconds" not in call_data

    def test_decimal_rejected(self, worklog_mixin):
        """D22: '1.5h' raises ValueError — must use whole units like '1h 30m'."""
        with pytest.raises(ValueError, match="whole unit|1h 30m"):
            worklog_mixin._parse_time_spent("1.5h")

    def test_unitless_rejected(self, worklog_mixin):
        """D22: bare number '90' raises ValueError."""
        with pytest.raises(ValueError, match="whole unit|unit"):
            worklog_mixin._parse_time_spent("90")

    def test_garbage_rejected(self, worklog_mixin):
        """D22: non-parseable string raises ValueError (was 60 seconds)."""
        with pytest.raises(ValueError):
            worklog_mixin._parse_time_spent("soon")

    def test_started_normalised(self, worklog_mixin):
        """D22: 'started' ISO string is normalised to Jira's expected format."""
        mock_result = {"id": "10001", "timeSpent": "1h", "timeSpentSeconds": 3600}
        worklog_mixin.jira.post.return_value = mock_result
        worklog_mixin.jira.resource_url.return_value = (
            "https://jira.example.com/rest/api/2/issue"
        )

        worklog_mixin.add_worklog(
            "TEST-123", "1h", started="2026-10-20T09:00:00+03:00"
        )

        call_data = worklog_mixin.jira.post.call_args[1]["data"]
        started_sent = call_data.get("started", "")
        # D22: Jira format is yyyy-MM-ddTHH:mm:ss.SSS±HHMM
        assert started_sent == "2026-10-20T09:00:00.000+0300", (
            f"Expected exact Jira-format started; got {started_sent!r}"
        )
