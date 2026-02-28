"""
db.py - InfluxDB v1 client singleton.

Provides a single shared InfluxDBClient instance and helper utilities
for executing queries and serialising ResultSet objects into plain
Python dicts that can be JSON-serialised.
"""

from __future__ import annotations

import logging
from typing import Any

from influxdb import InfluxDBClient
from influxdb.exceptions import InfluxDBClientError, InfluxDBServerError
from influxdb.resultset import ResultSet

from config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Client factory
# ---------------------------------------------------------------------------

def create_client() -> InfluxDBClient:
    """
    Create and return a connected InfluxDBClient using the global settings.

    Raises:
        RuntimeError: if the server is unreachable or ping fails.
    """
    client = InfluxDBClient(
        host=settings.host,
        port=settings.port,
        username=settings.username if settings.username else None,
        password=settings.password if settings.password else None,
        database=settings.database,
        ssl=settings.ssl,
        verify_ssl=settings.verify_ssl,
    )

    # Connectivity check — raises ConnectionError on failure
    try:
        if not client.ping():
            raise RuntimeError(
                f"InfluxDB ping to {settings.host}:{settings.port} returned False. "
                "Check that the server is running and accessible."
            )
    except Exception as exc:
        raise RuntimeError(
            f"Cannot connect to InfluxDB at {settings.host}:{settings.port}. "
            f"Original error: {exc}"
        ) from exc

    logger.info(
        "Connected to InfluxDB at %s:%s (database=%s)",
        settings.host,
        settings.port,
        settings.database,
    )
    return client


# Module-level shared client — created once when the module is first imported
_client: InfluxDBClient | None = None


def get_client() -> InfluxDBClient:
    """Return the module-level shared InfluxDBClient, creating it if needed."""
    global _client
    if _client is None:
        _client = create_client()
    return _client


# ---------------------------------------------------------------------------
# Query execution helper
# ---------------------------------------------------------------------------

# Keywords that indicate a mutating / destructive InfluxQL operation.
# The resource validates against these before sending anything to InfluxDB.
_FORBIDDEN_KEYWORDS: frozenset[str] = frozenset(
    {
        "DROP",
        "DELETE",
        "CREATE",
        "ALTER",
        "GRANT",
        "REVOKE",
        "KILL",
        "INSERT",
        "SET",
    }
)


def validate_query(query: str) -> None:
    """
    Raise ValueError if *query* contains any forbidden (mutating) keywords.

    The check is intentionally conservative: it uppercases the whole query
    and looks for whole-word matches so that measurement names that happen
    to contain 'drop' as a substring don't trigger a false positive.

    Args:
        query: Raw InfluxQL query string.

    Raises:
        ValueError: describing which forbidden keyword was detected.
    """
    if not query.strip():
        raise ValueError("Query must not be empty.")

    import re

    upper = query.upper()
    for keyword in _FORBIDDEN_KEYWORDS:
        # \b word-boundary prevents 'DROPS' from matching 'DROP'
        if re.search(rf"\b{keyword}\b", upper):
            raise ValueError(
                f"Forbidden keyword '{keyword}' detected. "
                "Only read-only InfluxQL (SELECT, SHOW, EXPLAIN) is permitted."
            )


def execute_query(query: str, database: str | None = None) -> dict[str, Any]:
    """
    Validate and execute an InfluxQL *query*, returning a structured dict.

    Args:
        query:    InfluxQL query string (SELECT / SHOW only).
        database: Optional database override; falls back to settings.database.

    Returns:
        A dict with the shape::

            {
                "database": str,          # database queried
                "query":    str,          # original query
                "series":   [             # list of series (one per measurement)
                    {
                        "name":    str,
                        "tags":    dict | None,
                        "columns": [str],
                        "values":  [[any, ...]],
                        "count":   int
                    },
                    ...
                ],
                "total_points": int       # sum of all row counts
            }

    Raises:
        ValueError:           for invalid / forbidden queries.
        InfluxDBClientError:  for bad requests (syntax errors, etc.).
        InfluxDBServerError:  for server-side failures.
        RuntimeError:         for connectivity problems.
    """
    validate_query(query)

    db = database or settings.database
    client = get_client()

    try:
        result: ResultSet = client.query(query, database=db)
    except InfluxDBClientError as exc:
        raise InfluxDBClientError(
            f"InfluxDB rejected the query. "
            f"Check your InfluxQL syntax. Error: {exc}"
        ) from exc
    except InfluxDBServerError as exc:
        raise InfluxDBServerError(
            f"InfluxDB returned a server error. Error: {exc}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"Unexpected error while querying InfluxDB: {exc}"
        ) from exc

    return _serialise_result(result, query=query, database=db)


# ---------------------------------------------------------------------------
# ResultSet → plain-dict serialisation
# ---------------------------------------------------------------------------

def _serialise_result(
    result: ResultSet,
    *,
    query: str,
    database: str,
) -> dict[str, Any]:
    """
    Convert an InfluxDB ResultSet into a JSON-serialisable dict.

    InfluxDB's ResultSet exposes a `.raw` attribute that mirrors the HTTP
    response JSON exactly, but its nested structure varies.  We normalise
    everything into a stable, flat list of *series* objects.
    """
    raw = result.raw  # {"results": [{"statement_id": 0, "series": [...]}]}

    all_series: list[dict[str, Any]] = []

    for statement in raw.get("results", []):
        for series in statement.get("series", []):
            name = series.get("name", "")
            tags = series.get("tags")  # dict | None
            columns: list[str] = series.get("columns", [])
            raw_values: list[list[Any]] = series.get("values", [])

            # Convert each row from a bare list → dict keyed by column name
            rows = [dict(zip(columns, row)) for row in raw_values]

            all_series.append(
                {
                    "name": name,
                    "tags": tags,
                    "columns": columns,
                    "values": rows,
                    "count": len(rows),
                }
            )

    total_points = sum(s["count"] for s in all_series)

    return {
        "database": database,
        "query": query,
        "series": all_series,
        "total_points": total_points,
    }
