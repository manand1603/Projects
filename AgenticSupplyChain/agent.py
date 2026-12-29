#!/usr/bin/env python3
"""Read-only, tool-using assistant for sample food-supply-chain shipments."""

import argparse
import json
import os
from pathlib import Path
import urllib.request


DATA_PATH = Path(__file__).parent / "data" / "shipments.json"
MAX_TOOL_ROUNDS = 6

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "list_shipments",
            "description": "List shipments, optionally filtered by status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "description": "Optional status filter, such as in_transit.",
                    }
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_shipment",
            "description": "Get the full record for one shipment by ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shipment_id": {"type": "string"},
                },
                "required": ["shipment_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "assess_shipment_risk",
            "description": "Assess delay and cold-chain risk for one shipment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shipment_id": {"type": "string"},
                },
                "required": ["shipment_id"],
                "additionalProperties": False,
            },
        },
    },
]


def load_shipments():
    with DATA_PATH.open(encoding="utf-8") as data_file:
        shipments = json.load(data_file)
    if not isinstance(shipments, list):
        raise ValueError("Shipment data must be a JSON array.")
    return shipments


def find_shipment(shipment_id, shipments=None):
    shipments = load_shipments() if shipments is None else shipments
    for shipment in shipments:
        if shipment.get("shipment_id") == shipment_id:
            return shipment
    raise ValueError(f"Unknown shipment ID: {shipment_id}")


def assess_shipment_risk(shipment):
    if shipment.get("status") == "delivered":
        return {
            "shipment_id": shipment["shipment_id"],
            "risk": "low",
            "reasons": ["Shipment is already delivered."],
        }

    reasons = []
    temperature_excursion = False
    delay_days = shipment.get("delay_days", 0)
    if delay_days > 0:
        reasons.append(f"Shipment is {delay_days} day(s) behind schedule.")

    temperature = shipment.get("temperature_celsius")
    temperature_limit = shipment.get("temperature_limit_celsius")
    if temperature is not None and temperature_limit is not None:
        if temperature > temperature_limit:
            temperature_excursion = True
            reasons.append(
                f"Temperature is {temperature} degrees C, above the "
                f"{temperature_limit} degrees C limit."
            )

    if temperature_excursion or delay_days > 2:
        risk = "high"
    elif delay_days > 0:
        risk = "medium"
    else:
        risk = "low"
        reasons.append("No delay or temperature excursion is recorded.")

    return {
        "shipment_id": shipment["shipment_id"],
        "risk": risk,
        "reasons": reasons,
    }


def execute_tool(name, arguments):
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be a JSON object.")

    if name == "list_shipments":
        shipments = load_shipments()
        status = arguments.get("status")
        if status is not None:
            shipments = [
                shipment
                for shipment in shipments
                if shipment.get("status", "").casefold() == status.casefold()
            ]
        return shipments

    if name == "get_shipment":
        shipment_id = arguments.get("shipment_id")
        if not isinstance(shipment_id, str):
            raise ValueError("shipment_id must be a string.")
        return find_shipment(shipment_id)

    if name == "assess_shipment_risk":
        shipment_id = arguments.get("shipment_id")
        if not isinstance(shipment_id, str):
            raise ValueError("shipment_id must be a string.")
        return assess_shipment_risk(find_shipment(shipment_id))

    raise ValueError(f"Unknown tool: {name}")


class ShipmentAgent:
    def __init__(self, api_key, base_url, model):
        if not api_key:
            raise ValueError("Set OPENAI_API_KEY before running the assistant.")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    def _chat_completion(self, messages):
        payload = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "tools": TOOL_DEFINITIONS,
                "tool_choice": "auto",
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
        try:
            return result["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("The model returned an invalid chat response.") from error

    def run(self, goal):
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a food supply-chain operations assistant. Use the "
                    "provided read-only tools to investigate the user's request. "
                    "Base factual claims only on tool results; clearly label "
                    "recommendations as suggestions. Never claim to have changed "
                    "records or contacted anyone."
                ),
            },
            {"role": "user", "content": goal},
        ]

        for _ in range(MAX_TOOL_ROUNDS):
            assistant_message = self._chat_completion(messages)
            tool_calls = assistant_message.get("tool_calls") or []
            if not tool_calls:
                content = assistant_message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise ValueError("The model returned no final answer.")
                return content

            messages.append(assistant_message)
            for tool_call in tool_calls:
                if not isinstance(tool_call, dict):
                    raise ValueError("The model returned an invalid tool call.")
                call_id = tool_call.get("id")
                if not isinstance(call_id, str) or not call_id:
                    raise ValueError("The model returned a tool call without an ID.")
                try:
                    function = tool_call["function"]
                    name = function["name"]
                    arguments = json.loads(function["arguments"])
                    result = execute_tool(name, arguments)
                except (KeyError, TypeError, json.JSONDecodeError, ValueError) as error:
                    result = {"error": str(error)}

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        raise RuntimeError(
            f"The agent reached its limit of {MAX_TOOL_ROUNDS} tool rounds "
            "without producing a final answer."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("goal", help="Question or objective for the assistant.")
    args = parser.parse_args()

    agent = ShipmentAgent(
        api_key=os.environ.get("OPENAI_API_KEY"),
        base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
    )
    print(agent.run(args.goal))


if __name__ == "__main__":
    main()
