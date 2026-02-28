"""
tests/test_query_resource.py - Tests for the Pydantic input model and
                                 formatting helpers in resources/query.py.
"""

from __future__ import annotations

import json
import pytest


# ---------------------------------------------------------------------------
# InfluxQueryInput validation
# ---------------------------------------------------------------------------

class TestInfluxQueryInput:
    """Validate the Pydantic model that backs the influxdb_run_query tool."""

    def _make(self, **kwargs):
        from resources.query import InfluxQueryInput
        return InfluxQueryInput(**kwargs)

    def test_valid_select(self):
        inp = self._make(query="SELECT * FROM cpu")
        assert inp.query == "SELECT * FROM cpu"
        assert inp.database is None
        assert inp.response_format == "json"

    def test_valid_show(self):
        inp = self._make(query="SHOW MEASUREMENTS")
        assert inp.query == "SHOW MEASUREMENTS"

    def test_whitespace_stripped(self):
        inp = self._make(query="  SELECT * FROM cpu  ")
        assert inp.query == "SELECT * FROM cpu"

    def test_database_override(self):
        inp = self._make(query="SELECT * FROM cpu", database="telegraf")
        assert inp.database == "telegraf"

    def test_markdown_format(self):
        inp = self._make(query="SELECT * FROM cpu", response_format="markdown")
        assert inp.response_format == "markdown"

    def test_invalid_format_rejected(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            self._make(query="SELECT * FROM cpu", response_format="xml")

    def test_empty_query_rejected(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            self._make(query="")

    def test_non_select_rejected(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            self._make(query="DROP MEASUREMENT cpu")

    def test_insert_rejected(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            self._make(query="INSERT INTO cpu VALUES (1,2)")

    def test_extra_fields_forbidden(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            self._make(query="SELECT * FROM cpu", unknown_field="oops")


# ---------------------------------------------------------------------------
# _result_to_markdown
# ---------------------------------------------------------------------------

class TestResultToMarkdown:
    """Tests for the markdown formatter."""

    def _sample_result(self) -> dict:
        return {
            "database": "mydb",
            "query": "SELECT * FROM cpu",
            "series": [
                {
                    "name": "cpu",
                    "tags": None,
                    "columns": ["time", "value"],
                    "values": [
                        {"time": "2024-01-01T00:00:00Z", "value": 42.0},
                        {"time": "2024-01-01T00:01:00Z", "value": 55.5},
                    ],
                    "count": 2,
                }
            ],
            "total_points": 2,
        }

    def test_contains_database(self):
        from resources.query import _result_to_markdown
        md = _result_to_markdown(self._sample_result())
        assert "mydb" in md

    def test_contains_series_name(self):
        from resources.query import _result_to_markdown
        md = _result_to_markdown(self._sample_result())
        assert "cpu" in md

    def test_contains_column_headers(self):
        from resources.query import _result_to_markdown
        md = _result_to_markdown(self._sample_result())
        assert "time" in md
        assert "value" in md

    def test_empty_series_shows_no_data(self):
        from resources.query import _result_to_markdown
        result = {
            "database": "mydb",
            "query": "SELECT * FROM nonexistent",
            "series": [],
            "total_points": 0,
        }
        md = _result_to_markdown(result)
        assert "No data returned" in md

    def test_large_result_truncated(self):
        from resources.query import _result_to_markdown
        rows = [{"time": f"t{i}", "value": i} for i in range(100)]
        result = {
            "database": "mydb",
            "query": "SELECT * FROM cpu",
            "series": [
                {
                    "name": "cpu",
                    "tags": None,
                    "columns": ["time", "value"],
                    "values": rows,
                    "count": 100,
                }
            ],
            "total_points": 100,
        }
        md = _result_to_markdown(result)
        assert "50 more rows" in md

    def test_tagged_series_shows_tags(self):
        from resources.query import _result_to_markdown
        result = {
            "database": "mydb",
            "query": "SELECT * FROM cpu",
            "series": [
                {
                    "name": "cpu",
                    "tags": {"host": "server-1", "region": "us-east"},
                    "columns": ["time", "value"],
                    "values": [],
                    "count": 0,
                }
            ],
            "total_points": 0,
        }
        md = _result_to_markdown(result)
        assert "host=server-1" in md
        assert "region=us-east" in md
