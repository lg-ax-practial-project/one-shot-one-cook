"""Before/after comparison of reference video selection for one recipe (final Agent fixes, TASK 5 live check).

before: the existing path (search "<menu> 만드는 법", candidates by views, `analyze_candidates(candidates[:2])`).
after:  `selection.select_reference_video` (recipe-built query, ranked candidates, match threshold, cap 2).
Both use one analysis cache (backend/.local/video_cache, LocalVideoCache), so a video analysed by `before` or by
an earlier run is not paid for again. Full analyses are written to the output so results can be re-scored offline.
Paid APIs: YouTube search.list <=1 + videos.list <=1 per side, Gemini video <=2 per side (minus cache hits).

backend$ python -m agent.reference_video.evaluation.compare_selection --input agent/reference_video/evaluation/inputs/curry.json \
         --model gemini-3.5-flash-lite --output .local/video-compare-curry.json
The output must be a NEW file under backend/.local. Keys come from backend/.env and are never written out.
"""
import argparse
import json
from pathlib import Path
from time import monotonic

from dotenv import load_dotenv


class MemoryCache(dict):
    def put(self, key, value):
        self[key] = value


def summary(analysis, tasks):
    from agent.reference_video.selection import judge, task_matches
    if analysis is None:
        return None
    rows = task_matches(analysis, tasks)
    obs = analysis.get("observation") or {}
    return {"video": {k: analysis["video"].get(k) for k in ("video_id", "url", "title", "channel", "duration_sec", "view_count")},
            **judge(rows), "task_matches": rows, "observed_menu": obs.get("observed_menu"),
            "video_steps": obs.get("video_steps"), "model_step_map": obs.get("step_map"),
            "api_counts": analysis.get("api_counts"), "cache_hit": analysis.get("cache_hit")}


def before(recipe, tasks, provider, cache, synonyms):
    from agent.reference_video.analysis import VideoAnalysisFailed, analyze_candidates, reference_from_recipe
    from agent.reference_video.search import SearchService, VideoError, YouTubeClient
    started, client = monotonic(), YouTubeClient()
    out = {"path": "BEFORE: menu search + views order + first successful analysis"}
    try:
        found = SearchService(client).search(recipe["title"], synonyms=synonyms)
        out["search"] = found["diagnostics"]
        out["candidates"] = [{k: c.get(k) for k in ("video_id", "title", "channel", "view_count", "duration_sec", "rank")}
                             for c in found["candidates"]]
        analysis = analyze_candidates(found["candidates"], reference_from_recipe(recipe), provider, cache=cache)
        out["selected"] = summary(analysis, tasks)
        out["gemini_calls"] = analysis["api_counts"]["gemini_calls"]
    except VideoAnalysisFailed as exc:
        out.update(error=exc.code, gemini_calls=exc.api_counts["gemini_calls"], selected=None)
    except VideoError as exc:
        out.update(error=exc.code, gemini_calls=0, selected=None)
    out["youtube_counts"] = dict(client.counts)
    out["elapsed_sec"] = round(monotonic() - started, 3)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True, help="JSON with 'recipe' and optional 'plan'")
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--no-disk-cache", action="store_true")
    parser.add_argument("--skip-before", action="store_true", help="Reuse an earlier before run (no paid call for it)")
    args = parser.parse_args()
    backend = Path(__file__).resolve().parents[3]
    output = args.output.resolve()
    if not output.is_relative_to(backend / ".local") or output.exists():
        parser.error("output must be a NEW file under backend/.local")
    load_dotenv(backend / ".env", override=False)

    from agent.recommendation.normalization import POLICY as NAMES
    from agent.reference_video.analysis import GeminiVideoProvider
    from agent.reference_video.selection import _compact, _keyed, explainable_tasks, select_reference_video

    data = json.loads(args.input.read_text(encoding="utf-8"))
    recipe, plan = _keyed(data["recipe"]), data.get("plan")
    tasks = explainable_tasks(recipe, plan)
    synonyms = tuple(NAMES.get("title_aliases", {}).get(_compact(recipe["title"]), ()))
    from agent.reference_video.cache import LocalVideoCache
    cache = MemoryCache() if args.no_disk_cache else LocalVideoCache()
    analyses = {}  # every analysis read from or written to the cache in this run, by video id

    class Recording:
        def get(self, key):
            value = cache.get(key)
            if value and value.get("video", {}).get("video_id"):
                analyses[value["video"]["video_id"]] = value
            return value

        def put(self, key, value):
            analyses[value["video"]["video_id"]] = value
            cache.put(key, value)
    recording = Recording()
    result = {"input": str(args.input.name), "recipe_id": recipe["recipe_id"], "title": recipe["title"],
              "model": args.model, "video_tasks": sum(t["explainable"] for t in tasks), "plan_used": bool(plan)}
    provider = GeminiVideoProvider(model=args.model)
    if not args.skip_before:
        result["before"] = before(recipe, tasks, provider, recording, synonyms)
    provider_after = GeminiVideoProvider(model=args.model)
    started = monotonic()
    after = select_reference_video(recipe, provider_after, plan=plan, cache=recording)
    after["elapsed_sec"] = round(monotonic() - started, 3)
    result["after"] = after
    result["gemini_usage"] = {"before": provider.usage, "after": provider_after.usage}
    result["analyses"] = analyses  # full analyze_candidates results (no keys or credentials inside)
    result["video_steps_by_video"] = {vid: (v.get("observation") or {}).get("video_steps") for vid, v in analyses.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    b = result.get("before", {})
    print(json.dumps({"before_selected": ((b.get("selected") or {}).get("video") or {}).get("video_id"),
                      "before_rate": (b.get("selected") or {}).get("match_rate"), "before_gemini": b.get("gemini_calls"),
                      "before_youtube": b.get("youtube_counts"), "after_status": after["status"],
                      "after_selected": (after.get("selected_video") or {}).get("video_id"),
                      "after_rate": (after.get("match") or {}).get("match_rate"), "after_api": after["api_counts"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
