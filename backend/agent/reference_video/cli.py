"""Development commands. Does not change .env, a database, or production cache."""
import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from .search import SearchService, SearchConfig, VideoError, YouTubeClient, filter_candidate, video_id_from_url


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["search", "analyze", "inspect"])
    parser.add_argument("--menu")
    parser.add_argument("--recipe-id")
    parser.add_argument("--candidates", type=Path, help="Previously fetched local search JSON (no extra YouTube request)")
    parser.add_argument("--video-url")
    parser.add_argument("--model")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    backend = Path(__file__).resolve().parents[2]
    output = args.output.resolve()
    if not output.is_relative_to(backend / ".local") or output.exists():
        parser.error("output must be a NEW file under backend/.local")
    load_dotenv(backend / ".env", override=False)
    client = YouTubeClient()
    try:
        if args.command == "search":
            if not args.menu:
                parser.error("--menu required")
            result = SearchService(client).search(args.menu)
        else:
            from .analysis import (GeminiVideoProvider, analyze_candidates, reference_from_recipe, identify_shared_video)
            from .cache import LocalVideoCache
            provider = GeminiVideoProvider(model=args.model) if args.model else GeminiVideoProvider()
            if args.command == "inspect":
                if not args.video_url:
                    parser.error("--video-url required")
                details = client.details([video_id_from_url(args.video_url)])
                if not details:
                    raise VideoError("VIDEO_UNAVAILABLE")
                video, reason = filter_candidate(details[0], details[0].get("snippet", {}).get("title", ""), (),
                                                SearchConfig(cooking_terms=("",), excluded_terms=()))
                if video is None:
                    raise VideoError(reason)
                result = identify_shared_video(video, provider)
            else:
                if not args.recipe_id:
                    parser.error("--recipe-id required")
                from agent.planning.repository import LiveRecipeRepository
                reference = reference_from_recipe(LiveRecipeRepository().get_original(args.recipe_id))
                if args.candidates:
                    source = args.candidates.resolve()
                    if not source.is_relative_to(backend / ".local"):
                        parser.error("--candidates must be a local evaluation file")
                    candidates = json.loads(source.read_text(encoding="utf-8"))["candidates"]
                else:
                    candidates = SearchService(client).search(args.menu or reference.menu)["candidates"]
                result = analyze_candidates(candidates, reference, provider, cache=LocalVideoCache())
            result["youtube_api_counts"] = dict(client.counts)
    except VideoError as exc:
        result = {"error": exc.code, "api_counts": getattr(exc, "api_counts", {}), "youtube_api_counts": client.counts}
        if "provider" in locals():
            result["observations_for_diagnosis"] = provider.observations
            result["usage"] = provider.usage
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("error", "api_counts", "youtube_api_counts", "elapsed_sec", "cache_hit") if k in result}, ensure_ascii=False))
    print("candidate_count:", len(result.get("candidates", [])))


if __name__ == "__main__":
    main()
