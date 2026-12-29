"""Local demo and Azure Databricks Unity Catalog data access."""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


DEMO_PATH = Path(__file__).resolve().parents[1] / "data" / "demo_catalog.json"
MAX_ROWS = 100


class PlatformError(RuntimeError):
    """Raised when a configured data platform request fails."""


class DataPlatform:
    def __init__(self, environ=None):
        environ = os.environ if environ is None else environ
        self.host = environ.get("DATABRICKS_HOST", "").rstrip("/")
        self.token = environ.get("DATABRICKS_TOKEN", "")
        self.warehouse_id = environ.get("DATABRICKS_WAREHOUSE_ID", "")
        self.catalog = environ.get("DATABRICKS_CATALOG", "")
        self.schema = environ.get("DATABRICKS_SCHEMA", "")
        self.demo = not any((self.host, self.token, self.warehouse_id))
        if not self.demo and not all((self.host, self.token, self.warehouse_id)):
            raise ValueError(
                "Set DATABRICKS_HOST, DATABRICKS_TOKEN, and "
                "DATABRICKS_WAREHOUSE_ID together."
            )
        if not self.demo and not self.catalog:
            raise ValueError("Set DATABRICKS_CATALOG when using Unity Catalog.")
        if self.demo:
            with DEMO_PATH.open(encoding="utf-8") as source:
                self._demo_data = json.load(source)
        else:
            self._demo_data = None

    def _request(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.host}{path}",
            data=data,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise PlatformError(
                f"Databricks request failed ({error.code}): {detail[:400]}"
            ) from error
        except urllib.error.URLError as error:
            raise PlatformError(f"Could not reach Databricks: {error.reason}") from error
        except TimeoutError as error:
            raise PlatformError("Databricks request timed out.") from error
        try:
            return json.loads(body.decode("utf-8")) if body else {}
        except json.JSONDecodeError as error:
            raise PlatformError("Databricks returned invalid JSON.") from error

    def discover_assets(self):
        if self.demo:
            return self._demo_data["assets"]
        assets = []
        token = None
        seen_tokens = set()
        while True:
            query = {"catalog_name": self.catalog, "max_results": "100"}
            if self.schema:
                query["schema_name"] = self.schema
            if token:
                query["page_token"] = token
            response = self._request(
                "GET",
                "/api/2.1/unity-catalog/tables?" + urllib.parse.urlencode(query),
            )
            for table in response.get("tables", []):
                full_name = table.get("full_name")
                if not full_name:
                    continue
                details = self._request(
                    "GET",
                    "/api/2.1/unity-catalog/tables/"
                    + urllib.parse.quote(full_name, safe=""),
                )
                assets.append({
                    "full_name": full_name,
                    "name": table.get("name", full_name.rsplit(".", 1)[-1]),
                    "catalog_name": table.get("catalog_name", self.catalog),
                    "schema_name": table.get("schema_name", ""),
                    "table_type": table.get("table_type", "TABLE"),
                    "comment": details.get("comment") or "No description provided.",
                    "owner": details.get("owner") or "Unassigned",
                    "columns": [
                        {
                            "name": column.get("name", ""),
                            "type_text": column.get("type_text", "UNKNOWN"),
                            "comment": column.get("comment", ""),
                        }
                        for column in details.get("columns", [])
                    ],
                    "tags": details.get("properties", {}),
                    "upstream": [],
                    "history": [],
                })
            token = response.get("next_page_token")
            if not token:
                break
            if token in seen_tokens:
                raise PlatformError("Unity Catalog repeated a pagination token.")
            seen_tokens.add(token)
        return assets

    def profile_asset(self, asset):
        if self.demo:
            return {"rows": asset.get("rows", []), "row_count": len(asset.get("rows", []))}
        columns = [column["name"] for column in asset.get("columns", []) if column.get("name")]
        if not columns:
            raise PlatformError(f"{asset['full_name']} has no discoverable columns.")
        table_name = ".".join(f"`{part.replace('`', '``')}`" for part in asset["full_name"].split("."))
        row_count = f"COUNT(*) AS row_count"
        null_counts = [
            f"SUM(CASE WHEN `{column.replace('`', '``')}` IS NULL THEN 1 ELSE 0 END) "
            f"AS `{column.replace('`', '``')}_nulls`"
            for column in columns
        ]
        unique_columns = [
            column for column in columns
            if column.casefold().endswith(("_id", "_key", "_code"))
        ]
        distinct_counts = [
            f"COUNT(DISTINCT `{column.replace('`', '``')}`) "
            f"AS `{column.replace('`', '``')}_distinct`"
            for column in unique_columns
        ]
        statement = (
            f"SELECT {', '.join([row_count, *null_counts, *distinct_counts])} "
            f"FROM {table_name}"
        )
        result = self.execute_sql(statement)
        row = dict(zip(result["columns"], result["rows"][0] if result["rows"] else []))
        return {"profile": row, "row_count": row.get("row_count", 0)}

    def execute_sql(self, statement):
        response = self._request("POST", "/api/2.0/sql/statements", {
            "statement": statement,
            "warehouse_id": self.warehouse_id,
            "catalog": self.catalog,
            "schema": self.schema,
            "wait_timeout": "10s",
            "on_wait_timeout": "CONTINUE",
            "format": "JSON_ARRAY",
            "disposition": "INLINE",
            "row_limit": MAX_ROWS,
        })
        statement_id = response.get("statement_id")
        if not statement_id:
            raise PlatformError("SQL warehouse did not return a statement ID.")
        state = response.get("status", {}).get("state")
        deadline = time.monotonic() + 30
        while state in ("PENDING", "RUNNING") and time.monotonic() < deadline:
            time.sleep(0.5)
            response = self._request(
                "GET", f"/api/2.0/sql/statements/{urllib.parse.quote(statement_id, safe='')}"
            )
            state = response.get("status", {}).get("state")
        if state in ("PENDING", "RUNNING"):
            self._request(
                "POST",
                f"/api/2.0/sql/statements/{urllib.parse.quote(statement_id, safe='')}/cancel",
                {},
            )
            raise PlatformError("SQL profiling timed out and was cancelled.")
        if state != "SUCCEEDED":
            message = response.get("status", {}).get("error", {}).get("message", "SQL failed.")
            raise PlatformError(message[:400])
        columns = response.get("manifest", {}).get("schema", {}).get("columns", [])
        return {
            "columns": [column.get("name", "") for column in columns],
            "rows": response.get("result", {}).get("data_array", [])[:MAX_ROWS],
        }

    def status(self):
        return {
            "mode": "demo" if self.demo else "databricks",
            "catalog": self._demo_data["catalog"] if self.demo else self.catalog,
            "schema": self._demo_data["schema"] if self.demo else (self.schema or "all schemas"),
            "connected": True,
        }
