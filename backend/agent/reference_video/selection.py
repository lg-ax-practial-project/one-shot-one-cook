"""Recipe-based reference video selection. Rules in code; the only model calls are the existing video analysis
(`analysis.analyze_candidates`) and the cached translation (`languages.search_languages`).

Order of sources for one request:
1. A YouTube link the user shared is always kept (original-video policy). A verified or remembered video, or the
   video the recipe source links to, is watched first and kept at once when it grades A.
2. Otherwise up to MAX_SEARCHES YouTube searches in order (TASK 1-2): the Korean menu name, its Korean aliases, the
   English and the dish's own name, then menu + core ingredients + method. Domestic and foreign videos alike; region
   stays KR so every result plays here. A title that does not spell the menu but names an alias or (last search) a
   core ingredient is a weaker candidate, never dropped for its title alone.
3. Candidates are ordered by cheap metadata (title, description, length); the best of each search are watched, up to
   MAX_ANALYSES videos, ANALYSIS_BATCH at once, within the request deadline and the server's daily quota reserve.
4. Each watched video is graded A/B/C (`grade_video`): C (another dish or another core method) is never offered;
   the first A ends the request; with only B the next searches still look for an A.

Only validated scenes (HIGH, inside the video, start < end) are linked, and each task only to a scene that shows its
own food and action and nothing the recipe does not use (`planning.video_link.match_tasks`). Nothing here changes the
recipe or plan.
"""
import copy
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep, time

from .search import (SearchConfig, SearchService, VideoCandidate, VideoError, YouTubeClient, filter_candidate,
                     menu_title_match, shared_video_config, video_id_from_url)

# v6 (TASK 1-2, 12/19): six searches in order, up to ten videos watched (three at once), A/B/C grade, failed searches
# kept only FAILURE_TTL_SEC. Earlier records (failures settled under the old title filter and single match score) are
# not reused.
SELECTION_VERSION = "reference-video-selection/v11"  # v11: video-only step actions; v10: scene text, food fit; v9: assembled dishes (plate as core method); v8: stricter scenes outside the step; v7: 429 never settles; one segment per step; scene rules
MATCH_RATE_THRESHOLD = 0.30  # A grade bar (unchanged): valid per-task match rate with the main cooking task matched
MAX_SEARCHES = 6             # YouTube search.list per request (100 units each)
MAX_ANALYSES = 10            # videos watched per request, one Gemini call each (no schema retry)
GEMINI_CALL_CAP = MAX_ANALYSES
ANALYSIS_BATCH = 3           # videos watched in parallel
FIRST_BATCH = 1              # the Korean menu search: its best one first (often enough; saves calls)
ROUND_BATCH = 2              # each later search: its best two new ones; the rest when budget is left at the end
DEFAULT_DEADLINE_SEC = 60    # per request; Backend may set another value from measured response times
MIN_SECONDS_FOR_ANALYSIS = 15
FAILURE_TTL_SEC = 6 * 3600   # a complete search that found nothing is retried after this
VARIANT_TTL_SEC = 24 * 3600  # a B (variant) choice is reviewed again after this, looking for an A
EMPTY_SEARCH_TTL_SEC = 3600  # a YouTube result list with no usable candidate
LEASE_GRACE_SEC = 30
RATE_LIMIT_BACKOFF_SEC = 3
LEASE_POLL_SEC = 2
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
            from agent.planning.video_link import video_action
            action = classify(task["instruction"]) or video_action(task["instruction"])
            from agent.planning.video_link import ASSEMBLE, ASSEMBLY_ACTION, COOKING_SETUP
            if action is None and ASSEMBLE.search(task["instruction"]) and not COOKING_SETUP.search(task["instruction"]):
                action = ASSEMBLY_ACTION
            plan_like = {"ingredients": [{"name": i.get("name"), "recipe_id": recipe.get("recipe_id")}
                                         for i in recipe.get("ingredients") or [] if isinstance(i, dict)]}
            from agent.planning.video_link import other_actions
            out.append({"task_id": k, "step_key": k, "action": action, "explainable": True,
                        "targets": sorted(targets(task, plan_like, action)) if action else [],
                        "alt_actions": other_actions(task["instruction"], action) if action else []})
        return out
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


def task_matches(analysis, tasks, scene_texts=None, recipe_scope=None):
    """Per task start/end and match status from one validated analysis (start/end None when not matched).
    G02: the same per-task scene check as the link (`planning.video_link.match_tasks`), so a candidate's match rate
    counts only scenes that show the task's own food and action. scene_texts: recipe_step_id -> text of the scene
    when the analysis has no observation (a shared video recipe, whose steps were written from that same video)."""
    from agent.planning.video_link import match_tasks
    return match_tasks(analysis, tasks, scene_texts=scene_texts, recipe_scope=recipe_scope)


def judge(rows, threshold=MATCH_RATE_THRESHOLD, heat_required=True, core=None):
    # A step with no action a video can show ("버터 나누기", "물기 빼기") can never match; counting it only lowered every
    # video's rate (prod 12/18: 크림소스파스타 3 of 9 such steps). It is left out, like waits and checks.
    explainable = [r for r in rows if r["match_status"] != "NOT_VIDEO_TASK" and r.get("unmatched_reason") != "NO_VISIBLE_ACTION"]
    matched = [r for r in explainable if r["video_start_sec"] is not None]
    # v11 (12/20, 햄버거): the main cooking is the heat step of a core ingredient (or of a food named only generically,
    # "패티를 굽는다"), not toasting the bun.
    heat = [r for r in explainable if r.get("action") in HEAT_ACTIONS and (
        not core or not r.get("targets") or any(_seen(k, _key_set(r.get("targets"))) for k in core))] if heat_required else []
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


# ---------------------------------------------------------------------------------------------------------------
# TASK 2: same-dish judgement and recommendation grade (A/B/C), by code from the one analysis of the video.
# The analysis prompt is unchanged, so stored analyses are graded again without watching the video again.
DISTINCTIVE_METHODS = {"deep_fry", "bake"}
METHOD_FAMILIES = [frozenset({"stir_fry", "pan_fry"}), frozenset({"boil"}), frozenset({"deep_fry"}), frozenset({"bake"})]


def _method_family(action):
    return next((f for f in METHOD_FAMILIES if action in f), frozenset({action}))


def _key_set(names):
    from agent.step_images.match import ingredient_key
    return {k for k in (ingredient_key(n) for n in names or [] if isinstance(n, str)) if k}


def _seen(key, seen):
    return any(key == s or (len(key) >= 2 and len(s) >= 2 and (key in s or s in key)) for s in seen)


def grade_video(analysis, rows, recipe, tasks, core=None):
    """A / B / C with reasons (TASK 2-3). C: another dish (the analysis says the menu differs), or the core cooking
    method differs (a fried video for a stir-fried recipe, no scene of the recipe's own heat method). A: same dish,
    every core ingredient seen and the per-task scene check passes the unchanged match bar (MATCH_RATE_THRESHOLD and a
    matched main cooking task). B: same dish with the same core method, but a main ingredient or the step coverage
    differs (a variant), and at least one task has its own verified scene. Scores never decide C or A alone."""
    observation = (analysis or {}).get("observation") or {}
    verdict = judge(rows, core=_key_set(core if core is not None else core_ingredients(recipe)[0]))
    if not observation:
        return None, ["NO_SCENE_ANALYSIS"], verdict
    if not observation.get("media_observed") or not observation.get("menu_matched"):
        return "C", ["DIFFERENT_DISH"], verdict
    scenes = [s for s in observation.get("video_steps") or [] if s.get("confidence") == "HIGH"]
    scene_actions = {a for s in scenes for a in s.get("actions") or []}
    seen = _key_set(list(observation.get("ingredients") or []) + [i for s in scenes for i in s.get("ingredients") or []])
    core = core if core is not None else core_ingredients(recipe)[0]
    core_keys = _key_set(core)
    actions = {t.get("action") for t in tasks if t.get("explainable", True) and t.get("action")}
    heat = actions & HEAT_ACTIONS
    reasons = []
    # An assembled dish (open sandwich, canapé): most steps put foods together on a base and a light heat step
    # ("바게트를 살짝 토스트") is not its core method. Its core method is the assembly, shown as 'plate' scenes.
    plan_actions = [t.get("action") for t in tasks if t.get("explainable", True) and t.get("action")]
    assembled = plan_actions.count("plate") > sum(a in HEAT_ACTIONS for a in plan_actions) + 1
    if assembled:
        if "plate" not in scene_actions:
            return "C", ["CORE_METHOD_NOT_SEEN:plate"], verdict
        heat = set()
        actions = {"plate"}
        verdict = judge(rows, heat_required=False)  # a light toast is not the main cooking scene of a sandwich
    video_methods = {f for a in scene_actions for f in [_method_family(a)]}
    if heat:
        missing = {a for a in heat & DISTINCTIVE_METHODS if a not in scene_actions}
        if missing:
            return "C", ["CORE_METHOD_NOT_SEEN:" + ",".join(sorted(missing))], verdict
        if not any(_method_family(a) in video_methods for a in heat):
            return "C", ["CORE_METHOD_NOT_SEEN:" + ",".join(sorted(heat))], verdict
    elif actions and not any(_same_scene_action(a, scene_actions) for a in actions):
        return "C", ["CORE_METHOD_NOT_SEEN"], verdict
    # A distinctive method the recipe never uses, done to a core ingredient (fried instead of stir-fried).
    other = {a for s in scenes for a in s.get("actions") or [] if a in DISTINCTIVE_METHODS and a not in heat
             and (not core_keys or any(_seen(k, _key_set(s.get("ingredients"))) for k in core_keys))}
    if other:
        return "C", ["OTHER_CORE_METHOD:" + ",".join(sorted(other))], verdict
    core_missing = sorted(k for k in core_keys if not _seen(k, seen))
    if core_missing:
        reasons.append("CORE_INGREDIENT_NOT_SEEN:" + ",".join(core_missing))
    if not verdict["fit"]:
        reasons.append(verdict["unfit_reason"] or "BELOW_MATCH_THRESHOLD")
    if not reasons:
        return "A", ["SAME_DISH_CORE_INGREDIENTS_AND_METHOD"], verdict
    if verdict["matched_tasks"] < 1:
        return "C", reasons + ["NO_VERIFIED_STEP_SCENE"], verdict
    return "B", reasons, verdict


def _same_scene_action(action, scene_actions):
    from agent.planning.video_link import _same_action
    return _same_action(action, scene_actions)


def search_plan(query, words, base_synonyms=()):
    """TASK 1-2 order: the Korean menu name; its Korean aliases, the English and the dish's own name; then menu + core
    ingredients + characteristic method. At most MAX_SEARCHES; a search the plan already holds is not repeated."""
    from .languages import COOKING_TERMS, EXCLUDED_TERMS
    menu = query["menu"]
    aliases = tuple(words.korean_aliases[:2]) if words is not None else ()
    korean = tuple(dict.fromkeys(tuple(base_synonyms) + aliases))
    plan = [{"kind": "MENU", "language": "ko", "menu": menu, "text": menu + " 만드는 법", "synonyms": korean, "related": ()}]
    for alias in aliases:
        plan.append({"kind": "ALIAS", "language": "ko", "menu": menu, "text": alias + " 만드는 법", "synonyms": korean,
                     "related": ()})
    for kind, lang in (("ENGLISH", words.english if words else None), ("NATIVE", words.native if words else None)):
        if lang is None:
            continue
        text = lang.menu + (" recipe" if lang.language == "en" else "")
        plan.append({"kind": kind, "language": lang.language, "menu": lang.menu, "text": text[:200],
                     "synonyms": (menu,) + aliases, "related": (), "terms": (COOKING_TERMS, EXCLUDED_TERMS)})
    # Last: the recipe's own words (menu + core ingredients + method). Titles naming a core ingredient stay as weaker
    # candidates here; the analysis decides whether the video is the same dish.
    plan.append({"kind": "MENU_INGREDIENT_METHOD", "language": "ko", "menu": menu, "text": query["text"],
                 "synonyms": korean, "related": tuple(query["core_ingredients"])})
    unique, seen = [], set()
    for entry in plan:
        mark = (entry["language"], _compact(entry["text"]))
        if mark not in seen:
            seen.add(mark)
            unique.append(entry)
    return unique[:MAX_SEARCHES]


STOP_CODES = {"PROVIDER_QUOTA_EXHAUSTED", "PROVIDER_AUTHENTICATION", "PROVIDER_MODEL_INVALID"}


def select_reference_video(recipe, provider, *, plan=None, roles=None, shared_url=None, client_factory=YouTubeClient,
                           cache=None, selection_cache=None, search_cache=None, config=None, synonyms=None,
                           deadline_sec=DEFAULT_DEADLINE_SEC, verified_url=None, verified_info=None, languages=None,
                           quota=None, clock=time):
    """One request: returns the selection record (never raises for a video problem; cooking never waits on it).

    `analysis` in the result is the unchanged `analyze_candidates` output of the selected video, so
    `planning.video_link.link_result` links it exactly as before.

    languages: optional `(menu, core_ingredients) -> (SearchLanguages | None, model_calls)` (languages.search_languages)
    for the Korean aliases, the English and the dish's own name. quota: optional `quota.DailyQuota`, the server-wide
    daily budget; under its reserve no new search or video analysis starts and only stored results are used."""
    from agent.planning.video_link import analysis_from_video_recipe, recipe_fingerprint
    from .analysis import VideoAnalysisFailed, analysis_key, analyze_candidates, reference_from_recipe
    from .quota import YOUTUBE_DETAILS_UNITS, YOUTUBE_SEARCH_UNITS

    started = monotonic()
    recipe = _keyed(recipe)
    config = config or SearchConfig()
    if synonyms is None:
        from agent.recommendation.normalization import POLICY as NAMES
        synonyms = tuple(NAMES.get("title_aliases", {}).get(_compact(recipe_menu(recipe)), ()))
    tasks = explainable_tasks(recipe, plan)
    counts = {"youtube_search_calls": 0, "youtube_details_calls": 0, "gemini_calls": 0, "schema_recoveries": 0}
    query = build_query(recipe, roles)
    model = getattr(provider, "model", None)
    source_url, origin = _source_url(recipe, shared_url, verified_url)
    key = selection_key(recipe, tasks, model, query["text"], shared_url or ("verified:" + verified_url if verified_url else None))
    lease_key = "lease:" + key

    def stored_result():
        stored = selection_cache.get(key) if selection_cache is not None else None
        if not stored or stored.get("recipe_id") != recipe["recipe_id"] or stored.get("selection_key") != key:
            return None
        # TASK 1-4: a failed search or a variant (B) is reused only for a while, so a later request tries again.
        ttl = FAILURE_TTL_SEC if stored.get("status") != "SELECTED" else \
            VARIANT_TTL_SEC if (stored.get("match") or {}).get("grade") == "B" else None
        if ttl is not None and clock() - float(stored.get("settled_at") or 0) > ttl:
            return None
        return {**stored, "cache_hit": True, "api_counts": {k: 0 for k in counts},
                "request_elapsed_sec": round(monotonic() - started, 3)}

    hit = stored_result()
    if hit:
        return hit
    if selection_cache is not None:
        # TASK 1-4: the same selection already running elsewhere (another session of the same recipe) is waited for
        # instead of searched and watched twice.
        lease = selection_cache.get(lease_key)
        while isinstance(lease, dict) and float(lease.get("until") or 0) > clock() and \
                monotonic() - started < deadline_sec + LEASE_GRACE_SEC:
            sleep(LEASE_POLL_SEC)
            hit = stored_result()
            if hit:
                return {**hit, "waited_for_running_selection": True}
            lease = selection_cache.get(lease_key)
        selection_cache.put(lease_key, {"until": clock() + deadline_sec + LEASE_GRACE_SEC})
    reference = reference_from_recipe(recipe)
    core = query["core_ingredients"]
    result = {"schema_version": SELECTION_VERSION, "selection_key": key, "recipe_id": recipe["recipe_id"],
              "recipe_version": recipe.get("version"), "recipe_fingerprint": recipe_fingerprint(recipe),
              "query": None, "threshold": MATCH_RATE_THRESHOLD, "source_video": None, "candidates": [],
              "analyzed": [], "selected_video": None, "analysis": None, "task_matches": [], "match": None,
              "status": "NO_VIDEO", "unselected_reason": None, "errors": [], "cache_hit": False, "searches": [],
              "search_complete": False}
    graded = []  # (analysis, entry, candidate, origin) of A/B videos
    analyses = {}  # video_id -> analysis of every video watched in this request

    def remaining():
        return deadline_sec - (monotonic() - started)

    def usage(client):
        searches = client.counts.get("search_calls", 0)
        details = client.counts.get("details_calls", 0)
        counts["youtube_search_calls"] += searches
        counts["youtube_details_calls"] += details
        if quota is not None:
            quota.record("youtube_units", searches * YOUTUBE_SEARCH_UNITS + details * YOUTUBE_DETAILS_UNITS)

    def cached(candidate):
        return bool(cache is not None and cache.get(analysis_key(VideoCandidate.model_validate(candidate), reference, model)))

    def watch(candidate):
        """One video, one Gemini call at most (no schema retry: a fresh candidate is worth more). Thread-safe."""
        try:
            analysis = analyze_candidates([candidate], reference, provider, cache=cache, max_calls=1,
                                          deadline_sec=max(1, remaining()), call_timeout=max(1, min(90, remaining())))
            return analysis, ({} if analysis.get("cache_hit") else analysis.get("api_counts", {})), None, False
        except VideoAnalysisFailed as exc:
            return None, exc.api_counts, exc.code, exc.code in STOP_CODES
        except VideoError as exc:  # model not configured, key missing: no call was made
            return None, {}, exc.code, True
        except Exception as exc:  # noqa: BLE001 - a timeout/rate limit escaped after one sent call: stop here
            return None, {"gemini_calls": 1}, getattr(exc, "code", type(exc).__name__), True

    def record(candidate, origin_name, outcome, language=None):
        analysis, spent, error, stop = outcome
        counts["gemini_calls"] += spent.get("gemini_calls", 0)
        counts["schema_recoveries"] += spent.get("schema_recoveries", 0)
        if quota is not None:
            quota.record("gemini_video_calls", spent.get("gemini_calls", 0))
        entry = {"video_id": candidate["video_id"], "origin": origin_name, "title": candidate.get("title"),
                 "menu_match_title": candidate.get("menu_match")}
        if language:
            entry["language"] = language
        if analysis is None:
            entry.update(error=error, fit=False, grade="C" if error == "VIDEO_MEDIA_OR_MENU_UNCONFIRMED" else None,
                         unfit_reason="DIFFERENT_DISH_OR_NOT_SEEN" if error == "VIDEO_MEDIA_OR_MENU_UNCONFIRMED"
                         else "ANALYSIS_FAILED" if spent else "ANALYSIS_UNAVAILABLE", stop=stop)
        else:
            analyses[candidate["video_id"]] = analysis
            rows = task_matches(analysis, tasks, recipe_scope=scope)
            grade, reasons, verdict = grade_video(analysis, rows, recipe, tasks, core)
            entry.update(verdict, grade=grade, grade_reasons=reasons, cache_hit=bool(analysis.get("cache_hit")),
                         task_matches=rows)
            if grade in {"A", "B"}:
                graded.append((analysis, entry, candidate, origin_name))
        result["analyzed"].append(entry)
        return entry

    def watch_many(batch):
        """Watch up to ANALYSIS_BATCH videos at once (each its own Gemini call); returns the entries in order."""
        if len(batch) == 1:
            return [record(batch[0][0], batch[0][1], watch(batch[0][0]), batch[0][2])]
        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            outcomes = list(pool.map(lambda b: watch(b[0]), batch))
        return [record(c, o, outcome, lang) for (c, o, lang), outcome in zip(batch, outcomes)]

    def best_a():
        return next((g for g in graded if g[1]["grade"] == "A"), None)

    def choose(analysis, entry, candidate, origin_name):
        result.update(selected_video={**{k: candidate.get(k) for k in ("video_id", "url", "title", "channel", "duration_sec")},
                                      "origin": origin_name},
                      analysis=analysis, task_matches=entry["task_matches"],
                      match={**{k: entry.get(k) for k in ("video_tasks", "matched_tasks", "match_rate", "threshold",
                                                          "main_cooking_tasks", "main_cooking_matched", "fit")},
                             "grade": entry.get("grade"), "grade_reasons": entry.get("grade_reasons")},
                      status="SELECTED")

    def choose_best():
        """A first (higher match rate), then B (more matched tasks); nothing when only C was found."""
        if not graded:
            return False
        rank = {"A": 0, "B": 1}
        # v11 (12/20 replay): within a grade, segments on the analysis' own scene for their step weigh over segments
        # found elsewhere (3rd prod check: every replaced video's doubtful segment was one found elsewhere).
        def own_minus_found(entry):
            rows = [r for r in entry.get("task_matches") or [] if r.get("video_start_sec") is not None]
            own = sum(r.get("match_basis") in {"SOURCE_STEP_SCENE", "CONSECUTIVE_SCENES"} for r in rows)
            return own - (len(rows) - own)
        best = min(graded, key=lambda g: (rank[g[1]["grade"]], -own_minus_found(g[1]), -g[1]["match_rate"],
                                          -g[1]["matched_tasks"], -g[1]["main_cooking_matched"]))
        choose(*best)
        return True

    def keep_without_scenes(candidate, entry, record_entry=False):
        """A verified video whose analysis is unavailable (quota, network): offered with no step segments (pictures
        guide instead). Not cached as settled, so a later request analyses it again."""
        empty = {"schema_version": "verified-video-without-scenes/v1", "recipe_id": recipe["recipe_id"],
                 "recipe_version": recipe.get("version"), "recipe_fingerprint": recipe_fingerprint(recipe),
                 "video": {k: candidate.get(k) for k in ("video_id", "url", "title", "duration_sec")},
                 "step_map": [], "observation": {}, "model": None, "prompt_version": None, "cache_key": None}
        rows = task_matches(empty, tasks)
        entry = {**entry, **judge(rows), "task_matches": rows, "grade": None, "grade_reasons": ["NO_SCENE_ANALYSIS"]}
        if record_entry:
            result["analyzed"].append(entry)
        choose(empty, entry, candidate, "VERIFIED")
        result["scenes_unavailable"] = True

    def finish():
        return _finish(result, counts, started, selection_cache, key, lease_key, clock, quota)

    from agent.planning.video_link import recipe_scope
    scope = recipe_scope(recipe, tasks)

    # 1. A shared video recipe already carries its scenes (no second video call).
    linked = analysis_from_video_recipe(recipe)
    if linked is not None:
        rows = task_matches({**linked, "observation": {}}, tasks,
                            {s["step_key"]: s.get("instruction") or "" for s in recipe.get("steps") or []})
        entry = {"video_id": linked["video"]["video_id"], "origin": "SHARED_VIDEO_RECIPE", **judge(rows),
                 "cache_hit": False, "task_matches": rows, "grade": None, "grade_reasons": ["USER_SHARED_VIDEO"]}
        result["analyzed"].append(entry)
        result["source_video"] = {"url": linked["video"]["url"], "origin": "SHARED_VIDEO_RECIPE"}
        choose(linked, entry, linked["video"], "SHARED_VIDEO_RECIPE")
        return finish()

    # 2. Shared link / verified or remembered video / source-linked video first.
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
            keep = origin == "SHARED"
            relevant = origin in {"SHARED", "VERIFIED"} or bool(
                menu_title_match(query["menu"], candidate["title"], candidate.get("description", ""), synonyms))
            result["source_video"] = {"url": candidate["url"], "origin": origin, "title": candidate["title"],
                                      "menu_relevant": relevant}
            if relevant:
                entry = record(candidate, origin, watch(candidate))
                if keep and candidate["video_id"] in analyses:
                    # The user's own video is always kept (original-video policy); only verified scenes are linked.
                    choose(analyses[candidate["video_id"]], entry, candidate, origin)
                    usage(client)
                    return finish()
                if entry.get("grade") == "A":
                    choose(*best_a())
                    usage(client)
                    return finish()
                if origin == "VERIFIED" and entry.get("task_matches") is None and entry.get("grade") is None:
                    keep_without_scenes(candidate, entry)  # analysis unavailable: offered without segments
                    usage(client)
                    return finish()
            if origin == "SHARED":  # the user's own video is never replaced by a searched one
                result["unselected_reason"] = "SHARED_VIDEO_UNUSABLE"
                usage(client)
                return finish()
        except VideoError as exc:
            result["errors"].append(exc.code)
            result["source_video"] = result["source_video"] or {"url": source_url, "origin": origin, "error": exc.code}
            if origin == "VERIFIED" and verified_info:
                # YouTube metadata unavailable (quota, network): the verified video is still the one offered.
                keep_without_scenes({k: verified_info.get(k) for k in ("video_id", "url", "title", "channel", "duration_sec")},
                                    {"video_id": verified_info.get("video_id"), "origin": origin, "error": exc.code},
                                    record_entry=True)
                usage(client)
                return finish()
            if origin == "SHARED":
                result["unselected_reason"] = "SHARED_VIDEO_UNUSABLE"
                usage(client)
                return finish()
        usage(client)

    # 3. Searches in order (TASK 1-2), each followed by watching its best new candidates; stop at the first A.
    result["query"] = query
    words = None
    if languages is not None:
        words, calls = languages(query["menu"], core)
        counts["translation_calls"] = calls
        result["languages"] = words.model_dump() if words is not None else None
    plan_searches = search_plan(query, words, synonyms)
    pending = {}  # video_id -> (ranked candidate, language)
    analyzed_ids = {a["video_id"] for a in result["analyzed"]}
    stop = False

    def watch_next(limit):
        nonlocal stop
        order = sorted(pending.values(), key=lambda p: (not p[0].get("menu_match", True), -p[0]["selection_score"],
                                                        p[0]["selection_rank"], p[0]["video_id"]))
        batch = []
        for raw, lang in order:
            if len(batch) >= limit:
                break
            candidate = VideoCandidate.model_validate({k: v for k, v in raw.items() if k in VideoCandidate.model_fields}).model_dump()
            free = cached(candidate)
            if not free:
                if counts["gemini_calls"] + sum(1 for b in batch if not b[3]) >= GEMINI_CALL_CAP:
                    continue
                if remaining() < MIN_SECONDS_FOR_ANALYSIS:
                    result.setdefault("skipped", []).append("DEADLINE")
                    continue
                if quota is not None and not quota.allows("gemini_video_calls", 1 + sum(1 for b in batch if not b[3])):
                    result["quota_limited"] = True
                    continue
            batch.append((candidate, "SEARCH" if lang == "ko" else "SEARCH_" + lang.upper(), lang, free))
        for candidate, _, _, _ in batch:
            pending.pop(candidate["video_id"], None)
            analyzed_ids.add(candidate["video_id"])
        if not batch:
            return False
        entries = watch_many([(c, o, lang if lang != "ko" else None) for c, o, lang, _ in batch])
        if any(e.get("stop") for e in entries):
            stop = True
        return True

    for index, spec in enumerate(plan_searches):
        if stop or best_a() or counts["youtube_search_calls"] >= MAX_SEARCHES:
            break
        if remaining() < MIN_SECONDS_FOR_ANALYSIS:
            result["searches"].append({"kind": spec["kind"], "language": spec["language"], "skipped": "DEADLINE"})
            break
        if quota is not None and not quota.allows("youtube_units", YOUTUBE_SEARCH_UNITS + YOUTUBE_DETAILS_UNITS):
            result["quota_limited"] = True
            result["searches"].append({"kind": spec["kind"], "language": spec["language"], "skipped": "DAILY_RESERVE"})
            break
        lang_config = config if spec["language"] == "ko" else config.model_copy(update={
            "language": spec["language"],
            "cooking_terms": tuple(dict.fromkeys(config.cooking_terms + spec["terms"][0])),
            "excluded_terms": tuple(dict.fromkeys(config.excluded_terms + spec["terms"][1]))})
        client = client_factory()
        try:
            found = SearchService(client, cache=search_cache if search_cache is not None else {}).search(
                spec["menu"], synonyms=spec["synonyms"], config=lang_config, query=spec["text"],
                related=spec["related"], empty_ttl=EMPTY_SEARCH_TTL_SEC)
        except VideoError as exc:
            usage(client)
            result["errors"].append(exc.code)
            result["searches"].append({"kind": spec["kind"], "language": spec["language"], "query": spec["text"],
                                       "error": exc.code})
            if exc.code in {"YOUTUBE_QUOTA_EXHAUSTED", "YOUTUBE_KEY_INVALID", "YOUTUBE_API_DISABLED", "YOUTUBE_NOT_CONFIGURED"}:
                break
            if exc.code == "YOUTUBE_RATE_LIMITED" and remaining() > MIN_SECONDS_FOR_ANALYSIS + RATE_LIMIT_BACKOFF_SEC:
                sleep(RATE_LIMIT_BACKOFF_SEC)  # still limited after the client's own retry: slow down before the next
            continue
        usage(client)
        local = query if spec["language"] == "ko" else {"menu": spec["menu"], "core_ingredients": list(
            (words.english if spec["kind"] == "ENGLISH" else words.native).ingredients)}
        ranked = rank_candidates([c for c in found["candidates"] if c["video_id"] not in analyzed_ids], recipe, local,
                                 synonyms=spec["synonyms"])
        record_search = {"kind": spec["kind"], "language": spec["language"], "query": found["diagnostics"]["query"],
                         "results": found["diagnostics"]["search_results"], "passed_filter": len(found["candidates"]),
                         "rejected_by_reason": found["diagnostics"]["rejected_by_reason"],
                         "cache_hit": found.get("cache_hit"),
                         "candidates": [{k: c.get(k) for k in ("video_id", "title", "duration_sec", "selection_score",
                                                               "menu_match")} for c in ranked[:5]]}
        result["searches"].append(record_search)
        if index == 0:
            result["search"] = record_search  # kept for readers of the first (Korean) search
        for c in ranked:
            pending.setdefault(c["video_id"], (c, spec["language"]))
            result["candidates"].append({k: c.get(k) for k in ("video_id", "url", "title", "channel", "duration_sec",
                                                               "view_count", "selection_rank", "selection_score",
                                                               "score_reasons", "menu_match")})
        watch_next(FIRST_BATCH if index == 0 else ROUND_BATCH)
    # Complete only when every planned search really ran: an error (429, network) or a skip is never settled as
    # "no video" (12/19 prod: three menus whose searches all answered 429 were stored as NO_CANDIDATES for 6 h).
    result["search_complete"] = bool(result["searches"]) and len(result["searches"]) == len(plan_searches) and not any(
        s.get("skipped") or s.get("error") for s in result["searches"])
    # 4. Budget left and still no A: watch the remaining candidates, best first.
    while not stop and not best_a() and pending and counts["gemini_calls"] < GEMINI_CALL_CAP and \
            remaining() >= MIN_SECONDS_FOR_ANALYSIS and not result.get("quota_limited"):
        if not watch_next(ANALYSIS_BATCH):
            break
    if pending and not best_a():
        result["search_complete"] = False if (counts["gemini_calls"] < GEMINI_CALL_CAP and not stop) else result["search_complete"]
    if choose_best():
        return finish()
    searched = [s for s in result["searches"] if not s.get("error") and not s.get("skipped")]
    result["unselected_reason"] = "NO_FIT_VIDEO" if result["analyzed"] else \
        "SEARCH_FAILED" if result["searches"] and not searched else \
        "NO_CANDIDATES" if searched and not result.get("quota_limited") else "ANALYSIS_BUDGET_SPENT"
    return finish()


def _finish(result, counts, started, selection_cache, key, lease_key=None, clock=time, quota=None):
    result["api_counts"] = dict(counts)
    result["request_elapsed_sec"] = round(monotonic() - started, 3)
    if quota is not None:
        result["daily_quota"] = quota.snapshot()
    if counts["gemini_calls"] > GEMINI_CALL_CAP or counts["youtube_search_calls"] > MAX_SEARCHES:
        raise AssertionError("reference video request budget exceeded")  # programming error, never expected
    # Only settled outcomes are kept. A failure (quota, network, deadline, unfinished search) is retried by a later
    # request; a complete search that found nothing is kept only for FAILURE_TTL_SEC (stored_result checks it).
    settled = (result["status"] == "SELECTED" and not result.get("scenes_unavailable")) or \
        (result["unselected_reason"] in {"NO_FIT_VIDEO", "NO_CANDIDATES"} and result.get("search_complete")
         and not result.get("quota_limited"))
    if selection_cache is not None:
        if settled:
            selection_cache.put(key, {**{k: v for k, v in result.items() if k not in {"api_counts", "request_elapsed_sec",
                                                                                      "daily_quota"}},
                                      "settled_at": clock()})
        if lease_key:
            selection_cache.put(lease_key, {"until": 0})
    return result
