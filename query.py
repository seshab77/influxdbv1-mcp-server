"""
resources/query.py - InfluxDB query resource and tools for the MCP server.

Exposes two capabilities:
  1. A URI-template **resource**  influxdb://query/{measurement}
     → Fetch the last 100 points from a single measurement (great for
       quick data inspection without writing InfluxQL).

  2. A **tool**  influxdb_run_query
     → Execute an arbitrary read-only InfluxQL query (SELECT / SHOW)
       and get back structured JSON.

Both are read-only and validate input before touching InfluxDB.
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, field_validator

from db import execute_query
from config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pydantic input model for the tool
# ---------------------------------------------------------------------------

class InfluxQueryInput(BaseModel):
    """Validated input for the influxdb_run_query tool."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )

    query: str = Field(
        ...,
        description=(
            "A read-only InfluxQL query string. "
            "Only SELECT and SHOW statements are allowed. "
            "Example: \"SELECT mean(\\\"value\\\") FROM cpu WHERE time > now() - 1h GROUP BY time(5m)\""
        ),
        min_length=1,
        max_length=4096,
    )

    database: Optional[str] = Field(
        default=None,
        description=(
            "InfluxDB database to query. "
            f"Defaults to the server's configured database ('{settings.database}'). "
            "Example: 'telegraf'"
        ),
        min_length=1,
        max_length=256,
    )

    response_format: str = Field(
        default="json",
        description=(
            "Output format. "
            "'json' returns machine-readable structured data. "
            "'markdown' returns a human-readable table. "
        ),
        pattern=r"^(json|markdown)$",
    )

    @field_validator("query")
    @classmethod
    def query_must_be_read_only(cls, v: str) -> str:
        """Pre-validate that the query looks like a SELECT or SHOW statement."""
        first_word = v.strip().split()[0].upper() if v.strip() else ""
        allowed_first_words = {"SELECT", "SHOW", "EXPLAIN"}
        if first_word not in allowed_first_words:
            raise ValueError(
                f"Query must begin with SELECT, SHOW, or EXPLAIN — got '{first_word}'. "
                "Mutating operations (DROP, DELETE, CREATE, …) are not permitted."
            )
        return v


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _result_to_markdown(result: dict) -> str:
    """Convert a query result dict to a Markdown string."""
    lines: list[str] = []
    lines.append(f"**Database:** `{result['database']}`")
    lines.append(f"**Query:** `{result['query']}`")
    lines.append(f"**Total points returned:** {result['total_points']}")
    lines.append("")

    if not result["series"]:
        lines.append("_No data returned._")
        return "\n".join(lines)

    for series in result["series"]:
        header = f"### Series: `{series['name']}`"
        if series.get("tags"):
            tag_str = ", ".join(f"{k}={v}" for k, v in series["tags"].items())
            header += f" (tags: {tag_str})"
        lines.append(header)
        lines.append(f"_Rows: {series['count']}_")
        lines.append("")

        if not series["values"]:
            lines.append("_No rows._")
            lines.append("")
            continue

        # Markdown table header
        cols = series["columns"]
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| " + " | ".join("---" for _ in cols) + " |")

        # Table rows (cap at 50 to avoid huge outputs)
        display_rows = series["values"][:50]
        for row in display_rows:
            cells = [str(row.get(c, "")) for c in cols]
            lines.append("| " + " | ".join(cells) + " |")

        if series["count"] > 50:
            lines.append(
                f"_... and {series['count'] - 50} more rows (use LIMIT in your query to see all)._"
            )
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Resource registration function (called from main.py)
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """
    Register the InfluxDB query resource and tool on *mcp*.

    Called once from main.py during server initialisation.
    """

    # ------------------------------------------------------------------
    # 1. Resource: influxdb://query/{measurement}
    #    URI-template resource for quick, parameter-free data inspection.
    # ------------------------------------------------------------------

    @mcp.resource(
        "influxdb://query/{measurement}",
        name="influxdb_measurement_resource",
        description=(
            "Fetch the most recent 100 data points from a specific InfluxDB "
            "measurement in the default database. "
            "URI format: influxdb://query/<measurement_name>. "
            "Returns JSON with series name, columns, and row values."
        ),
    )
    async def get_measurement(measurement: str) -> str:
        """
        Read the last 100 points from *measurement* in the default database.

        This resource is a convenient shortcut — for full InfluxQL control
        use the `influxdb_run_query` tool instead.

        Args:
            measurement: Exact measurement name as stored in InfluxDB.

        Returns:
            str: JSON-encoded result dict with keys:
                - database (str)
                - query    (str)
                - series   (list[dict])
                - total_points (int)
        """
        # Build a safe parameterised query.  The measurement name is quoted
        # with double-quotes to handle names containing special characters.
        safe_name = measurement.replace('"', '\\"')
        query = f'SELECT * FROM "{safe_name}" LIMIT 100'

        logger.info("Resource request: measurement=%s", measurement)

        try:
            result = execute_query(query)
            return json.dumps(result, indent=2, default=str)
        except ValueError as exc:
            return json.dumps({"error": str(exc)}, indent=2)
        except Exception as exc:
            logger.error("Resource error for measurement '%s': %s", measurement, exc)
            return json.dumps(
                {"error": f"Failed to query measurement '{measurement}': {exc}"},
                indent=2,
            )

    # ------------------------------------------------------------------
    # 2. Tool: influxdb_run_query
    #    Execute an arbitrary read-only InfluxQL query.
    # ------------------------------------------------------------------

    @mcp.tool(
        name="influxdb_run_query",
        annotations={
            "title": "Run InfluxDB Query",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def influxdb_run_query(params: InfluxQueryInput) -> str:
        """
        Execute a read-only InfluxQL query against InfluxDB v1 and return results.

        Only SELECT, SHOW, and EXPLAIN statements are permitted.
        Mutating operations (DROP, DELETE, CREATE, ALTER, etc.) are blocked
        both by input validation and by the read-only InfluxDB user.

        Use this tool to:
        - Query time-series measurements with full InfluxQL syntax
        - Show databases, measurements, field keys, tag keys, series
        - Run aggregations (mean, sum, count, etc.) with GROUP BY time()

        Args:
            params (InfluxQueryInput): Validated input containing:
                - query           (str):           InfluxQL SELECT/SHOW statement
                - database        (Optional[str]):  Override database (default from config)
                - response_format (str):           'json' or 'markdown' (default: 'json')

        Returns:
            str: JSON string with schema::

                {
                    "database":     str,
                    "query":        str,
                    "series": [
                        {
                            "name":    str,
                            "tags":    dict | null,
                            "columns": [str],
                            "values":  [{ column: value, ... }],
                            "count":   int
                        }
                    ],
                    "total_points": int
                }

            Or on error::

                { "error": str, "query": str }

        Examples:
            Show all measurements:
                query="SHOW MEASUREMENTS"

            Query CPU usage last hour:
                query="SELECT mean(\\"usage_idle\\") FROM cpu WHERE time > now() - 1h GROUP BY time(5m)"

            Query with tag filter:
                query="SELECT * FROM temperature WHERE location='warehouse-1' LIMIT 10"
        """
        logger.info(
            "Tool call: influxdb_run_query query=%r database=%r format=%s",
            params.query,
            params.database,
            params.response_format,
        )

        try:
            result = execute_query(params.query, database=params.database)
        except ValueError as exc:
            # Validation errors — bad query syntax rejected before hitting InfluxDB
            return json.dumps(
                {"error": str(exc), "query": params.query},
                indent=2,
            )
        except Exception as exc:
            logger.error("Query execution error: %s", exc)
            return json.dumps(
                {"error": str(exc), "query": params.query},
                indent=2,
            )

        if params.response_format == "markdown":
            return _result_to_markdown(result)

        return json.dumps(result, indent=2, default=str)

    # ------------------------------------------------------------------
    # 3. Additional convenience tools
    # ------------------------------------------------------------------

    @mcp.tool(
        name="influxdb_list_measurements",
        annotations={
            "title": "List InfluxDB Measurements",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def influxdb_list_measurements(
        database: Optional[str] = None,
    ) -> str:
        """
        List all measurements available in an InfluxDB database.

        Args:
            database (Optional[str]): Database to inspect. Defaults to the
                server's configured database.

        Returns:
            str: JSON string with schema::

                {
                    "database":     str,
                    "measurements": [str],
                    "count":        int
                }
        """
        db = database or settings.database
        logger.info("Tool call: influxdb_list_measurements database=%s", db)

        try:
            result = execute_query("SHOW MEASUREMENTS", database=db)
        except Exception as exc:
            logger.error("List measurements error: %s", exc)
            return json.dumps({"error": str(exc)}, indent=2)

        measurements: list[str] = []
        for series in result.get("series", []):
            for row in series.get("values", []):
                name = row.get("name")
                if name:
                    measurements.append(name)

        return json.dumps(
            {"database": db, "measurements": measurements, "count": len(measurements)},
            indent=2,
        )

    @mcp.tool(
        name="influxdb_show_field_keys",
        annotations={
            "title": "Show InfluxDB Field Keys",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def influxdb_show_field_keys(
        measurement: str,
        database: Optional[str] = None,
    ) -> str:
        """
        Return the field keys (and their types) for a specific measurement.

        Use this before writing a SELECT query to discover which field names
        are available and what data types they store.

        Args:
            measurement (str):          Measurement name to inspect.
            database    (Optional[str]): Database override.

        Returns:
            str: JSON string with schema::

                {
                    "measurement": str,
                    "database":    str,
                    "fields": [
                        { "fieldKey": str, "fieldType": str }
                    ],
                    "count": int
                }
        """
        db = database or settings.database
        safe_name = measurement.replace('"', '\\"')
        query = f'SHOW FIELD KEYS FROM "{safe_name}"'

        logger.info(
            "Tool call: influxdb_show_field_keys measurement=%s database=%s",
            measurement,
            db,
        )

        try:
            result = execute_query(query, database=db)
        except Exception as exc:
            logger.error("Show field keys error: %s", exc)
            return json.dumps({"error": str(exc)}, indent=2)

        fields: list[dict] = []
        for series in result.get("series", []):
            fields.extend(series.get("values", []))

        return json.dumps(
            {
                "measurement": measurement,
                "database": db,
                "fields": fields,
                "count": len(fields),
            },
            indent=2,
        )

    @mcp.tool(
        name="influxdb_show_tag_keys",
        annotations={
            "title": "Show InfluxDB Tag Keys",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def influxdb_show_tag_keys(
        measurement: str,
        database: Optional[str] = None,
    ) -> str:
        """
        Return the tag keys for a specific measurement.

        Tags are indexed metadata dimensions in InfluxDB (e.g. host, region,
        sensor_id). Knowing available tag keys is essential for writing
        efficient GROUP BY or WHERE clauses.

        Args:
            measurement (str):          Measurement name to inspect.
            database    (Optional[str]): Database override.

        Returns:
            str: JSON string with schema::

                {
                    "measurement": str,
                    "database":    str,
                    "tag_keys":    [str],
                    "count":       int
                }
        """
        db = database or settings.database
        safe_name = measurement.replace('"', '\\"')
        query = f'SHOW TAG KEYS FROM "{safe_name}"'

        logger.info(
            "Tool call: influxdb_show_tag_keys measurement=%s database=%s",
            measurement,
            db,
        )

        try:
            result = execute_query(query, database=db)
        except Exception as exc:
            logger.error("Show tag keys error: %s", exc)
            return json.dumps({"error": str(exc)}, indent=2)

        tag_keys: list[str] = []
        for series in result.get("series", []):
            for row in series.get("values", []):
                key = row.get("tagKey")
                if key:
                    tag_keys.append(key)

        return json.dumps(
            {
                "measurement": measurement,
                "database": db,
                "tag_keys": tag_keys,
                "count": len(tag_keys),
            },
            indent=2,
        )
