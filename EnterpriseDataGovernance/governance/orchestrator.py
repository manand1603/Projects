"""Supervisor that coordinates discovery, profiling, investigation and reporting."""

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from uuid import uuid4

from .agents import (
    AnomalyAgent, DiscoveryAgent, GovernanceAgent, QualityAgent,
    RecommendationAgent, ReportingAgent, RootCauseAgent,
)
from .audit import write_event


class Supervisor:
    def __init__(self, platform, environ=None):
        environ = os.environ if environ is None else environ
        self.platform = platform
        self.api_key = environ.get("OPENAI_API_KEY", "")
        self.base_url = environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = environ.get("OPENAI_MODEL", "gpt-4o-mini")
        self.audit_path = environ.get("GOVERNANCE_AUDIT_PATH")
        self.discovery = DiscoveryAgent()
        self.quality = QualityAgent(platform)
        self.anomaly = AnomalyAgent()
        self.root_cause = RootCauseAgent()
        self.recommendation = RecommendationAgent()
        self.governance = GovernanceAgent()
        self.reporting = ReportingAgent()
        self._approval_records = {}

    def dashboard(self):
        assets = self.platform.discover_assets()
        discovery = self.discovery.run(assets)
        quality = self.quality.run(assets)
        anomalies = self.anomaly.run(quality)
        governance_findings = self.governance.run(assets)
        average = round(sum(result["score"] for result in quality.values()) / max(1, len(quality)), 1)
        dashboard = {
            "assets": [
                {
                    **asset,
                    "quality": quality[asset["full_name"]],
                    "lineage": {"upstream": asset.get("upstream", []), "downstream": []},
                }
                for asset in assets
            ],
            "average_quality": average,
            "anomalies": anomalies,
            "root_causes": self.root_cause.run(assets, quality),
            "recommendations": self.recommendation.run(assets, quality),
            "governance_findings": governance_findings,
            "unassigned_assets": discovery["unassigned"],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
        dashboard["report"] = self.reporting.run(dashboard)
        write_event({"type": "dashboard_refresh", "asset_count": len(assets), "anomaly_count": len(anomalies)}, self.audit_path)
        return dashboard

    def _answer_from_evidence(self, question, dashboard):
        q = question.casefold()
        if any(word in q for word in ("lowest", "quality score", "quality scores")):
            ordered = sorted(dashboard["assets"], key=lambda asset: asset["quality"]["score"])
            return "Lowest quality products: " + "; ".join(
                f"{asset['full_name']} ({asset['quality']['score']}/100)"
                for asset in ordered[:3]
            )
        if any(word in q for word in ("caused", "root cause", "why")):
            matches = [item for item in dashboard["root_causes"] if item["asset"].rsplit(".", 1)[-1] in q]
            selected = matches or dashboard["root_causes"]
            return "Root-cause evidence: " + ("; ".join(
                f"{item['asset']}: {' '.join(item['evidence'])}" for item in selected
            ) if selected else "No active quality degradation was detected.")
        if "upstream" in q or "lineage" in q:
            return "; ".join(
                f"{asset['full_name']}: {', '.join(asset['lineage']['upstream']) or 'no upstream lineage recorded'}"
                for asset in dashboard["assets"]
            )
        if "schema" in q:
            return "Unity Catalog metadata currently provides the discovered schema. Historical schema-change tracking requires a configured metadata snapshot or system-table feed."
        if "recommend" in q or "corrective" in q or "action" in q:
            return "; ".join(
                f"{item['asset']}: {item['action']} (approval required)"
                for item in dashboard["recommendations"]
            ) or "No corrective actions are currently recommended."
        if "report" in q or "monthly" in q:
            report = dashboard["report"]
            return (f"{report['title']}: {report['asset_count']} assets, average quality "
                    f"{report['average_quality']}/100, {report['open_anomalies']} anomalies, "
                    f"{report['governance_findings']} governance findings.")
        return (
            f"Monitoring {len(dashboard['assets'])} data products with average quality "
            f"{dashboard['average_quality']}/100. There are {len(dashboard['anomalies'])} "
            f"anomalies and {len(dashboard['governance_findings'])} governance findings. "
            "Ask about lowest quality, root cause, lineage, recommendations, or a report."
        )

    def _llm_answer(self, question, dashboard):
        if not self.api_key:
            return None
        tools = [{
            "type": "function",
            "function": {
                "name": "inspect_governance_evidence",
                "description": "Retrieve the latest governed asset, quality, anomaly, lineage, and recommendation evidence.",
                "parameters": {
                    "type": "object",
                    "properties": {"asset_name": {"type": "string"}},
                    "additionalProperties": False,
                },
            },
        }]
        messages = [
            {"role": "system", "content": "Answer enterprise data governance questions only from supplied platform evidence. Never claim an action was executed. Remediations require human approval. Include evidence and uncertainty; do not reveal hidden reasoning."},
            {"role": "user", "content": question},
        ]
        evidence = json.dumps({
            "assets": [
                {
                    "full_name": asset["full_name"],
                    "owner": asset.get("owner"),
                    "comment": asset.get("comment"),
                    "tags": asset.get("tags", {}),
                    "columns": asset.get("columns", []),
                    "lineage": asset.get("lineage", {}),
                    "quality": asset.get("quality", {}),
                }
                for asset in dashboard["assets"]
            ],
            "anomalies": dashboard["anomalies"],
            "root_causes": dashboard["root_causes"],
            "recommendations": dashboard["recommendations"],
            "governance_findings": dashboard["governance_findings"],
            "report": dashboard["report"],
        }, ensure_ascii=False)[:24000]
        for _ in range(3):
            payload = json.dumps({
                "model": self.model, "messages": messages, "tools": tools,
                "tool_choice": "auto" if any(item.get("role") == "tool" for item in messages) else "required",
            }).encode("utf-8")
            request = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=payload,
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    result = json.loads(response.read().decode("utf-8"))
                message = result["choices"][0]["message"]
                calls = message.get("tool_calls") or []
                if not calls:
                    content = message.get("content")
                    if not isinstance(content, str) or not content.strip():
                        raise ValueError("The model returned no answer.")
                    return content
                messages.append(message)
                for call in calls:
                    call_id = call.get("id")
                    function = call.get("function", {})
                    if function.get("name") != "inspect_governance_evidence":
                        raise ValueError("The model requested an unsupported tool.")
                    arguments = json.loads(function.get("arguments", "{}"))
                    if not isinstance(arguments, dict):
                        raise ValueError("Tool arguments must be a JSON object.")
                    asset_name = arguments.get("asset_name")
                    tool_result = evidence
                    if asset_name:
                        matched = [
                            asset for asset in dashboard["assets"]
                            if asset_name.casefold() in asset["full_name"].casefold()
                        ]
                        if not matched:
                            tool_result = json.dumps({"error": "No matching governed asset."})
                        else:
                            tool_result = json.dumps({
                                "assets": [{
                                    "full_name": asset["full_name"],
                                    "quality": asset["quality"],
                                    "lineage": asset["lineage"],
                                } for asset in matched],
                                "anomalies": [item for item in dashboard["anomalies"] if any(asset["full_name"] == item["asset"] for asset in matched)],
                                "recommendations": [item for item in dashboard["recommendations"] if any(asset["full_name"] == item["asset"] for asset in matched)],
                            }, ensure_ascii=False)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": tool_result,
                    })
            except (urllib.error.URLError, urllib.error.HTTPError, KeyError, IndexError, TypeError, json.JSONDecodeError, ValueError) as error:
                raise RuntimeError(f"AI response generation failed: {error}") from error
        raise RuntimeError("The AI agent exceeded its tool-call limit without answering.")

    def investigate(self, question):
        if not isinstance(question, str) or not question.strip() or len(question) > 4000:
            raise ValueError("Question must be between 1 and 4,000 characters.")
        dashboard = self.dashboard()
        answer = self._llm_answer(question.strip(), dashboard)
        if not answer:
            answer = self._answer_from_evidence(question.strip(), dashboard)
        run_id = str(uuid4())
        result = {
            "run_id": run_id,
            "answer": answer,
            "evidence": dashboard,
            "steps": ["Discovered Unity Catalog data products", "Profiled quality dimensions", "Checked anomalies and governance", "Compiled lineage-aware evidence", "Generated response"],
        }
        write_event({"type": "investigation", "run_id": run_id, "question": question[:500], "steps": result["steps"]}, self.audit_path)
        return result

    def approve(self, recommendation_index):
        dashboard = self.dashboard()
        recommendations = dashboard["recommendations"]
        if type(recommendation_index) is not int or not 0 <= recommendation_index < len(recommendations):
            raise ValueError("Unknown recommendation.")
        recommendation = recommendations[recommendation_index]
        approval_id = str(uuid4())
        record = {**recommendation, "approval_id": approval_id, "status": "approved_for_human_execution"}
        self._approval_records[approval_id] = record
        write_event({"type": "remediation_approval", **record}, self.audit_path)
        return record
