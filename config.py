"""
config.py - Configuration management for the InfluxDB MCP Server.

Reads all connection settings from environment variables (via .env file
or system environment). Raises clear errors at startup if required
variables are missing, so problems surface immediately.
"""

import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

# Load .env file if present (does nothing if the file doesn't exist)
load_dotenv()


@dataclass(frozen=True)
class Settings:
    """Immutable settings object built from environment variables."""

    host: str
    port: int
    username: str
    password: str
    database: str
    ssl: bool
    verify_ssl: bool

    @classmethod
    def from_env(cls) -> "Settings":
        """
        Build a Settings instance from environment variables.

        Required variables:
            INFLUXDB_HOST       - hostname or IP of the InfluxDB instance
            INFLUXDB_DATABASE   - default database to query

        Optional variables (with sensible defaults):
            INFLUXDB_PORT       - default: 8086
            INFLUXDB_USERNAME   - default: "" (no auth)
            INFLUXDB_PASSWORD   - default: "" (no auth)
            INFLUXDB_SSL        - default: false
            INFLUXDB_VERIFY_SSL - default: false
        """
        host = os.getenv("INFLUXDB_HOST")
        database = os.getenv("INFLUXDB_DATABASE")

        missing = []
        if not host:
            missing.append("INFLUXDB_HOST")
        if not database:
            missing.append("INFLUXDB_DATABASE")
        if missing:
            raise EnvironmentError(
                f"Missing required environment variable(s): {', '.join(missing)}. "
                "Copy .env.example to .env and fill in your values."
            )

        port_str = os.getenv("INFLUXDB_PORT", "8086")
        try:
            port = int(port_str)
        except ValueError:
            raise EnvironmentError(
                f"INFLUXDB_PORT must be an integer, got: '{port_str}'"
            )

        def _bool(key: str, default: bool = False) -> bool:
            val = os.getenv(key, str(default)).strip().lower()
            return val in ("1", "true", "yes")

        return cls(
            host=host,
            port=port,
            username=os.getenv("INFLUXDB_USERNAME", ""),
            password=os.getenv("INFLUXDB_PASSWORD", ""),
            database=database,
            ssl=_bool("INFLUXDB_SSL"),
            verify_ssl=_bool("INFLUXDB_VERIFY_SSL"),
        )


# Module-level singleton — imported by other modules
settings = Settings.from_env()
