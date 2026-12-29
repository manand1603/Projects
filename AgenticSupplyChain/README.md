# Agentic Supply Chain Assistant

A small, read-only AI agent that investigates food shipments and recommends
next steps. It uses an OpenAI-compatible chat-completions API and a handful of
local tools backed by sample shipment data. No blockchain network or third
party Python packages are needed.

## Run it

Requires Python 3.10+ and an API key for an OpenAI-compatible provider:

```bash
export OPENAI_API_KEY="your-api-key"
# Optional: set these when using a different compatible provider or model.
export OPENAI_BASE_URL="https://api.openai.com/v1"
export OPENAI_MODEL="gpt-4o-mini"

python agent.py "Which shipments need attention, and what should we do?"
```

The agent can list shipments, inspect a shipment, and assess delay or cold-chain
risk. Its tools are read-only: it does not change shipment records, contact
carriers, or make operational decisions. Recommendations are based only on the
included demo data and should be verified before use.

## Run tests

```bash
python -m unittest discover -s tests -v
```

The test suite uses only the Python standard library and does not make API
requests.
