"""Offline check of the cooking voice intent rules (no model call, no network).

    python scripts/evaluate_voice_intents.py                      # current rules
    python scripts/evaluate_voice_intents.py --module old.py      # another version of cooking_voice.py

The model is replaced by a stub that answers no_action and counts calls, so the numbers say how
often the rules decide alone and how often they are right. Model accuracy and real latency need the
live model and are not measured here.
"""
import argparse
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "tests" / "data" / "voice_intents.json"
MOVES = {"next_step", "previous_step", "open_video", "close_video", "photo_check", "confirm_safety"}
OPPOSITE = {("next_step", "previous_step"), ("previous_step", "next_step"),
            ("open_video", "close_video"), ("close_video", "open_video")}
SESSION = {"state": "cooking", "hold": "none",
           "tasks": [{"task_id": "t1", "state": "active", "title": "닭고기를 튀긴다"}]}


def load(path):
    if path is None:
        from app.services import cooking_voice
        return cooking_voice
    spec = importlib.util.spec_from_file_location("cooking_voice_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def evaluate(module, cases):
    calls = []
    module.config.OPENAI_API_KEY = "offline-stub"
    module.generate_structured = lambda *args, **kwargs: calls.append(args) or '{"intent":"no_action"}'
    rows, times = [], []
    for case in cases:
        before = len(calls)
        start = time.perf_counter()
        got = module.classify(SESSION, case["text"])
        times.append((time.perf_counter() - start) * 1000)
        model = len(calls) > before
        ok = got == case["expected"] or (model and got in case.get("model_ok", []))
        wrong_move = got in MOVES and got != case["expected"]
        rows.append({**case, "got": got, "model_call": model, "ok": ok, "wrong_move": wrong_move,
                     "opposite": (case["expected"], got) in OPPOSITE})
    decided = [r for r in rows if not r["model_call"]]
    return {
        "cases": len(rows),
        "rule_decided": len(decided),
        "rule_correct": sum(r["ok"] for r in decided),
        "model_call_ratio": round(sum(r["model_call"] for r in rows) / len(rows), 3),
        "opposite_errors": sum(r["opposite"] for r in rows),
        "wrong_moves": sum(r["wrong_move"] for r in rows),
        "correct_with_stub_model": sum(r["ok"] for r in rows),
        "rule_ms_mean": round(statistics.mean(times), 3),
        "rule_ms_p95": round(sorted(times)[int(len(times) * 0.95) - 1], 3),
        "misses": [{k: r[k] for k in ("text", "type", "expected", "got", "model_call")}
                   for r in rows if not r["ok"]],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--module", help="path of another cooking_voice.py to compare")
    args = parser.parse_args()
    data = json.loads(DATA.read_text())
    module = load(args.module)
    print(json.dumps({split: evaluate(module, data[split]) for split in ("dev", "holdout")},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
