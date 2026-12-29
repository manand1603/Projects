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
