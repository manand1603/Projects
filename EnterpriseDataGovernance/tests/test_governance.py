import unittest

from governance.agents import GovernanceAgent, RecommendationAgent
from governance.monitoring import MonitoringService
from governance.orchestrator import Supervisor
from governance.platform import DataPlatform
from governance.quality import profile


class DemoPlatform:
    def __init__(self):
        self.platform = DataPlatform({})
        self.assets = self.platform.discover_assets()

    def discover_assets(self):
        return self.assets

    def profile_asset(self, asset):
        return self.platform.profile_asset(asset)

    def status(self):
        return self.platform.status()


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.platform = DemoPlatform()
        self.audit_path = "/tmp/governance-test-audit.jsonl"

    def test_profile_detects_invalid_and_duplicate_supplier_ids(self):
        supplier = next(asset for asset in self.platform.assets if asset["name"] == "suppliers")
        result = profile(supplier, self.platform)
        self.assertLess(result["dimensions"]["validity"]["score"], 100)
        self.assertLess(result["dimensions"]["uniqueness"]["score"], 100)
        self.assertFalse(result["dimensions"]["accuracy"]["measured"])
        self.assertTrue(result["anomalies"])

    def test_supervisor_reports_quality_lineage_and_actions(self):
        supervisor = Supervisor(self.platform, {"GOVERNANCE_AUDIT_PATH": self.audit_path})
        dashboard = supervisor.dashboard()
        self.assertEqual(len(dashboard["assets"]), 3)
        self.assertTrue(dashboard["root_causes"])
        self.assertTrue(dashboard["recommendations"])
        supplier = next(asset for asset in dashboard["assets"] if asset["name"] == "suppliers")
        self.assertEqual(supplier["lineage"]["upstream"], ["enterprise_demo.governance.supplier_ingest"])

    def test_investigation_is_evidence_grounded(self):
        supervisor = Supervisor(self.platform, {"GOVERNANCE_AUDIT_PATH": self.audit_path})
        result = supervisor.investigate("Which data products have the lowest quality scores?")
        self.assertIn("suppliers", result["answer"])
        self.assertEqual(len(result["steps"]), 5)

    def test_approval_records_human_execution_gate_only(self):
        supervisor = Supervisor(self.platform, {"GOVERNANCE_AUDIT_PATH": self.audit_path})
        result = supervisor.approve(0)
        self.assertEqual(result["status"], "approved_for_human_execution")
        self.assertTrue(result["requires_approval"])
        with self.assertRaises(ValueError):
            supervisor.approve(-1)
        with self.assertRaises(ValueError):
            supervisor.approve(True)

    def test_demo_governance_checks_and_status(self):
        self.assertEqual(self.platform.status()["mode"], "demo")
        findings = GovernanceAgent().run(self.platform.assets)
        self.assertIsInstance(findings, list)
        self.assertTrue(RecommendationAgent().run(self.platform.assets, {
            asset["full_name"]: profile(asset, self.platform) for asset in self.platform.assets
        }))

    def test_monitor_refreshes_and_serves_a_snapshot(self):
        supervisor = Supervisor(self.platform, {"GOVERNANCE_AUDIT_PATH": self.audit_path})
        monitor = MonitoringService(supervisor, 300)
        snapshot = monitor.refresh()
        self.assertEqual(monitor.snapshot(), snapshot)
        with self.assertRaises(ValueError):
            MonitoringService(supervisor, 1)


if __name__ == "__main__":
    unittest.main()
