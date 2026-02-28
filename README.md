# InfluxDB v1 MCP Server

A [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server that gives
LLMs **read-only** access to an **InfluxDB v1** time-series database via FastMCP.

---

## Features

| Capability | Description |
|---|---|
| `influxdb_run_query` tool | Execute any `SELECT` or `SHOW` InfluxQL statement |
| `influxdb_list_measurements` tool | List all measurements in a database |
| `influxdb_show_field_keys` tool | Discover field names and types for a measurement |
| `influxdb_show_tag_keys` tool | Discover tag dimensions for a measurement |
| `influxdb://query/{measurement}` resource | Quick last-100-points fetch via URI |

All mutating operations (`DROP`, `DELETE`, `CREATE`, `ALTER`, etc.) are
**blocked by both input validation and a read-only InfluxDB user**.

---

## Prerequisites

- Python 3.10+
- InfluxDB v1.8+ (running locally or accessible on the network)
- (Optional) Docker — for spinning up a local InfluxDB for testing

---

## Setup

### 1. Clone / copy the project

```bash
git clone <your-repo>
cd influxdb-mcp-server
```

### 2. Create a virtual environment and install dependencies

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env`:

```env
INFLUXDB_HOST=localhost
INFLUXDB_PORT=8086
INFLUXDB_USERNAME=readonly_user    # leave blank if no auth
INFLUXDB_PASSWORD=secret           # leave blank if no auth
INFLUXDB_DATABASE=mydb
```

> **Security tip:** Create a dedicated read-only InfluxDB user for this server:
> ```sql
> CREATE USER readonly_user WITH PASSWORD 'secret'
> GRANT READ ON mydb TO readonly_user
> ```

---

## Running the Server

### stdio transport (for local MCP hosts — Claude Desktop, Cursor, etc.)

```bash
python main.py
```

### HTTP transport (for remote / multi-client access)

```bash
python main.py --transport http --host 0.0.0.0 --port 8000
```

---

## Testing locally with the MCP Inspector

```bash
# Install the inspector (one-time)
npx @modelcontextprotocol/inspector python main.py
```

Then open http://localhost:5173 in your browser to interactively call tools
and browse resources.

---

## Running Unit Tests

```bash
# Make sure you're in the project root
pip install pytest
pytest tests/ -v
```

The unit tests mock the InfluxDB client — no live database is required.

---

## Integration Test (Docker)

Spin up a local InfluxDB v1 instance:

```bash
docker run -d \
  --name influxdb-test \
  -p 8086:8086 \
  -e INFLUXDB_DB=testdb \
  influxdb:1.8

# Write some sample data
docker exec -it influxdb-test \
  influx -execute "INSERT cpu,host=server01 usage=42.5"
```

Then set `INFLUXDB_DATABASE=testdb` in your `.env` and run `python main.py`.

---

## Claude Desktop Integration

Add the following to your `claude_desktop_config.json`
(`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS):

```json
{
  "mcpServers": {
    "influxdb": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["/absolute/path/to/influxdb-mcp-server/main.py"],
      "env": {
        "INFLUXDB_HOST": "localhost",
        "INFLUXDB_PORT": "8086",
        "INFLUXDB_DATABASE": "mydb",
        "INFLUXDB_USERNAME": "readonly_user",
        "INFLUXDB_PASSWORD": "secret"
      }
    }
  }
}
```

Restart Claude Desktop and you'll see the InfluxDB tools available.

---

## Project Structure

```
influxdb-mcp-server/
├── main.py              # Server entry point & CLI
├── config.py            # Environment-based settings
├── db.py                # InfluxDB client singleton & query helpers
├── resources/
│   ├── __init__.py
│   └── query.py         # Resource + tool definitions
├── tests/
│   ├── __init__.py
│   ├── test_db.py       # Unit tests for db helpers
│   └── test_query_resource.py  # Unit tests for resource layer
├── requirements.txt
├── .env.example
└── README.md
```

---

## Security

- Only `SELECT`, `SHOW`, and `EXPLAIN` statements are accepted.
- Forbidden keywords (`DROP`, `DELETE`, `CREATE`, `ALTER`, `GRANT`, `REVOKE`, `KILL`, `INSERT`, `SET`) are rejected before the query reaches InfluxDB.
- Always use a **read-only InfluxDB user** as a second layer of defence.
- Never expose the HTTP transport publicly without authentication.
