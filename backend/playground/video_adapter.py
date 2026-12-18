"""Development background jobs. No Streamlit calls from workers; no production writes."""
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
import json
from threading import Event, Lock, Thread, BoundedSemaphore
from time import monotonic
from uuid import uuid4

from agent.reference_video.analysis import (GeminiVideoProvider, analyze_candidates, reference_from_recipe,
                                            identify_shared_video, PROMPT_VERSION, SCHEMA_VERSION)
from agent.reference_video.cache import LocalVideoCache
from agent.reference_video.search import YouTubeClient, SearchService, VideoError, video_id_from_url, filter_candidate, shared_video_config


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
    failed_phase: str | None = None
    shared: bool = False


TERMINAL_FAILED = "FAILED"


def error_code(exc):
    """Every failure keeps a name: the VideoError code, a provider code, or the exception type."""
    code = getattr(exc, "code", None)
    return code if isinstance(code, str) and code else "VIDEO_JOB_FAILED · " + type(exc).__name__


class DevelopmentVideoJobs:
    """Background video jobs for the development Streamlit.

    R02: a link the user shared runs on its own two slots, so the reference videos started on menu selection
    never make it wait. A failed or timed-out shared job is not reused: submitting the same link again starts
    a new job. A finished (DONE) job is reused, so the same link never calls Gemini twice. Automatic reference
    video jobs keep the old rule (never resubmitted on a rerun), because they are submitted on every rerun."""

    def __init__(self, *, clock=monotonic, timeout=480, max_jobs=100):  # v3: room for a 40-min shared video
        self.clock, self.timeout, self.max_jobs = clock, timeout, max_jobs
        self.jobs, self.lock = {}, Lock()
        self.capacity, self.shared_capacity = BoundedSemaphore(2), BoundedSemaphore(2)

    def _expire(self, job):
        """Caller holds the lock. A job past the whole-job limit ends FAILED with the phase it stopped in."""
        if job.status in {"PENDING", "RUNNING"} and self.clock() - job.created >= self.timeout:
            job.failed_phase, job.status, job.phase, job.error = job.phase, TERMINAL_FAILED, "TIMED_OUT", "VIDEO_JOB_TIMEOUT"
            job.finished = self.clock()

    def _make_room(self):
        """Caller holds the lock. Drop the oldest failed jobs, then the oldest finished ones; never a running one."""
        for status in (TERMINAL_FAILED, "DONE"):
            for old in sorted((j for j in self.jobs.values() if j.status == status), key=lambda j: j.created):
                if len(self.jobs) < self.max_jobs:
                    return
                del self.jobs[old.key]
        if len(self.jobs) >= self.max_jobs:
            # Never evict a running job and accidentally create a duplicate remote request.
            raise VideoError("VIDEO_JOB_CAPACITY")

    def submit(self, key, operation, *, shared=False):
        with self.lock:
            existing = self.jobs.get(key)
            if existing is not None:
                self._expire(existing)
                if not (shared and existing.status == TERMINAL_FAILED):
                    return existing.job_id
                del self.jobs[key]  # R02: a failed shared link is tried again as a new job.
            if len(self.jobs) >= self.max_jobs:
                self._make_room()
            job = Job(uuid4().hex, key, self.clock(), shared=shared)
            self.jobs[key] = job
        slots = self.shared_capacity if shared else self.capacity
        def update(phase, counts=None):
            with self.lock:
                if job.status in {"PENDING", "RUNNING"}:
                    job.phase = phase
                    if counts is not None:
                        job.counts = dict(counts)
        def run():
            with slots:
                with self.lock:
                    self._expire(job)
                    if job.status != "PENDING":
                        return
                    job.status = "RUNNING"
                try:
                    result = operation(update)
                    with self.lock:
                        self._expire(job)
                        if job.status == "RUNNING":
                            job.result, job.status, job.phase = result, "DONE", "COMPLETED"
                            job.finished = self.clock()
                            job.counts = {**result.get("youtube_api_counts", {}), **result.get("api_counts", {})}
                except Exception as exc:  # noqa: BLE001 - every failure ends the job with a named code
                    with self.lock:
                        if job.status == "RUNNING":
                            job.failed_phase = job.phase
                            job.status, job.phase = TERMINAL_FAILED, "FAILED"
                            job.finished = self.clock()
                            job.error = error_code(exc)
                            job.counts.update(getattr(exc, "api_counts", {}))
        Thread(target=run, daemon=True, name="development-reference-video").start()
        return job.job_id

    def snapshot(self, key):
        with self.lock:
            job = self.jobs.get(key)
            if job is None:
                return {"status": "UNAVAILABLE", "error": "VIDEO_JOB_NOT_FOUND"}
            self._expire(job)
            elapsed = (job.finished if job.finished is not None else self.clock()) - job.created
            return {"job_id": job.job_id, "key": key, "status": job.status, "phase": job.phase,
                    "failed_phase": job.failed_phase, "timeout_sec": self.timeout,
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
        from agent.reference_video.verified import for_recipe
        verified = None if shared_url else for_recipe(raw)  # P0 TASK 1: same verified video as the app
        if shared_url or verified:
            try:
                candidates = shared_candidate(client, shared_url or verified["url"])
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
        if not shared_url and not verified:
            local.put(index_key, {"cache_key": index_key, "analysis_key": result["cache_key"]})
        return result
    return execute


def shared_candidate(client, url):
    details = client.details([video_id_from_url(url)])
    if not details:
        raise VideoError("VIDEO_UNAVAILABLE")
    item = details[0]
    candidate, reason = filter_candidate(item, item.get("snippet", {}).get("title", ""), (),
                                         # Hotfix v4 T1: a link the user shared is analysed even when it is a
                                         # Shorts video; the 60 s minimum is a rule for the Agent's own search.
                                         shared_video_config())
    if candidate is None:
        raise VideoError(reason)
    return [candidate.model_dump()]


def same_menu(menu_name, text):
    """Identity, not similarity: the same title or a listed alias of it (e.g. 카레라이스 for 카레)."""
    from agent.recognition.quality import POLICY, compact
    key = compact(menu_name)
    aliases = [menu_name, *POLICY.get("menu_aliases", {}).get(key, []),
               *POLICY.get("reference_video", {}).get("title_aliases", {}).get(key, [])]
    return compact(text) in {compact(alias) for alias in aliases}


def db_lookup(identity, recognize):
    """Exact composite menu first. If it is not in the DB and the video clearly shows the dish, look up the
    component dishes (Korean names end in the base dish, e.g. "치킨 가라아게 | 카레") and offer at most one DB menu
    of the same identity per component: at most two menus, which the Planning contract allows. Nothing is
    confirmed without the user's choice."""
    from agent.recognition.nodes import identified_menus
    name = identity["menu_name"]
    tokens = name.split()
    with identified_menus(name, " ".join(tokens[:-1]), tokens[-1] if tokens else ""):
        # G01: the name comes from the video media itself, so its title lookup needs no second intent call.
        return _db_lookup(identity, recognize, name, tokens)


def _db_lookup(identity, recognize, name, tokens):
    lookup = recognize({"kind": "TEXT", "text": name})
    if lookup.get("status") != "NO_MATCH" or len(tokens) < 2 or identity.get("uncertain") is not False:
        return lookup
    components = []
    for text in (" ".join(tokens[:-1]), tokens[-1]):
        found = recognize({"kind": "TEXT", "text": text})
        same = [c for c in found.get("candidates", []) if same_menu(c.get("menu_name", ""), text)][:1]
        components.append({"text": text, "status": found.get("status"), "candidates": same,
                           "statistics": found.get("statistics", {})})
    candidates = [c for part in components for c in part["candidates"]]
    return {**lookup, "status": "CANDIDATES" if candidates else "NO_MATCH", "candidates": candidates,
            "lookup_basis": "COMPONENT_DISHES", "identified_menu": name, "components": components,
            "requires_user_confirmation": True}


def shared_operation(url, model, *, client=None, provider=None, recognize=None, extract_recipe=True,
                     description_runtime=None):
    def execute(update):
        from agent.reference_video.search import VideoCandidate
        youtube = client or YouTubeClient()
        update("VIDEO_METADATA")
        try:
            video = VideoCandidate.model_validate(shared_candidate(youtube, url)[0])
        except VideoError as exc:
            exc.api_counts = dict(youtube.counts)
            raise
        # R04: the same single Gemini call also extracts the recipe shown in the video. A description that holds
        # a verified recipe comes first; many descriptions list only ingredients, so the video recipe is the
        # fallback without a second call.
        from agent.reference_video.video_recipe import description_has_recipe
        in_description = description_has_recipe(video.description)
        update("GEMINI_VIDEO_IDENTITY", youtube.counts)
        try:
            result = identify_shared_video(video, provider or GeminiVideoProvider(model=model),
                                           extract_recipe=extract_recipe)
        except VideoError as exc:
            exc.api_counts = {**youtube.counts, **getattr(exc, "api_counts", {})}
            raise
        result["youtube_api_counts"] = dict(youtube.counts)
        update("DB_MENU_CANDIDATES", {**youtube.counts, **result["api_counts"]})
        if extract_recipe:
            result["video_recipe"] = video_recipe(video, result, in_description, description_runtime)
        from agent.entrypoints import run_menu_recognition_detailed
        result["db_lookup"] = limited_db_lookup(result["identity"], recognize or run_menu_recognition_detailed)
        return result
    return execute


def video_recipe(video, result, in_description, runtime=None):
    """R04: {origin, planning_source, report}. origin is video_description, shared_video or None (no recipe).
    A failed description structuring does not call Gemini again; the user gets the choices instead."""
    from agent.reference_video.video_recipe import description_recipe_source, video_recipe_source
    name = result["identity"]["menu_name"]
    source, report, described = None, {}, None
    try:
        if in_description:
            source, described = description_recipe_source(video, name, runtime=runtime)
        if source is None:
            source, report = video_recipe_source(result.get("video_recipe_raw"), video, name)
        else:
            report = described
    except Exception as exc:  # noqa: BLE001 - no recipe, with the reason; the identity result stays
        source, report = None, {"issues": ["VIDEO_RECIPE_FAILED · " + type(exc).__name__]}
    if described is not None and source is not None and source["source"]["kind"] == "shared_video":
        report = {**report, "description_issues": described.get("issues")}
    return {"origin": source["source"]["kind"] if source else None, "planning_source": source, "report": report}


DB_LOOKUP_LIMIT_SEC = 30


def limited_db_lookup(identity, recognize, *, limit=DB_LOOKUP_LIMIT_SEC):
    """R02: the DB stage has its own limit. A stuck DB connection (e.g. a closed tunnel) ends as
    UNAVAILABLE with a reason instead of keeping the video job RUNNING until the whole-job limit."""
    unavailable = {"status": "UNAVAILABLE", "candidates": [], "statistics": {}}
    box, done = {}, Event()
    def work():
        try:
            box["value"] = db_lookup(identity, recognize)
        except Exception as exc:  # noqa: BLE001 - shown as UNAVAILABLE with its type
            box["error"] = type(exc).__name__
        finally:
            done.set()
    Thread(target=work, daemon=True, name="development-video-db-lookup").start()
    if not done.wait(limit):
        return {**unavailable, "issues": ["DB_LOOKUP_TIMEOUT"]}
    if "error" in box:
        return {**unavailable, "issues": ["DB_LOOKUP_UNAVAILABLE", box["error"]]}
    return box["value"]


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
