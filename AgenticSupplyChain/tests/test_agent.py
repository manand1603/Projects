import json
import sys
import threading
import unittest
import urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent
import web_app


class ShipmentToolsTests(unittest.TestCase):
    def test_assesses_temperature_excursion_as_high_risk(self):
        result = agent.execute_tool(
            "assess_shipment_risk", {"shipment_id": "FS-1002"}
        )

        self.assertEqual(result["risk"], "high")
        self.assertTrue(any("Temperature" in reason for reason in result["reasons"]))

    def test_filters_shipments_by_status_case_insensitively(self):
        result = agent.execute_tool("list_shipments", {"status": "DELAYED"})

        self.assertEqual([shipment["shipment_id"] for shipment in result], ["FS-1003"])

    def test_unknown_shipment_is_reported(self):
        with self.assertRaisesRegex(ValueError, "Unknown shipment ID"):
            agent.execute_tool("get_shipment", {"shipment_id": "missing"})


class ShipmentAgentTests(unittest.TestCase):
    def test_uses_tool_results_before_returning_final_answer(self):
        tool_message = {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call-1",
                    "function": {
                        "name": "assess_shipment_risk",
                        "arguments": json.dumps({"shipment_id": "FS-1002"}),
                    },
                }
            ],
        }
        final_message = {
            "role": "assistant",
            "content": "FS-1002 is high risk due to a temperature excursion.",
        }
        shipment_agent = agent.ShipmentAgent("test-key", "https://example.test/v1", "test")

        with patch.object(
            shipment_agent,
            "_chat_completion",
            side_effect=[tool_message, final_message],
        ) as chat:
            answer = shipment_agent.run("Check FS-1002.")

        self.assertIn("high risk", answer)
        self.assertEqual(chat.call_count, 2)
        tool_result = chat.call_args_list[1].args[0][-1]
        self.assertEqual(tool_result["role"], "tool")
        self.assertIn('"risk": "high"', tool_result["content"])

    def test_requires_api_key(self):
        with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
            agent.ShipmentAgent("", "https://example.test/v1", "test")


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), web_app.DashboardHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def test_shipment_endpoint_includes_risk_assessments(self):
        with urllib.request.urlopen(f"{self.base_url}/api/shipments") as response:
            result = json.load(response)

        shipments = {shipment["shipment_id"]: shipment for shipment in result["shipments"]}
        self.assertEqual(shipments["FS-1002"]["risk"], "high")
        self.assertEqual(shipments["FS-1001"]["risk"], "low")

    def test_dashboard_and_assets_are_served(self):
        for path, expected in (
            ("/", "Shipment intelligence"),
            ("/styles.css", ".sidebar"),
            ("/app.js", "loadShipments"),
        ):
            with self.subTest(path=path), urllib.request.urlopen(self.base_url + path) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(expected, response.read().decode())

    def test_chat_endpoint_returns_assistant_answer(self):
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=json.dumps({"goal": "Check for delays."}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}), patch.object(
            web_app.agent.ShipmentAgent, "run", return_value="One shipment is delayed."
        ):
            with urllib.request.urlopen(request) as response:
                result = json.load(response)

        self.assertEqual(result["answer"], "One shipment is delayed.")


if __name__ == "__main__":
    unittest.main()
