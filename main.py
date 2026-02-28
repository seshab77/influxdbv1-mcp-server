"""
main.py - InfluxDB v1 MCP Server entry point.

Initialises the FastMCP server, wires up the InfluxDB client, and
registers all resources and tools before starting the server.

Usage:
    python main.py                      # stdio transport (for MCP hosts)
    python main.py --transport http     # streamable HTTP (for remote access)

Environment:
    Copy .env.example → .env and fill in your InfluxDB connection details.
"""

from __future__ import annotations

import argparse
import logging
import sys

from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Logging — configure before any module-level imports that might log
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    stream=sys.stderr,  # MCP stdio transport uses stdout; keep logs on stderr
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Server initialisation
# ---------------------------------------------------------------------------

def create_server() -> FastMCP:
    """Build and return the configured FastMCP instance."""

    # --- 1. Validate configuration (fail fast before touching InfluxDB) ---
    try:
        from config import settings  # noqa: F401  — triggers env validation
    except EnvironmentError as exc:
        logger.critical("Configuration error: %s", exc)
        sys.exit(1)

    # --- 2. Verify InfluxDB connectivity ---
    try:
        from db import get_client
        get_client()  # creates the singleton and pings the server
    except RuntimeError as exc:
        logger.critical("InfluxDB connection failed: %s", exc)
        sys.exit(1)

    # --- 3. Create MCP server ---
    mcp = FastMCP(
        "influxdb_mcp",
        instructions=(
            "This server provides read-only access to an InfluxDB v1 time-series database.\n\n"
            "CAPABILITIES:\n"
            "• influxdb_run_query       — execute any SELECT/SHOW InfluxQL query\n"
            "• influxdb_list_measurements — list all measurements in a database\n"
            "• influxdb_show_field_keys — discover field names and types for a measurement\n"
            "• influxdb_show_tag_keys   — discover tag dimensions for a measurement\n"
            "• Resource influxdb://query/{measurement} — quick last-100-points fetch\n\n"
            "WORKFLOW TIPS:\n"
            "1. Call influxdb_list_measurements to see what data is available.\n"
            "2. Call influxdb_show_field_keys / influxdb_show_tag_keys on a measurement\n"
            "   to learn its schema before writing a query.\n"
            "3. Use influxdb_run_query for full InfluxQL SELECT statements.\n\n"
            "SECURITY: Only read-only operations are permitted. Mutating keywords\n"
            "(DROP, DELETE, CREATE, ALTER, etc.) are rejected.\n"
        ),
    )

    # --- 4. Register resources and tools ---
    from resources.query import register
    register(mcp)

    logger.info("MCP server '%s' initialised with all resources and tools.", mcp.name)
    return mcp


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="InfluxDB v1 MCP Server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="Transport mechanism. 'stdio' for local MCP hosts (default); "
             "'http' for remote/streamable HTTP access.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind when using HTTP transport (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port to bind when using HTTP transport (default: 8000).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    mcp = create_server()

    if args.transport == "http":
        logger.info("Starting server on http://%s:%d", args.host, args.port)
        mcp.run(transport="streamable_http", host=args.host, port=args.port)
    else:
        logger.info("Starting server on stdio transport.")
        mcp.run()  # stdio is the default
