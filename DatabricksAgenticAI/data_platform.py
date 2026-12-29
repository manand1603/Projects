"""Unity Catalog and local-demo data access for the conversational assistant."""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


DATA_PATH = Path(__file__).parent / "data" / "shipments.json"
MAX_RESULT_ROWS = 200


class DatabricksError(RuntimeError):
    """Raised when a Unity Catalog or SQL warehouse request fails."""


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
                "Configure DATABRICKS_HOST, DATABRICKS_TOKEN, and "
                "DATABRICKS_WAREHOUSE_ID together."
            )
        if not self.demo and not (self.catalog and self.schema):
            raise ValueError("Set DATABRICKS_CATALOG and DATABRICKS_SCHEMA.")

    def _request(self, method, path, payload=None):
        url = f"{self.host}{path}"
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read()
        except urllib.error.HTTPError as error:
            details = error.read().decode("utf-8", errors="replace")
            raise DatabricksError(
                f"Databricks request failed ({error.code}): {details[:500]}"
            ) from error
        except urllib.error.URLError as error:
            raise DatabricksError(f"Could not reach Databricks: {error.reason}") from error
        try:
            return json.loads(data.decode("utf-8")) if data else {}
        except json.JSONDecodeError as error:
            raise DatabricksError("Databricks returned invalid JSON.") from error

    def discover_assets(self):
        if self.demo:
            return [{
                "full_name": "demo.main.shipments",
                "name": "shipments",
                "catalog_name": "demo",
                "schema_name": "main",
                "table_type": "DEMO",
                "comment": "Sample food shipment status, delivery, and cold-chain data.",
                "columns": [
                    {"name": "shipment_id", "type_text": "STRING"},
                    {"name": "product", "type_text": "STRING"},
                    {"name": "quantity_kg", "type_text": "DOUBLE"},
                    {"name": "origin", "type_text": "STRING"},
                    {"name": "destination", "type_text": "STRING"},
                    {"name": "status", "type_text": "STRING"},
                    {"name": "expected_delivery", "type_text": "DATE"},
                    {"name": "last_event", "type_text": "STRING"},
                    {"name": "delay_days", "type_text": "INT"},
                    {"name": "temperature_celsius", "type_text": "DOUBLE"},
                    {"name": "temperature_limit_celsius", "type_text": "DOUBLE"},
                ],
            }]

        tables = []
        page_token = None
        seen_tokens = set()
        while True:
            parameters = {
                "catalog_name": self.catalog,
                "schema_name": self.schema,
                "max_results": "100",
            }
            if page_token:
                parameters["page_token"] = page_token
            query = urllib.parse.urlencode(parameters)
            result = self._request(
                "GET", f"/api/2.1/unity-catalog/tables?{query}"
            )
            tables.extend(result.get("tables", []))
            next_page_token = result.get("next_page_token")
            if not next_page_token:
                break
            if next_page_token in seen_tokens:
                raise DatabricksError("Unity Catalog repeated a pagination token.")
            seen_tokens.add(next_page_token)
            page_token = next_page_token
        assets = []
        for table in tables:
            name = table.get("full_name")
            if not name:
                continue
            details = self._request(
                "GET",
                f"/api/2.1/unity-catalog/tables/{urllib.parse.quote(name, safe='')}",
            )
            assets.append({
                "full_name": name,
                "name": table.get("name", name.rsplit(".", 1)[-1]),
                "catalog_name": table.get("catalog_name", self.catalog),
                "schema_name": table.get("schema_name", self.schema),
                "table_type": table.get("table_type", "TABLE"),
                "comment": table.get("comment") or "No description provided.",
                "columns": [
                    {
                        "name": column.get("name", ""),
                        "type_text": column.get("type_text", "UNKNOWN"),
                        "comment": column.get("comment", ""),
                    }
                    for column in details.get("columns", [])
                ],
            })
        return assets

    def execute_query(self, sql):
        if self.demo:
            return self._execute_demo(sql)

        response = self._request("POST", "/api/2.0/sql/statements", {
            "statement": sql,
            "warehouse_id": self.warehouse_id,
            "catalog": self.catalog,
            "schema": self.schema,
            "wait_timeout": "10s",
            "on_wait_timeout": "CONTINUE",
            "format": "JSON_ARRAY",
            "disposition": "INLINE",
            "row_limit": MAX_RESULT_ROWS,
        })
        statement_id = response.get("statement_id")
        if not statement_id:
            raise DatabricksError("SQL warehouse did not return a statement ID.")
        state = response.get("status", {}).get("state")
        deadline = time.monotonic() + 30
        while state in ("PENDING", "RUNNING") and time.monotonic() < deadline:
            time.sleep(0.5)
            response = self._request(
                "GET",
                f"/api/2.0/sql/statements/{urllib.parse.quote(statement_id, safe='')}",
            )
            state = response.get("status", {}).get("state")
        if state in ("PENDING", "RUNNING"):
            path = (
                f"/api/2.0/sql/statements/"
                f"{urllib.parse.quote(statement_id, safe='')}/cancel"
            )
            try:
                self._request("POST", path, {})
            except DatabricksError as error:
                raise DatabricksError(
                    "SQL execution timed out and cancellation failed: "
                    f"{error}"
                ) from error
            raise DatabricksError("SQL execution timed out and was cancelled.")
        if state != "SUCCEEDED":
            error = response.get("status", {}).get("error", {})
            message = error.get("message", "SQL statement failed.")
            raise DatabricksError(message[:500])
        manifest = response.get("manifest", {}).get("schema", {}).get("columns", [])
        columns = [column.get("name", "") for column in manifest]
        rows = response.get("result", {}).get("data_array", [])
        return {
            "columns": columns,
            "rows": rows[:MAX_RESULT_ROWS],
            "truncated": len(rows) >= MAX_RESULT_ROWS,
            "statement_id": statement_id,
        }

    @staticmethod
    def _execute_demo(sql):
        import sqlite3

        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        with DATA_PATH.open(encoding="utf-8") as data_file:
            shipments = json.load(data_file)
        columns = list(shipments[0].keys()) if shipments else []
        column_sql = ", ".join(f'"{column}"' for column in columns)
        connection.execute(f"CREATE TABLE shipments ({column_sql})")
        placeholders = ", ".join("?" for _ in columns)
        connection.executemany(
            f"INSERT INTO shipments VALUES ({placeholders})",
            [[shipment.get(column) for column in columns] for shipment in shipments],
        )
        local_sql = re.sub(
            r"(?i)(`?demo\.main\.shipments`?)", "shipments", sql
        )
        try:
            cursor = connection.execute(local_sql)
            result_rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
            return {
                "columns": [description[0] for description in cursor.description or []],
                "rows": [[row[column] for column in [item[0] for item in cursor.description or []]]
                         for row in result_rows[:MAX_RESULT_ROWS]],
                "truncated": len(result_rows) > MAX_RESULT_ROWS,
                "statement_id": None,
            }
        finally:
            connection.close()

    def status(self):
        return {
            "mode": "demo" if self.demo else "databricks",
            "catalog": "demo" if self.demo else self.catalog,
            "schema": "main" if self.demo else self.schema,
            "connected": True,
        }
