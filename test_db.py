"""
tests/test_db.py - Unit tests for db.py helpers.

Run with:  python -m pytest tests/ -v
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# validate_query
# ---------------------------------------------------------------------------

class TestValidateQuery:
    """Tests for the validate_query guard function."""

    def test_empty_query_raises(self):
        from db import validate_query
        with pytest.raises(ValueError, match="must not be empty"):
            validate_query("")

    def test_whitespace_only_raises(self):
        from db import validate_query
        with pytest.raises(ValueError, match="must not be empty"):
            validate_query("   ")

    @pytest.mark.parametrize("keyword", [
        "DROP", "DELETE", "CREATE", "ALTER", "GRANT",
        "REVOKE", "KILL", "INSERT", "SET",
    ])
    def test_forbidden_keyword_raises(self, keyword):
        from db import validate_query
        with pytest.raises(ValueError, match=f"Forbidden keyword '{keyword}'"):
            validate_query(f"{keyword} MEASUREMENT cpu")

    def test_valid_select_passes(self):
        from db import validate_query
        # Should not raise
        validate_query("SELECT * FROM cpu WHERE time > now() - 1h")

    def test_valid_show_passes(self):
        from db import validate_query
        validate_query("SHOW MEASUREMENTS")

    def test_measurement_name_containing_drop_passes(self):
        """'drop' inside a quoted string should not be rejected."""
        from db import validate_query
        # The word DROP appears only as part of a quoted identifier here;
        # our regex uses word boundaries, so "dropzone" would pass.
        validate_query('SELECT * FROM "dropzone" LIMIT 10')

    def test_case_insensitive_detection(self):
        from db import validate_query
        with pytest.raises(ValueError, match="Forbidden keyword 'DROP'"):
            validate_query("drop measurement cpu")


# ---------------------------------------------------------------------------
# _serialise_result
# ---------------------------------------------------------------------------

class TestSerialiseResult:
    """Tests for the internal ResultSet serialiser."""

    def _make_result_set(self, raw: dict):
        """Build a minimal mock ResultSet with the given .raw payload."""
        rs = MagicMock()
        rs.raw = raw
        return rs

    def test_empty_result(self):
        from db import _serialise_result
        rs = self._make_result_set({"results": [{"statement_id": 0}]})
        out = _serialise_result(rs, query="SELECT * FROM cpu", database="mydb")
        assert out["series"] == []
        assert out["total_points"] == 0
        assert out["database"] == "mydb"
        assert out["query"] == "SELECT * FROM cpu"

    def test_single_series(self):
        from db import _serialise_result
        rs = self._make_result_set({
            "results": [{
                "statement_id": 0,
                "series": [{
                    "name": "cpu",
                    "columns": ["time", "value"],
                    "values": [
                        ["2024-01-01T00:00:00Z", 42.0],
                        ["2024-01-01T00:01:00Z", 55.5],
                    ],
                }],
            }],
        })
        out = _serialise_result(rs, query="SELECT * FROM cpu", database="mydb")
        assert len(out["series"]) == 1
        series = out["series"][0]
        assert series["name"] == "cpu"
        assert series["count"] == 2
        assert out["total_points"] == 2
        # Rows should be dicts
        assert series["values"][0] == {"time": "2024-01-01T00:00:00Z", "value": 42.0}

    def test_tagged_series(self):
        from db import _serialise_result
        rs = self._make_result_set({
            "results": [{
                "statement_id": 0,
                "series": [{
                    "name": "cpu",
                    "tags": {"host": "server-1"},
                    "columns": ["time", "usage"],
                    "values": [["2024-01-01T00:00:00Z", 10.0]],
                }],
            }],
        })
        out = _serialise_result(rs, query="SELECT * FROM cpu", database="mydb")
        assert out["series"][0]["tags"] == {"host": "server-1"}

    def test_multiple_series(self):
        from db import _serialise_result
        rs = self._make_result_set({
            "results": [{
                "statement_id": 0,
                "series": [
                    {
                        "name": "cpu",
                        "columns": ["time", "value"],
                        "values": [["t1", 1], ["t2", 2]],
                    },
                    {
                        "name": "mem",
                        "columns": ["time", "used"],
                        "values": [["t3", 512]],
                    },
                ],
            }],
        })
        out = _serialise_result(rs, query="SELECT * FROM /.*/ LIMIT 10", database="mydb")
        assert len(out["series"]) == 2
        assert out["total_points"] == 3


# ---------------------------------------------------------------------------
# execute_query (integration-style with mocked client)
# ---------------------------------------------------------------------------

class TestExecuteQuery:
    """Tests for execute_query with a mocked InfluxDB client."""

    def _mock_client(self, raw_response: dict):
        result_set = MagicMock()
        result_set.raw = raw_response
        client = MagicMock()
        client.query.return_value = result_set
        return client

    @patch("db.get_client")
    def test_valid_select_executes(self, mock_get_client):
        from db import execute_query
        mock_get_client.return_value = self._mock_client({
            "results": [{"statement_id": 0, "series": []}]
        })
        result = execute_query("SELECT * FROM cpu LIMIT 1")
        assert result["total_points"] == 0
        assert result["query"] == "SELECT * FROM cpu LIMIT 1"

    @patch("db.get_client")
    def test_database_override(self, mock_get_client):
        from db import execute_query
        client = self._mock_client({
            "results": [{"statement_id": 0, "series": []}]
        })
        mock_get_client.return_value = client
        execute_query("SELECT * FROM cpu", database="override_db")
        client.query.assert_called_once_with("SELECT * FROM cpu", database="override_db")

    def test_forbidden_query_blocked(self):
        from db import execute_query
        with pytest.raises(ValueError):
            execute_query("DROP MEASUREMENT cpu")
