"""Record real Planning LLM responses once, then replay them to measure code-only changes.

Replay answers exactly the recorded response for the same (system, data, schema) key. A repair
request whose payload changed because Planning code changed can optionally use a *loose* match
(same recipe set, same call kind); such answers are flagged so code-effect results never claim
an exact replay.
"""
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from time import perf_counter

from ..runtime import ExternalFailure


def request_key(system, data, schema):
    return hashlib.sha256(json.dumps([system, data, schema], sort_keys=True, ensure_ascii=False,
                                     default=str).encode()).hexdigest()


def loose_key(data):
    kind = "repair" if "repair_only" in data else "proposal"
    return kind + ":" + ",".join(sorted(r.get("recipe_id", "") for r in data.get("recipes", [])))


@dataclass
class CallBudget:
    limit: int
    used: int = 0
    log: list = field(default_factory=list)

    def take(self, purpose):
        if self.used >= self.limit:
            raise ExternalFailure("EVAL_BUDGET_EXHAUSTED")
        self.used += 1
        self.log.append(purpose)


class RecordingProvider:
    """Wraps the real provider; every completed or failed paid call is appended to a JSONL file."""

    def __init__(self, inner, path, budget, label="", timeout=None):
        # timeout: optional longer provider timeout for recording runs; the real elapsed time is
        # recorded so Backend deadline compliance (45 s call, 60 s request) is computed afterwards.
        self.inner, self.path, self.budget, self.label, self.timeout = inner, Path(path), budget, label, timeout
        self.consecutive_failures = 0
        self.model = inner.model
        # Pass through so the evaluation measures the same analysis reuse as production (TASK-3).
        self.reusable_analysis = getattr(inner, "reusable_analysis", False)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def ready(self):
        self.inner.ready()

    def structured(self, system, data, schema, timeout):
        self.budget.take(loose_key(data))
        started = perf_counter()
        record = {"key": request_key(system, data, schema), "loose_key": loose_key(data), "label": self.label,
                  "model": self.model, "system_sha256": hashlib.sha256(system.encode()).hexdigest()}
        try:
            raw, usage = self.inner.structured(system, data, schema, self.timeout or timeout)
        except ExternalFailure as exc:
            self.consecutive_failures += 1
            record.update(status="failed", code=exc.code, elapsed_sec=round(perf_counter() - started, 3))
            self._append(record)
            raise
        self.consecutive_failures = 0
        record.update(status="completed", response=raw, usage=usage, elapsed_sec=round(perf_counter() - started, 3))
        self._append(record)
        return raw, usage

    def _append(self, record):
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


class ReplayProvider:
    def __init__(self, paths, model, allow_loose=False):
        self.model, self.allow_loose = model, allow_loose
        self.exact, self.loose = {}, {}
        for path in paths:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                if record.get("status") != "completed":
                    continue
                self.exact.setdefault(record["key"], record)
                self.loose.setdefault(record["loose_key"], record)
        # Replay the request format the recordings were made with: recordings older than the planning
        # supplement (F03/F04/F05) hold no supplement request, so asking one would only miss.
        from agent.planning.autogen_models import SUPPLEMENT_PROMPT
        supplement_sha = hashlib.sha256(SUPPLEMENT_PROMPT.encode()).hexdigest()
        self.supplement_format = any(r.get("system_sha256") == supplement_sha for r in self.exact.values())
        self.events = []

    def ready(self):
        return None

    def structured(self, system, data, schema, timeout):
        key = request_key(system, data, schema)
        record = self.exact.get(key)
        match = "exact"
        if record is None and self.allow_loose:
            record, match = self.loose.get(loose_key(data)), "loose"
        if record is None:
            self.events.append({"match": "miss", "loose_key": loose_key(data)})
            raise ExternalFailure("REPLAY_MISS")
        self.events.append({"match": match, "loose_key": loose_key(data)})
        return json.loads(json.dumps(record["response"])), dict(record.get("usage") or {})
