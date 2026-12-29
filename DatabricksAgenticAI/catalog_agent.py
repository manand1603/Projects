"""Read-only, multi-step natural-language analytics over governed data assets."""

import json
import re
import urllib.error
import urllib.request

from data_platform import MAX_RESULT_ROWS, DataPlatform


MAX_TOOL_ROUNDS = 6
MAX_SQL_LENGTH = 10_000
FORBIDDEN_SQL = re.compile(
    r"\b(ALTER|ANALYZE|ATTACH|BEGIN|CALL|CANCEL|COMMENT|COMMIT|"
    r"COPY|CREATE|DELETE|DETACH|DROP|EXEC|EXECUTE|EXPORT|GRANT|IMPORT|INSERT|INTO|"
    r"MERGE|OPTIMIZE|REFRESH|REPAIR|REVOKE|ROLLBACK|SET|SHOW|"
    r"TRUNCATE|UNCACHE|UPDATE|USE|VACUUM)\b",
    re.IGNORECASE,
)
SAFE_SQL_FUNCTIONS = {
    "abs", "approx_count_distinct", "avg", "ceil", "ceiling", "coalesce",
    "concat", "concat_ws", "count", "current_date", "current_timestamp",
    "date_add", "date_format", "date_sub", "date_trunc", "datediff", "day",
    "explode", "extract", "first_value", "floor", "greatest", "hour",
    "ifnull", "lag", "last_value", "lead", "least", "length", "lower",
    "ltrim", "max", "min", "month", "ntile", "nullif", "rank",
    "regexp_extract", "regexp_replace", "replace", "round", "row_number",
    "rtrim", "size", "split", "substr", "substring", "sum", "to_date",
    "to_timestamp", "trim", "try_cast", "try_to_timestamp", "upper", "year",
    "dense_rank", "cast",
}
NON_FUNCTION_PARENS = {
    "as", "exists", "in", "not", "over", "select", "when",
}
FROM_CLAUSE_END = re.compile(
    r"\s*(WHERE|GROUP\s+BY|ORDER\s+BY|HAVING|LIMIT|QUALIFY|WINDOW|"
    r"UNION|EXCEPT|INTERSECT|FETCH|OFFSET|SORT\s+BY|DISTRIBUTE\s+BY|"
    r"CLUSTER\s+BY)\b",
    re.IGNORECASE,
)


def _has_comma_join(sql):
    for match in re.finditer(r"\bFROM\b", sql, re.IGNORECASE):
        depth = 0
        index = match.end()
        while index < len(sql):
            char = sql[index]
            if char == "(":
                depth += 1
            elif char == ")":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0:
                if FROM_CLAUSE_END.match(sql, index):
                    break
                if char == ",":
                    return True
            index += 1
    return False

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "discover_data_products",
            "description": (
                "Discover available Unity Catalog data products and their "
                "table descriptions and columns. Call before writing SQL."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_read_only_query",
            "description": (
                "Validate and execute a read-only SELECT query against "
                "discovered Unity Catalog data products."
            ),
            "parameters": {
                "type": "object",
                "properties": {"sql": {"type": "string"}},
                "required": ["sql"],
                "additionalProperties": False,
            },
        },
    },
]


def _unquote_identifier(identifier):
    return ".".join(
        part.strip("`").replace("``", "`") for part in identifier.split(".")
    ).casefold()


def validate_read_only_sql(sql, assets, demo=False):
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("SQL must be a non-empty string.")
    if len(sql) > MAX_SQL_LENGTH:
        raise ValueError(f"SQL exceeds the {MAX_SQL_LENGTH}-character limit.")
    statement = sql.strip()
    if ";" in statement:
        raise ValueError("Only one SQL statement is allowed; remove semicolons.")
    if re.search(r"--|/\*|\*/|#", statement):
        raise ValueError("SQL comments are not allowed.")

    masked = re.sub(r"'(?:''|[^'])*'", "''", statement)
    if not re.match(r"^(SELECT|WITH)\b", masked, re.IGNORECASE):
        raise ValueError("Only SELECT queries and SELECT-based CTEs are allowed.")
    if FORBIDDEN_SQL.search(masked):
        raise ValueError("SQL contains a prohibited operation.")
    if _has_comma_join(masked):
        raise ValueError("Comma-style joins are not supported.")
    called_names = {
        name.strip("`").casefold()
        for name in re.findall(r"(`?[A-Za-z_][\w$]*`?)\s*\(", masked)
    } - NON_FUNCTION_PARENS
    unsafe_functions = called_names - SAFE_SQL_FUNCTIONS
    if unsafe_functions:
        raise ValueError(
            "SQL contains an unapproved function: "
            + ", ".join(sorted(unsafe_functions))
            + "."
        )

    known_names = {asset["full_name"].casefold() for asset in assets}
    demo_names = {asset["name"].casefold() for asset in assets} if demo else set()
    cte_names = {
        name.casefold()
        for name in re.findall(
            r"(?:\bWITH\b|,)\s*(`?[A-Za-z_][\w$]*`?)\s+AS\s*\(",
            masked,
            re.IGNORECASE,
        )
    }
    references = re.findall(
        r"\b(?:FROM|JOIN)\s+((?:`?[A-Za-z_][\w$]*`?\s*\.\s*)*"
        r"`?[A-Za-z_][\w$]*`?)",
        masked,
        re.IGNORECASE,
    )
    if not references:
        raise ValueError("Query must read at least one discovered data product.")
    for reference in references:
        normalized = re.sub(r"\s+", "", _unquote_identifier(reference))
        if normalized in cte_names:
            continue
        if normalized not in known_names and normalized not in demo_names:
            raise ValueError(
                f"Query references an undiscovered data product: {reference}."
            )
    return statement


class CatalogAgent:
    def __init__(self, data_platform=None, api_key="", base_url="", model=""):
        self.data_platform = data_platform or DataPlatform()
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    def _chat_completion(self, messages):
        payload = json.dumps({
            "model": self.model,
            "messages": messages,
            "tools": TOOLS,
            "tool_choice": "auto",
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            details = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"AI provider request failed ({error.code}): {details[:300]}"
            ) from error
        try:
            return result["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("The model returned an invalid chat response.") from error

    def run(self, question, history=None):
        if not self.api_key:
            raise ValueError(
                "Set OPENAI_API_KEY to enable natural-language agent responses."
            )
        messages = [{
            "role": "system",
            "content": (
                "You are a business analytics assistant connected to governed "
                "Unity Catalog data. Investigate user requests in multiple steps: "
                "discover data products first, inspect their descriptions/columns, "
                "then use run_read_only_query for evidence. Only query discovered "
                "tables; use fully qualified table names and efficient projections, "
                "filters, aggregates, and LIMIT clauses. Never invent results or "
                "claim a query succeeded unless its tool returned results. Explain "
                "the result in plain language, include relevant caveats and the "
                "data source used, and distinguish facts from suggestions. Never "
                "reveal hidden reasoning; provide a concise audit of steps instead."
            ),
        }]
        if isinstance(history, list):
            messages.extend(
                item for item in history[-10:]
                if isinstance(item, dict)
                and item.get("role") in ("user", "assistant")
                and isinstance(item.get("content"), str)
            )
        messages.append({"role": "user", "content": question})

        discovered_assets = []
        executions = []
        for _ in range(MAX_TOOL_ROUNDS):
            assistant_message = self._chat_completion(messages)
            tool_calls = assistant_message.get("tool_calls") or []
            if not tool_calls:
                content = assistant_message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise ValueError("The model returned no final answer.")
                return {
                    "answer": content,
                    "assets": discovered_assets,
                    "executions": executions,
                    "steps": [
                        "Interpreted the request",
                        *(
                            ["Discovered governed data products"]
                            if discovered_assets else []
                        ),
                        *(
                            ["Validated and executed a read-only query"]
                            if executions else []
                        ),
                        "Summarized the returned evidence",
                    ],
                }

            messages.append(assistant_message)
            for tool_call in tool_calls:
                call_id = tool_call.get("id") if isinstance(tool_call, dict) else None
                try:
                    if not call_id:
                        raise ValueError("The model returned a tool call without an ID.")
                    function = tool_call["function"]
                    name = function["name"]
                    arguments = json.loads(function["arguments"])
                    if not isinstance(arguments, dict):
                        raise ValueError("Tool arguments must be a JSON object.")
                    if name == "discover_data_products":
                        discovered_assets = self.data_platform.discover_assets()
                        result = discovered_assets
                    elif name == "run_read_only_query":
                        if not discovered_assets:
                            raise ValueError(
                                "Discover data products before running a query."
                            )
                        sql = validate_read_only_sql(
                            arguments.get("sql"),
                            discovered_assets,
                            demo=self.data_platform.demo,
                        )
                        result = self.data_platform.execute_query(sql)
                        executions.append({
                            "sql": sql,
                            "columns": result["columns"],
                            "rows": result["rows"],
                            "truncated": result["truncated"],
                            "statement_id": result.get("statement_id"),
                        })
                    else:
                        raise ValueError(f"Unknown tool: {name}")
                except (KeyError, TypeError, json.JSONDecodeError, ValueError) as error:
                    result = {"error": str(error)}
                except RuntimeError as error:
                    result = {"error": str(error)}

                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id or "invalid-tool-call",
                    "content": json.dumps(result, ensure_ascii=False),
                })

        raise RuntimeError(
            f"The agent reached its limit of {MAX_TOOL_ROUNDS} tool rounds "
            "without producing a final answer."
        )
