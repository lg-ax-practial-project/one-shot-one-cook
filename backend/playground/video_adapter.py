"""Development background jobs. No Streamlit calls from workers; no production writes."""
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
import json
from threading import Lock, Thread, BoundedSemaphore
from time import monotonic
from uuid import uuid4

from agent.reference_video.analysis import (GeminiVideoProvider, analyze_candidates, reference_from_recipe,
                                            identify_shared_video, PROMPT_VERSION, SCHEMA_VERSION)
from agent.reference_video.cache import LocalVideoCache
from agent.reference_video.search import YouTubeClient, SearchService, SearchConfig, VideoError, video_id_from_url, filter_candidate


def job_key(*parts):
    return sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@dataclass
class Job:
    job_id: str
    key: str
    created: float
    status: str = "PENDING"
    phase: str = "QUEUED"
    result: dict | None = None
    error: str | None = None
    counts: dict = field(default_factory=dict)
    finished: float | None = None


class DevelopmentVideoJobs:
    def __init__(self, *, clock=monotonic, timeout=240, max_jobs=100):
        self.clock, self.timeout, self.max_jobs = clock, timeout, max_jobs
        self.jobs, self.lock, self.capacity = {}, Lock(), BoundedSemaphore(2)

    def submit(self, key, operation):
        with self.lock:
            if key in self.jobs:
                return self.jobs[key].job_id
            if len(self.jobs) >= self.max_jobs:
                # Never evict a running job and accidentally create a duplicate remote request.
                raise VideoError("VIDEO_JOB_CAPACITY")
            job = Job(uuid4().hex, key, self.clock())
            self.jobs[key] = job
        def update(phase, counts=None):
            with self.lock:
                if job.status in {"PENDING", "RUNNING"}:
                    job.phase = phase
                    if counts is not None:
                        job.counts = dict(counts)
        def run():
            with self.capacity:
                with self.lock:
                    if job.status != "PENDING" or self.clock() - job.created >= self.timeout:
                        job.status, job.error = "FAILED", "VIDEO_JOB_TIMEOUT"
                        job.finished = self.clock()
                        return
                    job.status = "RUNNING"
                try:
                    result = operation(update)
                    with self.lock:
                        if job.status == "RUNNING" and self.clock() - job.created < self.timeout:
                            job.result, job.status, job.phase = result, "DONE", "COMPLETED"
                            job.finished = self.clock()
                            job.counts = {**result.get("youtube_api_counts", {}), **result.get("api_counts", {})}
                        elif job.status == "RUNNING":
                            job.status, job.phase, job.error = "FAILED", "TIMED_OUT", "VIDEO_JOB_TIMEOUT"
                            job.finished = self.clock()
                except Exception as exc:
                    with self.lock:
                        if job.status == "RUNNING":
                            job.status, job.phase = "FAILED", "FAILED"
                            job.finished = self.clock()
                            job.error = exc.code if isinstance(exc, VideoError) else "VIDEO_JOB_FAILED"
                            job.counts.update(getattr(exc, "api_counts", {}))
        Thread(target=run, daemon=True, name="development-reference-video").start()
        return job.job_id

    def snapshot(self, key):
        with self.lock:
            job = self.jobs.get(key)
            if job is None:
                return {"status": "UNAVAILABLE", "error": "VIDEO_JOB_NOT_FOUND"}
            elapsed = (job.finished if job.finished is not None else self.clock()) - job.created
            if elapsed >= self.timeout and job.status in {"PENDING", "RUNNING"}:
                job.status, job.phase, job.error = "FAILED", "TIMED_OUT", "VIDEO_JOB_TIMEOUT"
                job.finished = self.clock()
            return {"job_id": job.job_id, "key": key, "status": job.status, "phase": job.phase,
                    "elapsed_sec": round(elapsed, 3), "error": job.error, "api_counts": deepcopy(job.counts),
                    "result": deepcopy(job.result) if job.status == "DONE" else None}


def selected_job_key(recipe_id, version, model, shared_url=None):
    return job_key("mapping", recipe_id, version, model, shared_url, PROMPT_VERSION, SCHEMA_VERSION)


def recipe_operation(recipe_id, version, model, *, shared_url=None, search_cache=None):
    def execute(update):
        from agent.planning.repository import LiveRecipeRepository
        update("LOAD_DB_RECIPE")
        raw = LiveRecipeRepository().get_original(recipe_id)
        if not raw or raw["version"] != version:
            raise VideoError("VIDEO_RECIPE_VERSION_CHANGED")
        reference = reference_from_recipe(raw)
        client = YouTubeClient()
        update("SEARCH_OR_CACHE")
        # Cache lookup happens before Search so a warm analysis incurs no search call.
        local = LocalVideoCache()
        candidates = []
        if shared_url:
            try:
                candidates = shared_candidate(client, shared_url)
            except VideoError as exc:
                exc.api_counts = dict(client.counts)
                raise
        else:
            # Index contains only validated local cache keys; no user path components.
            from agent.reference_video.analysis import recipe_index_key
            index_key = recipe_index_key(reference, model)
            indexed = local.get(index_key)
            if indexed:
                cached = local.get(indexed["analysis_key"])
                if cached:
                    return {**cached, "cache_hit": True, "api_counts": {"gemini_calls": 0, "schema_recoveries": 0},
                            "youtube_api_counts": dict(client.counts)}
            aliases = ("카레",) if reference.menu == "카레라이스" else ()
            try:
                candidates = SearchService(client, cache=search_cache).search(reference.menu, synonyms=aliases)["candidates"]
            except VideoError as exc:
                exc.api_counts = dict(client.counts)
                raise
        update("GEMINI_VIDEO_ANALYSIS", client.counts)
        try:
            result = analyze_candidates(candidates, reference, GeminiVideoProvider(model=model), cache=local)
        except VideoError as exc:
            exc.api_counts = {**client.counts, **getattr(exc, "api_counts", {})}
            raise
        result["youtube_api_counts"] = dict(client.counts)
        if not shared_url:
            local.put(index_key, {"cache_key": index_key, "analysis_key": result["cache_key"]})
        return result
    return execute


def shared_candidate(client, url):
    details = client.details([video_id_from_url(url)])
    if not details:
        raise VideoError("VIDEO_UNAVAILABLE")
    item = details[0]
    candidate, reason = filter_candidate(item, item.get("snippet", {}).get("title", ""), (),
                                         SearchConfig(cooking_terms=("",), excluded_terms=()))
    if candidate is None:
        raise VideoError(reason)
    return [candidate.model_dump()]


def shared_operation(url, model):
    def execute(update):
        from agent.reference_video.search import VideoCandidate
        client = YouTubeClient()
        update("VIDEO_METADATA")
        try:
            video = VideoCandidate.model_validate(shared_candidate(client, url)[0])
        except VideoError as exc:
            exc.api_counts = dict(client.counts)
            raise
        update("GEMINI_VIDEO_IDENTITY", client.counts)
        try:
            result = identify_shared_video(video, GeminiVideoProvider(model=model))
        except VideoError as exc:
            exc.api_counts = {**client.counts, **getattr(exc, "api_counts", {})}
            raise
        result["youtube_api_counts"] = dict(client.counts)
        update("DB_MENU_CANDIDATES", {**client.counts, **result["api_counts"]})
        try:
            from agent.entrypoints import run_menu_recognition_detailed
            name = result["identity"]["menu_name"]
            lookup = run_menu_recognition_detailed({"kind": "TEXT", "text": name})
            base = name.split()[-1] if len(name.split()) > 1 else None
            if lookup.get("status") == "NO_MATCH" and base:
                # A composite video title (e.g. "치킨 가라아게 카레") may have no DB menu; Korean dish names end in
                # the base dish, so offer DB recipes of that dish, labelled as a different recipe.
                lookup = {**run_menu_recognition_detailed({"kind": "TEXT", "text": base}),
                          "lookup_basis": "BASE_DISH", "lookup_text": base, "identified_menu": name}
            result["db_lookup"] = lookup
        except Exception:
            result["db_lookup"] = {"status": "UNAVAILABLE", "candidates": [], "issues": ["DB_LOOKUP_UNAVAILABLE"], "statistics": {}}
        return result
    return execute


def applicable_result(snapshot, *, selection_token, current_token, recipe_id, version):
    """Late old-menu results cannot become the new menu's result."""
    result = snapshot.get("result")
    if selection_token != current_token or snapshot["status"] != "DONE" or not result:
        return None
    if result.get("recipe_id") != recipe_id or result.get("recipe_version") != version:
        return None
    return result


def playback(result, source_step_id, *, recipe_id, version, adapted=True):
    """Pure read. Adaptation unknown => whole reference video only."""
    if not result or result.get("recipe_id") != recipe_id or result.get("recipe_version") != version:
        return None
    video = result["video"]
    start, end = None, None
    if not adapted:
        row = next((r for r in result["step_map"] if r["recipe_step_id"] == source_step_id), None)
        if row and row["video_start_sec"] is not None and 0 <= row["video_start_sec"] < row["video_end_sec"] <= video["duration_sec"]:
            start, end = int(row["video_start_sec"]), int(row["video_end_sec"])
    return {"url": video["url"], "title": video["title"], "start_sec": start, "end_sec": end,
            "mode": "STEP" if start is not None else "WHOLE_VIDEO"}
