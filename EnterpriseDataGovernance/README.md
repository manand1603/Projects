# Sentinel — Agentic Enterprise Data Governance

Sentinel is a standalone, extensible governance application built around Azure Databricks and Unity Catalog. It continuously discovers catalog assets, profiles data products, surfaces quality and governance signals, connects issues to available upstream lineage, and prepares explainable recommendations. It includes a local sample-data mode so the UI and agent workflows run without a Databricks workspace.

## Business problem and solution

Enterprise data teams often learn about bad data from downstream consumers, while catalog metadata, quality checks, pipeline context, and ownership live in different tools. Sentinel brings those signals together in a monitored inventory and coordinates focused agents to give stewards a traceable investigation: what was checked, what changed, which upstream dependencies are known, and which actions merit review. Automated recommendations are proposals only; Sentinel does not execute data changes.

The deliverable is a working starter application, not a hosted Databricks deployment. Local mode uses deterministic sample records and rules. Databricks mode discovers Unity Catalog metadata and executes read-only aggregate profiling queries through a SQL warehouse identity. A background monitor evaluates the catalog at a configurable interval (300 seconds by default); the dashboard also supports an on-demand refresh. Historical schema-change tracking, production-grade lineage hydration, SSO, and persistent approval workflow are deployment integrations described below, not simulated capabilities.

## High-level architecture

```mermaid
flowchart LR
  User[Steward / Analyst] --> UI[Governance Dashboard]
  UI --> API[Python HTTP API]
  API --> Supervisor[Supervisor / Orchestrator]
  Supervisor --> Discovery[Discovery Agent]
  Supervisor --> Quality[Data Quality Agent]
  Supervisor --> Anomaly[Anomaly Agent]
  Supervisor --> RCA[Root Cause Agent]
  Supervisor --> Governance[Governance Agent]
  Supervisor --> Recommend[Recommendation Agent]
  Supervisor --> Reporting[Reporting Agent]
  Discovery --> UC[Unity Catalog REST API]
  Quality --> SQL[Databricks SQL Statement API]
  UC --> Tables[Catalogs, schemas, tables, views, metadata]
  SQL --> Tables
  RCA --> UC
  Supervisor --> LLM[Optional OpenAI-compatible LLM + tool calling]
  Supervisor --> Audit[Append-only JSONL audit log]
  Recommend --> Approval[Human review / approval gate]
  Approval -. No automatic write .-> Steward[Human executes remediation]
```

## Component architecture

| Component | Responsibility |
|---|---|
| `server.py` | Small standard-library HTTP server, static UI, JSON API, input validation, and error mapping. |
| `governance/platform.py` | Local demo provider and Databricks REST integration for Unity Catalog discovery and bounded SQL profiling. |
| `governance/agents.py` | Specialized discovery, quality, anomaly, root-cause, recommendation, governance, and report agents. |
| `governance/quality.py` | Sample-data checks and score calculation; interprets aggregate profile results for Databricks tables. |
| `governance/orchestrator.py` | Supervisor composes agent results, runs investigations, optionally uses an LLM, and records approvals. |
| `governance/monitoring.py` | Periodic background evaluation, serialized refreshes, and last-known-good dashboard snapshot. |
| `governance/audit.py` | Appends decision and action metadata to a JSON Lines audit log. |
| `web/` | Responsive governance dashboard, product inventory, anomaly cards, lineage summary, approval affordances, and conversational investigation UI. |
| `data/demo_catalog.json` | Demonstration catalog with quality defects, ownership/classification tags, history, and dependency examples. |
| `tests/` | Standard-library unit tests for profiling, orchestration, lineage evidence, investigation, and approval behavior. |

### Agent responsibilities and interaction flow

1. The supervisor discovers assets through the selected provider.
2. The quality agent profiles each asset. The anomaly agent compares current values with available history and evaluates quality signals.
3. Root-cause analysis joins failing dimensions with ownership and known upstream dependencies. Evidence that lineage is unavailable is stated explicitly rather than guessed.
4. Governance checks ownership and classification metadata. The recommendation agent maps failed dimensions to suggested review actions.
5. The reporting agent aggregates counts and quality posture. The UI renders the agent output and supports natural-language investigation.
6. If `OPENAI_API_KEY` is configured, an OpenAI-compatible chat-completions model can call the bounded `inspect_governance_evidence` tool. Otherwise the application uses deterministic evidence-grounded answers for the included question types.
7. Recommendations are only approved for human execution. Approval creates an audit record; the application does not modify source tables or invoke pipeline repair.

```mermaid
sequenceDiagram
  actor Steward
  participant UI as Dashboard
  participant API as Python API
  participant S as Supervisor
  participant UC as Unity Catalog
  participant SQL as SQL Warehouse
  participant Agents as Quality / RCA / Governance agents
  Steward->>UI: Request dashboard or ask a question
  UI->>API: GET dashboard / POST investigate
  API->>S: Coordinate current evaluation
  S->>UC: Discover assets, owners, tags, columns
  S->>SQL: Run bounded aggregate profiling query
  S->>Agents: Evaluate rules and correlate known dependencies
  Agents-->>S: Scores, findings, evidence, recommendations
  S-->>API: Dashboard and investigation record
  API-->>UI: JSON response with run ID and audit trail
  Steward->>UI: Review a recommendation
  UI->>API: POST approval request
  API->>S: Record human approval
  S-->>UI: Approved for human execution; no write performed
```

## Unity Catalog and data monitoring

The Databricks provider uses the configured service identity and calls the Unity Catalog Tables API to list tables, then retrieve table details and columns. It exposes discovered owner, comment, catalog/schema, type, and table properties (used as classification metadata when configured by the workspace). Use a catalog-wide discovery configuration or optionally narrow it to one schema. Profiling builds a read-only aggregate `SELECT` from returned column metadata (row count, null counts, and distinct counts for identifier-like columns) and submits it through the Databricks SQL Statement Execution API. Query execution is bounded by a 30-second client wait, 100-row response cap, and cancellation on timeout. Databricks enforces the identity's catalog grants, row filters, and column masks.

The local demo supplies a small JSON data product catalog, sample records, baseline history, and explicit upstream relationships. The demo quality checks cover completeness, identifier uniqueness, basic email shape, and negative/out-of-range numeric values. Accuracy, cross-product consistency, and freshness are reported as unmeasured unless a trusted reference, relationship rule, or freshness SLA is configured; unmeasured dimensions are excluded from the weighted score. These illustrative checks are not a substitute for domain-specific rules. In Databricks mode, the current profile computes completeness and identifier uniqueness from aggregate results; validity, accuracy, cross-product consistency, freshness SLAs, and schema evolution require configured business rules or telemetry feeds.

Unity Catalog lineage is represented in the provider model. The demo includes dependency examples; the Databricks starter currently marks lineage as unavailable instead of inventing edges. Production rollout should hydrate `upstream` and `downstream` from Databricks lineage APIs/system tables with permissions scoped to the intended assets. Similarly, historical monitoring and schema drift require scheduled snapshots or feeds (for example, Databricks system tables, pipeline event logs, or an observability service).

## AI, tools, and evaluation

The supervisor always builds structured platform evidence before answering. With an approved OpenAI-compatible provider, it sends a compact metadata/quality payload (not raw demo records) and enables one read-only evidence tool. Tool requests are validated, scoped to discovered assets, and capped at three model rounds. Without a provider key, deterministic intent matching answers supported questions and reports when evidence is unavailable. Errors are surfaced to the API caller rather than converted to fabricated success.

For production evaluation, maintain a reviewed set of governance questions and expected evidence references; measure answer faithfulness, tool-selection accuracy, supported-claim coverage, and refusal behavior on missing lineage. Store evaluation outcomes alongside agent run IDs, model/version, prompt/template version, and provider latency. Do not send sensitive catalog descriptions or data to an LLM unless the provider and data handling policy are approved.

## Security, governance, and observability

- Use Databricks OAuth/service-principal authentication or a managed identity in deployment; the starter accepts a workspace token from environment for a simple local setup. Never commit tokens or API keys.
- Grant only metadata-read and `SELECT` privileges on approved catalogs/schemas, plus SQL warehouse use. Databricks policies remain the enforcement layer.
- Bind the development server to `127.0.0.1` by default. The starter API has no end-user authentication or CSRF protection; do not expose it directly to a network. Put it behind the enterprise identity-aware gateway/reverse proxy and add authorization, rate limits, secure cookie/session handling, TLS, and CSRF controls before deployment.
- The append-only `audit.jsonl` captures dashboard refreshes, investigation run IDs/steps, bounded question text, and recommendation approvals. Configure `GOVERNANCE_AUDIT_PATH` to a protected persistent location. For production, write structured events to a durable, access-controlled audit store and define retention/redaction policies.
- API responses disable caching and static responses set `nosniff`. Request bodies and question lengths are limited. Keep dependency and secret scanning in CI and export logs/metrics/traces to approved observability systems.
- Approval is a governance checkpoint only: an approved proposal still requires a human to execute the change in the owning system.

## Technology stack

Python 3.10+ standard library provides the HTTP server, REST clients, supervisor, agents, and tests. HTML, CSS, and vanilla JavaScript render the responsive UI without a frontend build. Azure Databricks provides Unity Catalog metadata and the SQL warehouse execution plane. An optional OpenAI-compatible chat-completions endpoint provides LLM tool calling. No third-party Python packages are required.

## Local development

From the project directory:

```bash
cd EnterpriseDataGovernance
python3 --version
python3 server.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Demo mode is the default and needs no credentials.

Run the unit tests:

```bash
python3 -m unittest discover -s tests -v
```

### Configure Databricks

Set all required connection values together. The identity needs permission to list/read the intended Unity Catalog metadata, read data in the selected catalog, and use the SQL warehouse.

```bash
export DATABRICKS_HOST="https://<workspace-host>"
export DATABRICKS_TOKEN="<short-lived-development-token>"
export DATABRICKS_WAREHOUSE_ID="<sql-warehouse-id>"
export DATABRICKS_CATALOG="<catalog-name>"
# Optional: limit discovery and SQL defaulting to one schema
export DATABRICKS_SCHEMA="<schema-name>"
export MONITOR_INTERVAL_SECONDS="300"
python3 server.py
```

`MONITOR_INTERVAL_SECONDS` controls automatic monitoring and must be at least 30 seconds; it defaults to 300. For an approved OpenAI-compatible provider, optionally set `OPENAI_API_KEY`, `OPENAI_BASE_URL` (defaults to `https://api.openai.com/v1`), and `OPENAI_MODEL` (defaults to `gpt-4o-mini`). To relocate audit output, set `GOVERNANCE_AUDIT_PATH`. Use environment injection from a secret manager; do not place secrets in source or browser code. Changing `HOST` or exposing the process through a proxy is not a production authentication setup.

## API

- `GET /api/status` — provider mode and AI availability.
- `GET /api/dashboard` — last monitored asset inventory, quality profiles, anomalies, root causes, recommendations, governance findings, and report totals.
- `POST /api/refresh` — evaluate all discovered assets immediately and update the dashboard snapshot.
- `POST /api/investigate` — `{"question":"..."}`; returns answer, evidence, agent steps, and run ID.
- `POST /api/approve` — `{"recommendation_index":0}`; records approval for a currently proposed action without executing it.

## Deployment architecture

Deploy the Python application as a container or app service behind an enterprise ingress/API gateway with SSO, TLS, request authorization, network controls, and centralized logging. Inject a workload identity or short-lived Databricks credential and LLM credentials at runtime from a secret manager. Use a dedicated SQL warehouse and Unity Catalog grants for the application's service principal. Store audit and monitoring events in a durable restricted store. The included process monitor performs periodic evaluation; production deployments can move this work to Databricks Workflows or an enterprise scheduler and publish alert events to approved notification channels. Keep the frontend/API private to the enterprise network and separate dev/test/prod credentials and catalogs.

## Implementation roadmap

1. **Production identity and service boundary:** OAuth/service-principal auth, user/role authorization, secret-manager integration, gateway protections, and deployment health/readiness endpoints.
2. **Monitoring persistence:** scheduled profiles, historical quality snapshots, per-product SLAs, configurable domain rules, and notification integrations.
3. **Lineage and pipeline RCA:** integrate authorized Databricks lineage/system tables and job run events, then display evidence-linked impact graphs.
4. **Governance depth:** resolve UC grants, tags/classifications, steward assignments, sensitive-data policies, and compliance checks under least privilege.
5. **Human remediation workflow:** durable approval records, reviewer identity, expiry, ticket integration, and separately authorized execution adapters with rollback plans.
6. **AI reliability:** tool-level least privilege, prompt/version management, offline evaluation suite, grounded-answer scoring, provider policy controls, and cost/latency monitoring.
7. **Scale and UX:** pagination/caching, asynchronous evaluation, multi-workspace discovery, filters, trends, downloadable reports, and accessible lineage visualization.
