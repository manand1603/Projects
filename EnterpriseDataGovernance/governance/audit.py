"""Append-only JSONL audit trail for agent runs and approval decisions."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock


_LOCK = Lock()


def write_event(event, path=None):
    target = Path(path or os.environ.get(
        "GOVERNANCE_AUDIT_PATH", Path(__file__).resolve().parents[1] / "audit.jsonl"
    ))
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), **event}
    with _LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
