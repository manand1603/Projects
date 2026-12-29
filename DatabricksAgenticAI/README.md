# Fieldnotes — Agentic AI for Unity Catalog

A standalone conversational analytics app for business users. The agent
discovers data products and column metadata, plans multi-step investigations,
generates read-only SQL, validates table access, and returns answers with query
results and an inspectable execution trail.

The app starts in local demo mode with sample shipment data. To use Databricks,
it reads tables and metadata from Unity Catalog and submits queries to a SQL
warehouse. It uses the configured Databricks identity and does not bypass Unity
Catalog permissions, row filters, or column masks. No third-party Python
packages are required.

## Architecture

```mermaid
flowchart LR
    U[Business user] -->|Natural-language question| UI[Browser chat UI]
    UI -->|JSON over local HTTP| API[Python HTTP server]
    API --> AG[CatalogAgent<br/>bounded tool loop]
    AG <-->|Tool calls and grounded context| AI[OpenAI-compatible model]
    AG -->|Discover tables and columns| DP[DataPlatform]
    AG -->|Validated read-only SQL| DP
    DP -->|List tables and fetch metadata| UC[Unity Catalog REST API]
    DP -->|Submit and poll statements| WH[Databricks SQL warehouse]
    WH -->|Rows and schema| DP
    DP --> AG
    AG -->|Answer, SQL, sources, result rows, steps| API
    API --> UI

    subgraph Local demo mode
        SAMPLE[Sample shipments JSON] --> SQLITE[In-memory SQLite]
        DP -. demo queries .-> SQLITE
    end
```

### Request flow

1. The browser sends the question and recent conversation turns to the Python
   server. The server keeps provider and Databricks credentials on the server;
   they are never sent to the browser.
2. `CatalogAgent` uses a bounded tool-call loop. It discovers the configured
   catalog/schema first, then uses table descriptions and column metadata to
   construct an efficient query plan and SQL.
3. Before execution, the agent checks that SQL is a single `SELECT` or
   `SELECT`-based CTE, uses discovered tables and approved built-in functions,
   and contains no prohibited operations. `DataPlatform` executes it locally
   in demo mode or submits/polls it through the Databricks SQL Statement
   Execution API.
4. The server returns the natural-language answer together with execution
   steps, SQL, source metadata, and capped result rows. The UI displays these
   as an auditable answer rather than hiding the query.

### Components and trust boundaries

| Component | Responsibility |
| --- | --- |
| `web/` | Chat experience, suggested prompts, catalog display, SQL and result inspection. |
| `server.py` | Serves the UI and small JSON API; validates request size and input. |
| `catalog_agent.py` | LLM tool orchestration, bounded multi-step workflow, SQL validation, and response trace. |
| `data_platform.py` | Demo SQLite adapter or Databricks Unity Catalog and SQL warehouse REST client. |
| Unity Catalog / SQL warehouse | Source of table metadata and enforcement point for the configured Databricks identity's grants and data policies. |

This app does not implement end-user authentication or per-user Databricks
credential forwarding: queries use the configured Databricks identity. The
configured AI provider receives the question, discovered schema metadata, and
query results, so select a provider approved for the data classification.
Unity Catalog remains authoritative for access control; SQL validation is an
additional read-only guardrail, not a replacement for workspace permissions.

## Run the web app

Requires Python 3.10+ and an API key for an OpenAI-compatible chat-completions
provider:

```bash
cd DatabricksAgenticAI
export OPENAI_API_KEY="your-api-key"
# Optional: set these for a compatible provider or model.
export OPENAI_BASE_URL="https://api.openai.com/v1"
export OPENAI_MODEL="gpt-4o-mini"
python server.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The demo catalog is
available without Databricks settings. Without an AI provider key the UI and
catalog are still available, but chat responses are disabled.

## Connect Unity Catalog

Configure these environment variables before starting the server:

```bash
export DATABRICKS_HOST="https://your-workspace.cloud.databricks.com"
export DATABRICKS_TOKEN="your-workspace-token"
export DATABRICKS_WAREHOUSE_ID="your-sql-warehouse-id"
export DATABRICKS_CATALOG="your_catalog"
export DATABRICKS_SCHEMA="your_schema"
python server.py
```

The configured identity must be allowed to read the selected Unity Catalog
schema and use the SQL warehouse. The app discovers tables from that schema,
loads their descriptions and columns, and presents only discovered assets to
the agent. Keep workspace credentials in a secret manager or environment; do
not put them in source control or expose the development server publicly.
The configured AI provider receives the user's question, discovered schema
metadata, and query results; use a provider approved for the data you access.

## Guardrails and behavior

- The SQL tool accepts one `SELECT` (or `SELECT`-based CTE) over discovered
  tables only and allows a set of common built-in functions. Mutations,
  comments, multiple statements, unapproved functions, and unknown tables are
  rejected before execution.
- Databricks enforces the configured identity's Unity Catalog grants and table
  policies when queries execute. The app caps returned data at 200 rows and
  cancels queries that exceed the execution timeout.
- The result view includes the generated SQL, execution steps, source table,
  and returned rows so users can verify what supports an answer.
- This is a read-only analytics assistant: it does not update records or make
  business decisions. Verify results before acting on them.

## Run tests

```bash
python -m unittest discover -s tests -v
```

Tests use the Python standard library and do not call external services.
