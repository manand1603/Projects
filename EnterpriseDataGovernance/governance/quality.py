"""Deterministic profiling and quality signals for demo and UC-backed assets."""

import re
from datetime import datetime, timezone


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _dimension(score, detail, severity="low", measured=True):
    return {
        "score": round(max(0, min(100, score)), 1),
        "detail": detail,
        "severity": severity,
        "measured": measured,
    }


def profile(asset, platform):
    result = platform.profile_asset(asset)
    if "profile" in result:
        stats = result["profile"]
        row_count = int(stats.get("row_count") or 0)
        nulls = [int(value or 0) for key, value in stats.items() if key.endswith("_nulls")]
        total_cells = row_count * len(asset.get("columns", []))
        completeness = 100 if total_cells == 0 else 100 * (1 - sum(nulls) / total_cells)
        distinct = [
            int(value or 0) for key, value in stats.items() if key.endswith("_distinct")
        ]
        uniqueness = 100 if not distinct else 100 * sum(
            min(1, count / max(1, row_count)) for count in distinct
        ) / len(distinct)
        dimensions = {
            "completeness": _dimension(completeness, f"{sum(nulls)} null values across profiled columns."),
            "uniqueness": _dimension(uniqueness, "Distinctness measured on identifier-like columns."),
            "validity": _dimension(100, "No configured domain rules for this table.", measured=False),
            "accuracy": _dimension(100, "No authoritative reference source is configured.", measured=False),
            "consistency": _dimension(100, "Cross-table rules are not configured.", measured=False),
            "timeliness": _dimension(100, "Freshness requires a configured timestamp rule.", measured=False),
        }
    else:
        rows = result.get("rows", [])
        row_count = result.get("row_count", len(rows))
        columns = [column["name"] for column in asset.get("columns", [])]
        total = max(1, row_count * max(1, len(columns)))
        nulls = sum(
            1 for row in rows for column in columns
            if row.get(column) is None or row.get(column) == ""
        )
        id_columns = [
            column for column in columns
            if column.casefold().endswith(("_id", "_key", "_code"))
        ]
        duplicate_count = sum(
            len(values) - len(set(values))
            for values in (
                [row.get(column) for row in rows if row.get(column) is not None]
                for column in id_columns
            )
        )
        invalid = 0
        for row in rows:
            for column in columns:
                value = row.get(column)
                lowered = column.casefold()
                if value is not None and "email" in lowered and not EMAIL.match(str(value)):
                    invalid += 1
                if value is not None and ("score" in lowered or "amount" in lowered):
                    try:
                        if float(value) < 0 or ("score" in lowered and float(value) > 100):
                            invalid += 1
                    except (TypeError, ValueError):
                        invalid += 1
        dimensions = {
            "completeness": _dimension(100 * (1 - nulls / total), f"{nulls} null or empty cells in sample."),
            "uniqueness": _dimension(100 * (1 - duplicate_count / max(1, len(rows))), f"{duplicate_count} duplicate identifier values."),
            "validity": _dimension(100 * (1 - invalid / max(1, len(rows))), f"{invalid} invalid values found by basic email and numeric-range checks.", "high" if invalid else "low"),
            "accuracy": _dimension(100, "No authoritative reference source is configured.", measured=False),
            "consistency": _dimension(100, "No configured cross-product referential rules.", measured=False),
            "timeliness": _dimension(100, "No freshness SLA is configured.", measured=False),
        }
    weights = {
        "completeness": .25, "uniqueness": .2, "validity": .25,
        "accuracy": .05, "consistency": .1, "timeliness": .15,
    }
    active_weight = sum(weight for key, weight in weights.items() if dimensions[key]["measured"])
    score = round(sum(
        dimensions[key]["score"] * weight
        for key, weight in weights.items()
        if dimensions[key]["measured"]
    ) / max(active_weight, 1), 1)
    history = asset.get("history", [])
    prior = history[-2]["quality_score"] if len(history) > 1 else score
    latest = history[-1]["quality_score"] if history else score
    volume_prior = history[-1]["row_count"] if history else row_count
    anomalies = []
    if score < prior - 10 or (len(history) > 1 and latest < prior - 10):
        current = score if score < prior - 10 else latest
        anomalies.append({"type": "quality_degradation", "severity": "high", "detail": f"Quality score fell from {prior} to {current}."})
    if volume_prior and abs(row_count - volume_prior) / volume_prior > .2:
        anomalies.append({"type": "volume_change", "severity": "medium", "detail": f"Profiled row count changed from {volume_prior} to {row_count}."})
    if any(item["severity"] == "high" for item in dimensions.values()):
        anomalies.append({"type": "quality_rule_failure", "severity": "high", "detail": "One or more quality dimensions need investigation."})
    return {
        "score": score,
        "row_count": row_count,
        "dimensions": dimensions,
        "anomalies": anomalies,
        "history": history,
        "profiled_at": datetime.now(timezone.utc).isoformat(),
    }
