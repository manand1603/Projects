import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog_agent
import data_platform


class ReadOnlyQueryTests(unittest.TestCase):
    def setUp(self):
        self.platform = data_platform.DataPlatform({})
        self.assets = self.platform.discover_assets()

    def test_accepts_select_over_discovered_data_product(self):
        sql = "SELECT status, COUNT(*) AS shipments FROM demo.main.shipments GROUP BY status"

        self.assertEqual(
            catalog_agent.validate_read_only_sql(sql, self.assets, demo=True),
            sql,
        )

    def test_accepts_cte_referencing_discovered_data_product(self):
        sql = (
            "WITH delayed AS (SELECT shipment_id FROM demo.main.shipments "
            "WHERE delay_days > 0) SELECT shipment_id FROM delayed"
        )

        self.assertEqual(
            catalog_agent.validate_read_only_sql(sql, self.assets, demo=True),
            sql,
        )

    def test_rejects_mutation_and_multiple_statements(self):
        for sql in (
            "DELETE FROM demo.main.shipments",
            "SELECT * FROM demo.main.shipments; DROP TABLE shipments",
            "SELECT * FROM other.schema.customers",
            "SELECT * FROM demo.main.shipments, other.schema.customers",
            "SELECT privileged_udf() FROM demo.main.shipments",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                catalog_agent.validate_read_only_sql(sql, self.assets, demo=True)

    def test_demo_query_executes_against_sample_rows(self):
        result = self.platform.execute_query(
            "SELECT status, COUNT(*) AS total FROM demo.main.shipments "
            "GROUP BY status ORDER BY status"
        )

        self.assertEqual(result["columns"], ["status", "total"])
        self.assertEqual(
            {row[0]: row[1] for row in result["rows"]},
            {"delayed": 1, "delivered": 1, "in_transit": 2},
        )


class CatalogAgentTests(unittest.TestCase):
    def test_discovers_validates_queries_and_returns_audit_details(self):
        discover_message = {
            "role": "assistant",
            "tool_calls": [{
                "id": "discover-1",
                "function": {
                    "name": "discover_data_products",
                    "arguments": "{}",
                },
            }],
        }
        query = "SELECT shipment_id, delay_days FROM demo.main.shipments WHERE delay_days > 0 LIMIT 10"
        query_message = {
            "role": "assistant",
            "tool_calls": [{
                "id": "query-1",
                "function": {
                    "name": "run_read_only_query",
                    "arguments": json.dumps({"sql": query}),
                },
            }],
        }
        final_message = {
            "role": "assistant",
            "content": "Two shipments have reported delays.",
        }
        agent = catalog_agent.CatalogAgent(
            data_platform=data_platform.DataPlatform({}),
            api_key="test-key",
            base_url="https://example.test/v1",
            model="test",
        )

        with patch.object(
            agent,
            "_chat_completion",
            side_effect=[discover_message, query_message, final_message],
        ) as chat:
            answer = agent.run("Which shipments are delayed?")

        self.assertIn("Two shipments", answer["answer"])
        self.assertEqual(answer["executions"][0]["sql"], query)
        self.assertEqual(len(answer["assets"]), 1)
        self.assertIn("Validated and executed a read-only query", answer["steps"])
        query_tool_result = chat.call_args_list[2].args[0][-1]
        self.assertEqual(query_tool_result["role"], "tool")
        self.assertIn('"rows"', query_tool_result["content"])


if __name__ == "__main__":
    unittest.main()
