"""Recipe-based reference video selection (final Agent fixes, TASK 5). Rules in code, no model call of its own.

Order of sources for one request:
1. A YouTube link the user shared, or the one the recipe source itself links to (`source.url`), is tried first.
   A user's shared video is always kept; a source link is kept when its analysis passes the match threshold.
2. Otherwise ONE YouTube search with a query built from the structured recipe (menu + 1-2 core ingredients,
   basic seasonings excluded). No search when the source video already passed.
3. Candidates are ranked by title/description/metadata (menu, core ingredients, characteristic action, penalties
   for another main ingredient or variant). Views only break ties. The score only orders what is analysed.
4. The best candidate is analysed with the existing `analysis.analyze_candidates` (Gemini, `REFERENCE_VIDEO_MODEL`).
   When its valid task match rate is below MATCH_RATE_THRESHOLD, or no main cooking (heat) task matched, the next
   candidate is analysed once. Gemini video analyses per request: at most GEMINI_CALL_CAP, source video and schema
   recovery included. When neither video is fit, the plan goes on without a video.

Only validated scenes (HIGH, inside the video, start < end) are linked, and each task only to a scene that shows its
own food and action (G02, `planning.video_link.match_tasks`); a source step split into several tasks never shares a
scene blindly. Nothing here changes the recipe or plan.
"""
import copy
import hashlib
import json
import re
from time import monotonic

from .search import (SearchConfig, SearchService, VideoCandidate, VideoError, YouTubeClient, filter_candidate,
                     menu_title_match, shared_video_config, video_id_from_url)

# v2 (P0 12/18): a Korean search with no usable candidate also widens to other languages, so v1 records that
# settled on NO_CANDIDATES after the Korean search alone are not reused.
SELECTION_VERSION = "reference-video-selection/v5"
MATCH_RATE_THRESHOLD = 0.30  # TASK 5.5: initial threshold, checked against the live comparison (report §8).
GEMINI_CALL_CAP = 2
# P0 12/18 TASK 3: when no Korean video fits, the search widens to English, then the dish's own language. Each wider
# language gets one YouTube search and one video analysis; the request never exceeds these totals.
LANGUAGE_GEMINI_CAP = 2  # per wider language: its best candidate, then the next one when the first is not fit
MAX_SEARCHES = 3
MIN_SECONDS_FOR_ANOTHER_LANGUAGE = 60
MAX_CORE_INGREDIENTS = 2
HEAT_ACTIONS = {"stir_fry", "boil", "deep_fry", "pan_fry", "bake"}
NOT_EXPLAINABLE_ACTIONS = {"WAIT", "SAFETY", "CHECK"}
NOT_EXPLAINABLE_TYPES = {"CHECK", "PASSIVE"}
STAPLES = {"밥", "쌀", "쌀밥", "흰밥", "물"}

# Words a scene must contain for a task whose action is X (Korean scene text from the analysis prompt).
ACTION_WORDS = {
    "dice": r"깍[둑뚝]|썰|자르|잘라|썬", "julienne": r"채|썰|썬", "mince": r"다지|다진|다져",
    "slice": r"썰|썬|자르|잘라|저미|저며|송송", "cut_meat": r"자르|잘라|썰|썬|손질|토막|칼집",
    "wash": r"씻|헹구|헹궈", "peel": r"껍질|벗기|벗겨|깎", "knead": r"반죽|치대",
    "coat": r"입히|입혀|입힌|묻히|묻혀|묻힌|튀김옷|가루", "marinate": r"재우|재워|재운|밑간|버무|양념",
    "mix": r"섞|무치|무쳐|버무|풀", "beat_egg": r"풀|휘저|달걀물|계란물|섞", "dissolve": r"풀|녹이|녹여|개어|섞",
    "deep_fry": r"튀기|튀겨|튀긴|튀김", "pan_fry": r"굽|구워|구운|지지|지져|부치|부쳐",
    "stir_fry": r"볶", "boil": r"끓|삶|데치|데쳐|졸이|졸여|조리|조려|익히|익혀",
    "bake": r"굽|구워|구운|오븐", "plate": r"담|얹|올리|올려|플레이팅|접시|그릇",
}
# Characteristic cooking method words for the query/ranking (only when the recipe itself does it).
METHOD_WORDS = {"deep_fry": "튀김", "bake": "오븐", "pan_fry": "구이"}
# Main-ingredient families: a title naming a family the recipe does not use is another dish variant.
FAMILIES = {
    "chicken": r"닭|치킨", "pork": r"돼지|삼겹|목살|항정|앞다리|뒷다리|제육", "beef": r"소고기|쇠고기|한우|차돌|우삼겹|불고기",
    "shrimp": r"새우", "salmon": r"연어", "tuna": r"참치", "squid": r"오징어", "octopus": r"문어|낙지|쭈꾸미|주꾸미",
    "tofu": r"두부", "seafood": r"해물|해산물", "ham": r"스팸|햄|소시지", "fishcake": r"어묵", "mackerel": r"고등어",
    "duck": r"오리", "lamb": r"양고기",
}
VARIANT_WORDS = ("비건", "키토", "다이어트", "에어프라이어", "전자레인지", "밀키트", "편의점", "먹방", "리뷰", "asmr", "ASMR")


def _compact(text):
    return re.sub(r"\s+", "", str(text or "")).casefold()


def clean_name(name):
    """Ingredient name only: no bracket notes, amounts or alternatives ("밥 180g" -> 밥, "상추/로메인" -> 상추)."""
    name = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(name or ""))
    name = re.split(r"[/,·]|\s또는\s", name)[0]
    name = re.sub(r"\s*[\d.,/~½¼]+\s*[a-zA-Z가-힣]{0,3}$", "", name.strip())
    return " ".join(name.split())


def _families(text):
    return {name for name, pattern in FAMILIES.items() if re.search(pattern, str(text or ""))}


def _keyed(recipe):
    """Copy with a step_key on every step (Backend `video_links.originals` does the same for web/video recipes)."""
    recipe = copy.deepcopy(recipe)
    for index, step in enumerate(recipe.get("steps") or [], start=1):
        if isinstance(step, dict) and not step.get("step_key"):
            step["step_key"] = f"step-{step.get('seq') or index}"
    return recipe


def core_ingredients(recipe, roles=None):
    """1-2 core ingredients from the structured recipe. `roles` (ingredient key or name -> MAIN/SUB/SEASONING, the
    recipe_ingredient_roles labels) wins; without it the source group (주재료/부재료, never 양념) is used. Basic
    seasonings, staples and an ingredient the menu name already names are never core. A main protein goes first."""
    from agent.recommendation.engine import is_pantry
    from agent.recommendation.normalization import ingredient_key

    title = _compact(recipe_menu(recipe))
    rows = [i for i in recipe.get("ingredients") or [] if isinstance(i, dict) and i.get("name")]
    picked, basis = [], "INGREDIENT_ROLES" if roles else "SOURCE_GROUP"

    def role(item):
        if roles:
            return roles.get(item.get("key")) or roles.get(item["name"]) or roles.get(ingredient_key(item["name"]))
        group = str(item.get("group") or "")
        return "MAIN" if "주재료" in group else "SUB" if "부재료" in group else "SEASONING" if "양념" in group else None

    def usable(item):
        short = clean_name(item["name"])
        key = ingredient_key(short)
        return bool(short) and not (is_pantry(short) or short in STAPLES or key in STAPLES or _compact(short) in title
                    or _compact(key) in title or re.search(r"기름|소스|양념|가루$|분$", short))

    ranked = [(i, role(i)) for i in rows]
    pool = [(i, r) for i, r in ranked if r in {"MAIN", "SUB"} and usable(i)]
    limit = MAX_CORE_INGREDIENTS
    if not pool:  # no role or group labels: only the first usable ingredient, preferring a main protein
        basis, limit = "INGREDIENT_ORDER", 1
        pool = [(i, None) for i in rows if usable(i)]
    order = sorted(range(len(pool)), key=lambda n: (pool[n][1] != "MAIN" and pool[n][1] is not None,
                                                     not _families(pool[n][0]["name"]), n))
    for n in order:
        name = clean_name(pool[n][0]["name"])
        if name not in picked:
            picked.append(name)
        if len(picked) == limit:
            break
    return picked, basis


def recipe_actions(recipe):
    from agent.step_images.actions import classify
    return [classify(step.get("instruction") or "") for step in recipe.get("steps") or []]


MENU_SUFFIX = re.compile(r"\s*(?:황금\s*)?(?:레시피|만들기|만드는\s*(?:법|방법)|요리법|맛있게\s*만드는\s*법)\s*$")


def normalize_menu(title):
    """Menu name for search and the title filter. A web page title may list several dishes and end in "레시피"
    ("간장치킨, 양념치킨 레시피"): the first dish without the suffix is the menu. DB titles stay as they are."""
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(title or ""))
    text = " ".join(text.split())
    for _ in range(2):
        text = MENU_SUFFIX.sub("", text).strip()
    first = re.split(r"\s*(?:,|/|·|&|\s및\s|\s또는\s)\s*", text)[0].strip()
    return MENU_SUFFIX.sub("", first).strip() or " ".join(str(title or "").split())


def recipe_menu(recipe):
    """The dish name the video search and the title filter use. A web or video recipe keeps the menu the user asked
    for (source.requested_menu): its title is the page's, which for a blog is a whole headline ("똠양꿍 레시피 해장 음식
    추천 ... 황금비율"), and a headline finds no video and no translation. Other recipes use their title."""
    requested = str(((recipe.get("source") or {}).get("requested_menu")) or "").strip()
    return normalize_menu(requested or recipe.get("title"))


def build_query(recipe, roles=None):
    """Search text made by code from the recipe: normalized menu + core ingredients (+ a characteristic method the
    menu name does not already say). No model call."""
    menu = recipe_menu(recipe)
    if not menu:
        raise VideoError("MENU_INVALID")
    core, basis = core_ingredients(recipe, roles)
    words = [menu] + [c for c in core if _compact(c) not in _compact(menu)]
    methods = [METHOD_WORDS[a] for a in dict.fromkeys(recipe_actions(recipe)) if a in METHOD_WORDS]
    method = next((m for m in methods if m not in menu and not (m == "튀김" and re.search(r"가라아게|까스|커틀릿|프라이", menu))), None)
    if method:
        words.append(method)
    return {"text": " ".join(words + ["만드는 법"]), "menu": menu, "core_ingredients": core, "method": method,
            "basis": basis}


def rank_candidates(candidates, recipe, query, *, synonyms=()):
    """Score and reasons per candidate. Missing words in a description are never evidence of absence."""
    menu = query["menu"]
    own = _families(" ".join([menu] + [i.get("name", "") for i in recipe.get("ingredients") or []]))
    actions = {a for a in recipe_actions(recipe) if a}
    ranked = []
    for raw in candidates:
        c = dict(raw)
        title, description = c.get("title", ""), c.get("description", "")
        score, reasons = 0, []
        match = menu_title_match(menu, title, "", synonyms)
        if _compact(menu) in _compact(title):
            score += 5
            reasons.append("제목에 메뉴명 그대로(+5)")
        elif match:
            score += 3
            reasons.append(f"제목에 메뉴 별칭·표기({match})(+3)")
        for name in query["core_ingredients"]:
            if _compact(name) in _compact(title):
                score += 2
                reasons.append(f"제목에 핵심 재료 '{name}'(+2)")
            elif _compact(name) in _compact(description):
                score += 1
                reasons.append(f"설명에 핵심 재료 '{name}'(+1)")
        words = [w for a in actions & set(ACTION_WORDS) & (HEAT_ACTIONS | {"coat", "marinate"}) for w in [ACTION_WORDS[a]]]
        if words and any(re.search(w, title + " " + description) for w in words):
            score += 1
            reasons.append("제목·설명에 레시피의 주요 조리 행동(+1)")
        other = _families(title) - own
        if other:
            score -= 4
            reasons.append(f"제목에 레시피에 없는 주재료({', '.join(sorted(other))})(-4)")
        variant = [w for w in VARIANT_WORDS if w.casefold() in title.casefold() and w.casefold() not in menu.casefold()]
        if variant:
            score -= 2
            reasons.append(f"변형·비조리 표현({', '.join(variant)})(-2)")
        seconds = int(c.get("duration_sec") or 0)
        if 180 <= seconds <= 900:
            score += 1
            reasons.append("3~15분 길이(+1)")
        c.update(selection_score=score, score_reasons=reasons)
        ranked.append(c)
    ranked.sort(key=lambda c: (-c["selection_score"], -int(c.get("view_count") or 0), c.get("video_id", "")))
    for rank, c in enumerate(ranked, 1):
        c["selection_rank"] = rank
        c["selection_reason"] = ("레시피 기준 점수 " + str(c["selection_score"]) + ": " + "; ".join(c["score_reasons"] or ["가점 없음"])
                                 + ". 같은 점수는 조회수로만 정렬. 메타데이터 기준이며 영상 내용 확인은 분석 결과로만 판단.")
    return ranked


def explainable_tasks(recipe, plan=None):
    """Video-explainable cooking tasks: plan tasks tied to a source step, not hygiene/prep/check/wait. Without a
    plan, every source step counts as one task."""
    keys = [s["step_key"] for s in recipe.get("steps") or []]
    if not plan:
        from agent.step_images.actions import classify
        from agent.step_images.match import targets
        out = []
        for k, s in zip(keys, recipe.get("steps") or []):
            task = {"task_id": k, "recipe_id": recipe.get("recipe_id"), "instruction": s.get("instruction") or "", "ingredients": []}
            action = classify(task["instruction"])
            plan_like = {"ingredients": [{"name": i.get("name"), "recipe_id": recipe.get("recipe_id")}
                                         for i in recipe.get("ingredients") or [] if isinstance(i, dict)]}
            out.append({"task_id": k, "step_key": k, "action": action, "explainable": True,
                        "targets": sorted(targets(task, plan_like, action)) if action else []})
        return out
    from agent.step_images.actions import task_action
    details = next((x for x in plan.get("recipe_analysis", []) if x.get("kind") == "autogenerated-plan/v1"), {}).get("tasks", {})
    out = []
    for task in plan.get("cooking_tasks", []):
        if task.get("recipe_id") != recipe["recipe_id"]:
            continue
        detail = details.get(task["task_id"], {})
        number = detail.get("source_step")
        key = keys[number - 1] if isinstance(number, int) and 1 <= number <= len(keys) else None
        reason = ("NO_SOURCE_STEP" if key is None else "WAIT_OR_CHECK" if detail.get("action") in NOT_EXPLAINABLE_ACTIONS
                  or task.get("task_type") in NOT_EXPLAINABLE_TYPES else None)
        from agent.planning.video_link import task_facts
        out.append({"task_id": task["task_id"], "step_key": key, "explainable": reason is None, "excluded_reason": reason,
                    **task_facts(task, detail, plan)})
    return out


def task_matches(analysis, tasks, scene_texts=None):
    """Per task start/end and match status from one validated analysis (start/end None when not matched).
    G02: the same per-task scene check as the link (`planning.video_link.match_tasks`), so a candidate's match rate
    counts only scenes that show the task's own food and action. scene_texts: recipe_step_id -> text of the scene
    when the analysis has no observation (a shared video recipe, whose steps were written from that same video)."""
    from agent.planning.video_link import match_tasks
    return match_tasks(analysis, tasks, scene_texts=scene_texts)


def judge(rows, threshold=MATCH_RATE_THRESHOLD):
    # A step with no action a video can show ("버터 나누기", "물기 빼기") can never match; counting it only lowered every
    # video's rate (prod 12/18: 크림소스파스타 3 of 9 such steps). It is left out, like waits and checks.
    explainable = [r for r in rows if r["match_status"] != "NOT_VIDEO_TASK" and r.get("unmatched_reason") != "NO_VISIBLE_ACTION"]
    matched = [r for r in explainable if r["video_start_sec"] is not None]
    heat = [r for r in explainable if r.get("action") in HEAT_ACTIONS]
    heat_ok = not heat or any(r["video_start_sec"] is not None for r in heat)
    rate = round(len(matched) / len(explainable), 3) if explainable else 0.0
    fit = bool(explainable) and rate >= threshold and heat_ok
    reason = None if fit else ("NO_VIDEO_TASKS" if not explainable else "MAIN_COOKING_SCENE_UNMATCHED" if not heat_ok
                              else "BELOW_MATCH_THRESHOLD")
    return {"video_tasks": len(explainable), "matched_tasks": len(matched), "match_rate": rate, "threshold": threshold,
            "main_cooking_tasks": len(heat), "main_cooking_matched": sum(r["video_start_sec"] is not None for r in heat),
            "fit": fit, "unfit_reason": reason}


def selection_key(recipe, plan_tasks, model, query_text, shared_url):
    from agent.planning.video_link import recipe_fingerprint
    data = [SELECTION_VERSION, recipe["recipe_id"], recipe.get("version"), recipe_fingerprint(recipe), model,
            query_text, shared_url or "", [[t["task_id"], t["step_key"], t["explainable"], t.get("action")] for t in plan_tasks],
            MATCH_RATE_THRESHOLD]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _source_url(recipe, shared_url, verified_url=None):
    if shared_url:
        return shared_url, "SHARED"
    if verified_url:
        return verified_url, "VERIFIED"
    source = recipe.get("source") or {}
    for field in ("url", "video_url"):
        try:
            video_id_from_url(source.get(field) or "")
            return source[field], "SOURCE"
        except (VideoError, TypeError, ValueError):
            continue
    return None, None


def select_reference_video(recipe, provider, *, plan=None, roles=None, shared_url=None, client_factory=YouTubeClient,
                           cache=None, selection_cache=None, search_cache=None, config=None, synonyms=None, deadline_sec=180,
                           verified_url=None, verified_info=None, languages=None):
    """One request: returns the selection record (never raises for a video problem; cooking never waits on it).

    `analysis` in the result is the unchanged `analyze_candidates` output of the selected video, so
    `planning.video_link.link_result` links it exactly as before.

    languages: optional `(menu, core_ingredients) -> (SearchLanguages | None, model_calls)` (languages.search_languages).
    With it, a request whose Korean search found no fit video searches once in English and once in the dish's own
    language, analysing the best candidate of each; without it only Korean is searched (as before)."""
    from agent.planning.video_link import analysis_from_video_recipe, recipe_fingerprint
    from .analysis import VideoAnalysisFailed, analysis_key, analyze_candidates, reference_from_recipe

    started = monotonic()
    recipe = _keyed(recipe)
    config = config or SearchConfig()
    if synonyms is None:
        from agent.recommendation.normalization import POLICY as NAMES
        synonyms = tuple(NAMES.get("title_aliases", {}).get(_compact(recipe_menu(recipe)), ()))
    tasks = explainable_tasks(recipe, plan)
    counts = {"youtube_search_calls": 0, "youtube_details_calls": 0, "gemini_calls": 0, "schema_recoveries": 0}
    cap = {"gemini": GEMINI_CALL_CAP}
    query = build_query(recipe, roles)
    model = getattr(provider, "model", None)
    source_url, origin = _source_url(recipe, shared_url, verified_url)
    key = selection_key(recipe, tasks, model, query["text"], shared_url or ("verified:" + verified_url if verified_url else None))
    if selection_cache is not None:
        stored = selection_cache.get(key)
        if stored and stored.get("recipe_id") == recipe["recipe_id"] and stored.get("selection_key") == key:
            return {**stored, "cache_hit": True, "api_counts": {k: 0 for k in counts},
                    "request_elapsed_sec": round(monotonic() - started, 3)}
    reference = reference_from_recipe(recipe)
    result = {"schema_version": SELECTION_VERSION, "selection_key": key, "recipe_id": recipe["recipe_id"],
              "recipe_version": recipe.get("version"), "recipe_fingerprint": recipe_fingerprint(recipe),
              "query": None, "threshold": MATCH_RATE_THRESHOLD, "source_video": None, "candidates": [],
              "analyzed": [], "selected_video": None, "analysis": None, "task_matches": [], "match": None,
              "status": "NO_VIDEO", "unselected_reason": None, "errors": [], "cache_hit": False}

    def usage(client):
        counts["youtube_search_calls"] += client.counts.get("search_calls", 0)
        counts["youtube_details_calls"] += client.counts.get("details_calls", 0)

    def cached(candidate):
        return bool(cache is not None and cache.get(analysis_key(VideoCandidate.model_validate(candidate), reference, model)))

    def analyze(candidate, origin_name, budget=GEMINI_CALL_CAP):
        # A cached analysis costs no call, so it is read even when the budget is spent.
        remaining = max(0, min(budget, cap["gemini"] - counts["gemini_calls"]))
        entry = {"video_id": candidate["video_id"], "origin": origin_name, "call_budget": remaining}
        try:
            analysis = analyze_candidates([candidate], reference, provider, cache=cache, max_calls=remaining,
                                          deadline_sec=max(1, deadline_sec - (monotonic() - started)))
            spent = analysis.get("api_counts", {}) if not analysis.get("cache_hit") else {}
        except VideoAnalysisFailed as exc:
            spent = exc.api_counts
            entry.update(error=exc.code, fit=False, unfit_reason="ANALYSIS_FAILED")
            analysis = None
        except VideoError as exc:  # model not configured, key missing: no call was made
            spent, analysis = {}, None
            entry.update(error=exc.code, fit=False, unfit_reason="ANALYSIS_UNAVAILABLE", stop=True)
        except Exception as exc:  # noqa: BLE001 - a timeout/rate limit escaped after one sent call: stop here
            spent, analysis = {"gemini_calls": 1}, None
            entry.update(error=getattr(exc, "code", type(exc).__name__), fit=False, unfit_reason="ANALYSIS_FAILED", stop=True)
        counts["gemini_calls"] += spent.get("gemini_calls", 0)
        counts["schema_recoveries"] += spent.get("schema_recoveries", 0)
        if analysis is not None:
            rows = task_matches(analysis, tasks)
            entry.update(judge(rows), cache_hit=bool(analysis.get("cache_hit")), task_matches=rows)
        result["analyzed"].append(entry)
        return analysis, entry

    def choose(analysis, entry, candidate, origin_name):
        result.update(selected_video={**{k: candidate.get(k) for k in ("video_id", "url", "title", "channel", "duration_sec")},
                                      "origin": origin_name},
                      analysis=analysis, task_matches=entry["task_matches"],
                      match={k: entry[k] for k in ("video_tasks", "matched_tasks", "match_rate", "threshold",
                                                    "main_cooking_tasks", "main_cooking_matched", "fit")},
                      status="SELECTED")

    def keep_without_scenes(candidate, entry, record=False):
        """A verified video whose analysis is unavailable: offered with no step segments (pictures guide instead).
        Not cached as settled, so a later request analyses it again."""
        empty = {"schema_version": "verified-video-without-scenes/v1", "recipe_id": recipe["recipe_id"],
                 "recipe_version": recipe.get("version"), "recipe_fingerprint": recipe_fingerprint(recipe),
                 "video": {k: candidate.get(k) for k in ("video_id", "url", "title", "duration_sec")},
                 "step_map": [], "observation": {}, "model": None, "prompt_version": None, "cache_key": None}
        rows = task_matches(empty, tasks)
        entry = {**entry, **judge(rows), "task_matches": rows}
        if record:
            result["analyzed"].append(entry)
        choose(empty, entry, candidate, "VERIFIED")
        result["scenes_unavailable"] = True

    # 1. A shared video recipe already carries its scenes (no second video call).
    linked = analysis_from_video_recipe(recipe)
    if linked is not None:
        rows = task_matches({**linked, "observation": {}}, tasks,
                            {s["step_key"]: s.get("instruction") or "" for s in recipe.get("steps") or []})
        entry = {"video_id": linked["video"]["video_id"], "origin": "SHARED_VIDEO_RECIPE", **judge(rows),
                 "cache_hit": False, "task_matches": rows}
        result["analyzed"].append(entry)
        result["source_video"] = {"url": linked["video"]["url"], "origin": "SHARED_VIDEO_RECIPE"}
        choose(linked, entry, linked["video"], "SHARED_VIDEO_RECIPE")
        return _finish(result, counts, started, selection_cache, key)

    # 2. Shared link / source-linked video first.
    if source_url:
        client = client_factory()
        try:
            details = client.details([video_id_from_url(source_url)])
            if not details:
                raise VideoError("VIDEO_UNAVAILABLE")
            candidate, reason = filter_candidate(details[0], details[0].get("snippet", {}).get("title", ""), (),
                                                 shared_video_config())
            if candidate is None:
                raise VideoError(reason)
            candidate = candidate.model_dump()
            keep = origin in {"SHARED", "VERIFIED"}
            relevant = keep or bool(menu_title_match(query["menu"], candidate["title"],
                                                                   candidate.get("description", ""), synonyms))
            result["source_video"] = {"url": candidate["url"], "origin": origin, "title": candidate["title"],
                                      "menu_relevant": relevant}
            if relevant:
                # A source link (not the user's own share) keeps one call for a searched candidate.
                analysis, entry = analyze(candidate, origin, GEMINI_CALL_CAP if keep else 1)
                if analysis is not None and (keep or entry["fit"]):
                    choose(analysis, entry, candidate, origin)
                    usage(client)
                    return _finish(result, counts, started, selection_cache, key)
                if origin == "VERIFIED":  # verified video kept; only steps with a validated scene get a segment
                    keep_without_scenes(candidate, entry)
                    usage(client)
                    return _finish(result, counts, started, selection_cache, key)
            if origin == "SHARED":  # the user's own video is never replaced by a searched one
                result["unselected_reason"] = "SHARED_VIDEO_UNUSABLE"
                usage(client)
                return _finish(result, counts, started, selection_cache, key)
        except VideoError as exc:
            result["errors"].append(exc.code)
            result["source_video"] = result["source_video"] or {"url": source_url, "origin": origin, "error": exc.code}
            if origin == "VERIFIED" and verified_info:
                # YouTube metadata unavailable (quota, network): the verified video is still the one offered.
                keep_without_scenes({k: verified_info.get(k) for k in ("video_id", "url", "title", "channel", "duration_sec")},
                                    {"video_id": verified_info.get("video_id"), "origin": origin, "error": exc.code}, record=True)
                usage(client)
                return _finish(result, counts, started, selection_cache, key)
            if origin == "SHARED":
                result["unselected_reason"] = "SHARED_VIDEO_UNUSABLE"
                usage(client)
                return _finish(result, counts, started, selection_cache, key)
        usage(client)

    # 3. One search with the recipe-built query.
    result["query"] = query
    client = client_factory()
    try:
        found = SearchService(client, cache=search_cache if search_cache is not None else {}).search(
            query["menu"], synonyms=synonyms, config=config, query=query["text"])
    except VideoError as exc:
        usage(client)
        result["errors"].append(exc.code)
        result["unselected_reason"] = "SEARCH_FAILED"
        return _finish(result, counts, started, selection_cache, key)
    usage(client)
    result["search"] = {"query": found["diagnostics"]["query"], "results": found["diagnostics"]["search_results"],
                        "passed_filter": len(found["candidates"]),
                        "rejected_by_reason": found["diagnostics"]["rejected_by_reason"], "cache_hit": found.get("cache_hit")}
    seen = {a["video_id"] for a in result["analyzed"]}
    ranked = rank_candidates([c for c in found["candidates"] if c["video_id"] not in seen], recipe, query, synonyms=synonyms)
    result["candidates"] = [{k: c.get(k) for k in ("video_id", "url", "title", "channel", "duration_sec", "view_count",
                                                   "selection_rank", "selection_score", "score_reasons")} for c in ranked]
    if not ranked:
        # P0 TASK 3: no Korean video passed the filters (e.g. the exact title is rare in Korean video titles):
        # widen to English and the dish's own language instead of stopping.
        fit = _wider_languages(recipe, query, languages, result, counts, cap, started, deadline_sec, config,
                               client_factory, search_cache, analyze, usage, []) if languages is not None else []
        if fit:
            choose(*fit[0], "SEARCH")
        else:
            result["unselected_reason"] = "NO_FIT_VIDEO" if any(a.get("language") for a in result["analyzed"]) \
                else "NO_CANDIDATES"
        return _finish(result, counts, started, selection_cache, key)

    # 4. Analyse the best candidate; the next one once when the first is not fit. Gemini cap includes step 2.
    # Policy: a fresh candidate beats a schema-recovery retry of the same video, so the first candidate gets one
    # call when a second one exists; recovery is used only by the last candidate that can still be analysed.
    tried = []
    for index, candidate in enumerate(ranked):
        if len(tried) >= 2:
            break
        model_candidate = VideoCandidate.model_validate({k: v for k, v in candidate.items() if k in VideoCandidate.model_fields}).model_dump()
        if counts["gemini_calls"] >= cap["gemini"] and not cached(model_candidate):
            break
        last = len(tried) == 1 or index == len(ranked) - 1
        analysis, entry = analyze(model_candidate, "SEARCH", GEMINI_CALL_CAP if last else 1)
        tried.append((analysis, entry, model_candidate))
        if analysis is not None and entry["fit"]:
            break
        if entry.get("stop") or entry.get("error") in {"PROVIDER_QUOTA_EXHAUSTED", "PROVIDER_AUTHENTICATION",
                                                       "PROVIDER_MODEL_INVALID"}:
            break
    fit = [t for t in tried if t[0] is not None and t[1]["fit"]]
    stopped = any(t[1].get("stop") or t[1].get("error") in {"PROVIDER_QUOTA_EXHAUSTED", "PROVIDER_AUTHENTICATION",
                                                            "PROVIDER_MODEL_INVALID"} for t in tried)
    # 5. P0 TASK 3: no Korean video fits -> one search in English, then one in the dish's own language.
    if not fit and languages is not None and not stopped:
        fit = _wider_languages(recipe, query, languages, result, counts, cap, started, deadline_sec, config,
                               client_factory, search_cache, analyze, usage, tried)
    if fit:
        best = max(fit, key=lambda t: (t[1]["match_rate"], t[1]["main_cooking_matched"], -t[1].get("video_tasks", 0)))
        choose(*best, "SEARCH")
    else:
        result["unselected_reason"] = "NO_FIT_VIDEO" if tried else "ANALYSIS_BUDGET_SPENT"
    return _finish(result, counts, started, selection_cache, key)


def _wider_languages(recipe, query, languages, result, counts, cap, started, deadline_sec, config, client_factory,
                     search_cache, analyze, usage, tried):
    """Search once per wider language (English, then the dish's own) and analyse its best new candidate. The video is
    still judged only by watching it; titles in another language only decide what is analysed."""
    from .languages import COOKING_TERMS, EXCLUDED_TERMS
    words, calls = languages(query["menu"], query["core_ingredients"])
    counts["translation_calls"] = counts.get("translation_calls", 0) + calls
    result["languages"] = words.model_dump() if words is not None else None
    if words is None:
        return []
    base = config or SearchConfig()
    seen = {a["video_id"] for a in result["analyzed"]}
    result.setdefault("wider_searches", [])
    for lang in [words.english, words.native]:
        if lang is None or counts["youtube_search_calls"] >= MAX_SEARCHES:
            continue
        if deadline_sec - (monotonic() - started) < MIN_SECONDS_FOR_ANOTHER_LANGUAGE:
            result["wider_searches"].append({"language": lang.language, "skipped": "DEADLINE"})
            break
        # Region stays KR: a video must be playable here. Only the language of the results changes.
        lang_config = base.model_copy(update={"language": lang.language,
                                              "cooking_terms": tuple(dict.fromkeys(base.cooking_terms + COOKING_TERMS)),
                                              "excluded_terms": tuple(dict.fromkeys(base.excluded_terms + EXCLUDED_TERMS))})
        text = " ".join([lang.menu] + [w for w in lang.ingredients if w.casefold() not in lang.menu.casefold()]
                        + (["recipe"] if lang.language == "en" else []))
        client = client_factory()
        try:
            found = SearchService(client, cache=search_cache if search_cache is not None else {}).search(
                lang.menu, synonyms=(query["menu"],), config=lang_config, query=text[:200])
        except VideoError as exc:
            usage(client)
            result["wider_searches"].append({"language": lang.language, "query": text, "error": exc.code})
            if exc.code in {"YOUTUBE_QUOTA_EXHAUSTED", "YOUTUBE_KEY_INVALID", "YOUTUBE_API_DISABLED", "YOUTUBE_NOT_CONFIGURED"}:
                break
            continue
        usage(client)
        local = {"menu": lang.menu, "core_ingredients": list(lang.ingredients)}
        ranked = rank_candidates([c for c in found["candidates"] if c["video_id"] not in seen], recipe, local,
                                 synonyms=(query["menu"],))
        record = {"language": lang.language, "query": found["diagnostics"]["query"],
                  "results": found["diagnostics"]["search_results"], "passed_filter": len(found["candidates"]),
                  "rejected_by_reason": found["diagnostics"]["rejected_by_reason"], "cache_hit": found.get("cache_hit"),
                  "candidates": [{k: c.get(k) for k in ("video_id", "url", "title", "channel", "duration_sec",
                                                        "selection_score")} for c in ranked[:3]]}
        result["wider_searches"].append(record)
        if not ranked:
            continue
        cap["gemini"] += LANGUAGE_GEMINI_CAP
        stop = False
        # Prod 12/18: the first video of a language often failed analysis (menu unconfirmed) while 5-6 others had
        # passed the filters; the next one is now watched too, one call each, within this language's cap.
        for index, raw in enumerate(ranked[:LANGUAGE_GEMINI_CAP]):
            if index and deadline_sec - (monotonic() - started) < MIN_SECONDS_FOR_ANOTHER_LANGUAGE:
                break
            candidate = VideoCandidate.model_validate({k: v for k, v in raw.items()
                                                       if k in VideoCandidate.model_fields}).model_dump()
            seen.add(candidate["video_id"])
            analysis, entry = analyze(candidate, "SEARCH_" + lang.language.upper(), 1)
            entry["language"] = lang.language
            tried.append((analysis, entry, candidate))
            if analysis is not None and entry["fit"]:
                return [(analysis, entry, candidate)]
            if entry.get("stop") or entry.get("error") in {"PROVIDER_QUOTA_EXHAUSTED", "PROVIDER_AUTHENTICATION",
                                                           "PROVIDER_MODEL_INVALID"}:
                stop = True
                break
        if stop:
            break
    return []


def _finish(result, counts, started, selection_cache, key):
    result["api_counts"] = dict(counts)
    result["request_elapsed_sec"] = round(monotonic() - started, 3)
    if counts["gemini_calls"] > GEMINI_CALL_CAP + 2 * LANGUAGE_GEMINI_CAP or counts["youtube_search_calls"] > MAX_SEARCHES:
        raise AssertionError("reference video request budget exceeded")  # programming error, never expected
    # Only settled outcomes are kept; a failure (quota, network, budget) is retried by a later request.
    settled = (result["status"] == "SELECTED" and not result.get("scenes_unavailable")) or \
        result["unselected_reason"] in {"NO_FIT_VIDEO", "NO_CANDIDATES"}
    if selection_cache is not None and settled:
        selection_cache.put(key, {k: v for k, v in result.items() if k not in {"api_counts", "request_elapsed_sec"}})
    return result
