"""Focused governance agents coordinated by the supervisor."""

from .quality import profile


class DiscoveryAgent:
    def run(self, assets):
        return {
            "assets": assets,
            "count": len(assets),
            "unassigned": [asset["full_name"] for asset in assets if not asset.get("owner") or asset.get("owner") == "Unassigned"],
        }


class QualityAgent:
    def __init__(self, platform):
        self.platform = platform

    def run(self, assets):
        results = {}
        for asset in assets:
            results[asset["full_name"]] = profile(asset, self.platform)
        return results


class AnomalyAgent:
    def run(self, quality):
        return [
            {"asset": name, **anomaly}
            for name, result in quality.items()
            for anomaly in result["anomalies"]
        ]


class RootCauseAgent:
    def run(self, assets, quality):
        by_name = {asset["full_name"]: asset for asset in assets}
        findings = []
        for name, result in quality.items():
            if not result["anomalies"]:
                continue
            asset = by_name[name]
            upstream = asset.get("upstream", [])
            failing_dimensions = [
                key for key, value in result["dimensions"].items()
                if value["measured"] and value["score"] < 90
            ]
            evidence = [result["anomalies"][0]["detail"]]
            evidence.extend(
                f"{dimension}: {result['dimensions'][dimension]['detail']}"
                for dimension in failing_dimensions
            )
            if upstream:
                evidence.append("Upstream dependencies to inspect: " + ", ".join(upstream))
            else:
                evidence.append("No upstream lineage was returned for this asset.")
            findings.append({
                "asset": name,
                "likely_causes": [
                    "Check the latest ingestion run and source-to-target mapping.",
                    *([f"Inspect upstream product(s): {', '.join(upstream)}"] if upstream else []),
                ],
                "evidence": evidence,
            })
        return findings


class RecommendationAgent:
    def run(self, assets, quality):
        recommendations = []
        for asset in assets:
            result = quality[asset["full_name"]]
            for dimension, details in result["dimensions"].items():
                if details["measured"] and details["score"] < 90:
                    recommendations.append({
                        "asset": asset["full_name"],
                        "dimension": dimension,
                        "action": {
                            "completeness": "Quarantine incomplete records and validate required source fields.",
                            "uniqueness": "Deduplicate on the declared business key and alert the source owner.",
                            "validity": "Apply domain validation at ingestion and route rejected values for review.",
                            "consistency": "Reconcile the affected product against its upstream reference data.",
                            "timeliness": "Check pipeline schedule, late-arriving data, and freshness SLA.",
                        }[dimension],
                        "requires_approval": True,
                        "status": "pending_approval",
                    })
        return recommendations


class GovernanceAgent:
    def run(self, assets):
        findings = []
        for asset in assets:
            tags = asset.get("tags") or {}
            classification = tags.get("classification") or tags.get("data_classification")
            if not asset.get("owner") or asset.get("owner") == "Unassigned":
                findings.append({"asset": asset["full_name"], "type": "missing_owner", "severity": "medium", "detail": "No accountable owner is recorded."})
            if not classification:
                findings.append({"asset": asset["full_name"], "type": "missing_classification", "severity": "medium", "detail": "No data classification tag is recorded."})
        return findings


class ReportingAgent:
    def run(self, dashboard):
        return {
            "title": "Enterprise data quality and governance summary",
            "asset_count": len(dashboard["assets"]),
            "average_quality": dashboard["average_quality"],
            "open_anomalies": len(dashboard["anomalies"]),
            "governance_findings": len(dashboard["governance_findings"]),
            "generated_at": dashboard["generated_at"],
        }
