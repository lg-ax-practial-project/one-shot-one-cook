"""Development commands. Does not change .env, a database, or production cache."""
import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from .search import SearchService, VideoError, YouTubeClient


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["search"])
    parser.add_argument("--menu", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    backend = Path(__file__).resolve().parents[2]
    output = args.output.resolve()
    if not output.is_relative_to(backend / ".local") or output.exists():
        parser.error("output must be a NEW file under backend/.local")
    load_dotenv(backend / ".env", override=False)
    client = YouTubeClient()
    try:
        result = SearchService(client).search(args.menu)
    except VideoError as exc:
        result = {"error": exc.code, "api_counts": client.counts}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("error", "api_counts", "elapsed_sec") if k in result}, ensure_ascii=False))
    print("candidate_count:", len(result.get("candidates", [])))


if __name__ == "__main__":
    main()
