# Fieldwork — Shipment intelligence

A local shipment dashboard and read-only AI assistant for food-supply-chain
operations. Review sample shipment status and cold-chain risk, search shipments,
or ask the assistant to investigate records and suggest next steps. No blockchain
network or third-party Python packages are needed.

## Run the web app

Requires Python 3.10+. Start the dashboard from this directory:

```bash
cd AgenticSupplyChain
python web_app.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Shipment data and the
dashboard work without an API key. To use the assistant, set an API key for an
OpenAI-compatible provider before starting the server:

```bash
export OPENAI_API_KEY="your-api-key"
# Optional: set these when using a different compatible provider or model.
export OPENAI_BASE_URL="https://api.openai.com/v1"
export OPENAI_MODEL="gpt-4o-mini"
```

The web server binds to localhost only. The assistant can list shipments,
inspect a shipment, and assess delay or cold-chain risk. Its tools are read-only:
it does not change shipment records or contact carriers. Recommendations use
the included demo data and should be verified before use.

The original command-line interface is still available:

```bash
python agent.py "Which shipments need attention, and what should we do?"
```

## Run tests

```bash
python -m unittest discover -s tests -v
```

The test suite uses only the Python standard library and does not make API
requests.
