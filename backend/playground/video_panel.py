"""Optional reference video UI. Workers perform I/O; fragments only poll snapshots."""
import os

import streamlit as st

from agent.reference_video.search import VideoError, canonical_video_url, video_id_from_url
from playground.video_messages import shared_video_status, video_message
from playground.video_adapter import (DevelopmentVideoJobs, selected_job_key, recipe_operation,
    shared_operation, job_key, applicable_result, playback)


@st.cache_resource
def video_jobs():
    return DevelopmentVideoJobs()


@st.cache_resource
def search_cache():
    return {}


def configured_model():
    return st.session_state.get("reference_video_model", os.getenv("REFERENCE_VIDEO_MODEL", "")).strip()


def is_new_result(results, key, result):
    """The job store hands back a fresh copy on every poll, so compare by value: an identity check reran forever."""
    return results.get(key) != result


@st.fragment(run_every=1)
def poll_recipe(key, recipe_id, version, scope, token):
    snapshot = video_jobs().snapshot(key)
    current = st.session_state.get("video_selection_tokens", {}).get(scope)
    if current != token:
        st.caption("이전 메뉴의 영상 결과는 적용하지 않습니다.")
        return
    st.session_state.setdefault("video_statuses", {})[(recipe_id, version)] = snapshot["status"]
    st.caption(f"참고 영상 {recipe_id}: {snapshot['status']} · {snapshot.get('phase', '')} · {snapshot.get('elapsed_sec', 0):.1f}초")
    if snapshot.get("error"):
        st.info(snapshot["error"] + " · 영상 없이 조리를 계속할 수 있습니다.")
    result = applicable_result(snapshot, selection_token=token, current_token=current, recipe_id=recipe_id, version=version)
    if result:
        fresh = is_new_result(st.session_state.setdefault("video_results", {}), (recipe_id, version), result)
        st.session_state["video_results"][(recipe_id, version)] = result
        st.write(result["video"]["title"])
        st.link_button("전체 참고 영상", result["video"]["url"])
    with st.expander("참고 영상 작업·호출·매핑"):
        st.json(snapshot)
    if result and fresh:
        st.rerun()  # TASK 4: the plan's video timeline (outside this fragment) shows the new segments at once


def render_selected_videos(ui, recipes, *, scope, selection_token):
    """Called on menu selection; no initial search/analyze button is required."""
    st.session_state.setdefault("video_selection_tokens", {})[scope] = selection_token
    if not recipes:
        return
    ui.subheader("참고 영상 · Planning과 독립 처리")
    model = configured_model()
    if not model:
        ui.info("참고 영상 UNAVAILABLE · 사이드바에서 확인된 영상 모델 ID를 지정하세요. 영상 없이 Planning/Cooking을 진행할 수 있습니다.")
        return
    for recipe in recipes:
        rid, version = recipe["recipe_id"], recipe["recipe_version"]
        if rid.startswith(("fixture", "test-")):
            ui.caption("TEST_FIXTURE에는 실제 영상 API를 자동 호출하지 않습니다.")
            continue
        shared_url = None
        approved = st.session_state.get("video_shared_source")
        if scope == "recognition" and approved and approved.get("input_token") == st.session_state.get("recognition_input_token"):
            shared_url = approved["url"]
        key = selected_job_key(rid, version, model, shared_url)
        try:
            video_jobs().submit(key, recipe_operation(rid, version, model, shared_url=shared_url, search_cache=search_cache()))
            poll_recipe(key, rid, version, scope, selection_token)
        except VideoError as exc:
            ui.info(video_message(exc.code) + " 영상 없이 계속할 수 있습니다.")


def submit_shared_video(url, input_token):
    """R02: the pasted text is reduced to one canonical video link first. A failed job for the same link is
    started again; a finished one is reused (no second Gemini call). Shared links have their own job slots."""
    canonical = canonical_video_url(url)
    model = configured_model()
    if not model:
        raise VideoError("VIDEO_MODEL_NOT_CONFIGURED")
    key = job_key("shared", canonical, model)
    video_jobs().submit(key, shared_operation(canonical, model), shared=True)
    st.session_state["video_shared_pending"] = {"key": key, "url": canonical, "input_token": input_token,
                                                "input_text": url, "video_id": video_id_from_url(url)}


@st.fragment(run_every=1)
def render_shared_video():
    pending = st.session_state.get("video_shared_pending")
    if not pending or pending["input_token"] != st.session_state.get("recognition_input_token"):
        return
    snapshot = video_jobs().snapshot(pending["key"])
    result = snapshot.get("result")
    kind, text = shared_video_status(snapshot, needs_choice=bool(result and (result.get("db_lookup") or {}).get("candidates")))
    if kind == "failed":
        st.warning(text)
        retry, hint = st.columns([1, 3])
        if retry.button("다시 시도", key="video_shared_retry_" + pending["key"][:12]):
            try:
                submit_shared_video(pending["url"], pending["input_token"])
            except VideoError as exc:
                st.warning(video_message(exc.code))
            st.rerun()
        hint.caption("영상이 안 되면 위 입력란에 메뉴 이름(예: 카레라이스)을 넣어 계속할 수 있어요.")
    elif kind == "running":
        st.info(text)
    else:
        st.success(text)
    if result:
        render_shared_result(result, pending)
    with st.expander("공유 영상 실제 미디어 분석·통계"):
        st.json(snapshot)


VIDEO_RECIPE_LABEL = "영상 기준 레시피 · 분량은 영상에서 확인된 것만 표시"
ORIGIN_TEXT = {"video_description": "영상 설명란에 적힌 레시피", "shared_video": "영상에서 보고 들은 레시피"}
OTHER_RECIPE = "DB · 영상과 다른 레시피"


def shared_menu_request(result):
    """R04: the video's own recipe as the Agent menu-source result the existing [웹]/[영상] selection plans from."""
    found = (result.get("video_recipe") or {}).get("planning_source")
    if not found:
        return None
    name = result["identity"]["menu_name"]
    return {"menu": name, "decision": "VIDEO_RECIPE", "web_search": {"triggered": False, "allowed": False},
            "menu_source": {"schema_version": "external-recipe/v1", "menu": name, "origin": "external", "status": "FOUND",
                            "recipe_id": found["recipe_id"], "title": found["title"], "planning_source": found,
                            "issues": (result["video_recipe"].get("report") or {}).get("issues") or [],
                            "verification": {"status": "external_unreviewed",
                                             "report": result["video_recipe"].get("report")}}}


def other_recipes(candidates):
    """R04: a DB recipe of the same name never stands in for the video's recipe; it is offered as a different one."""
    return [{**c, "menu_name": f"[{OTHER_RECIPE}] " + (c.get("menu_name") or "")} for c in candidates or []]


def video_reference(result):
    """Whole-video reference for Cooking of the video's own recipe (the video is the recipe's source)."""
    source = (result.get("video_recipe") or {}).get("planning_source")
    if not source:
        return None
    video = result["video"]
    return {"recipe_id": source["recipe_id"], "recipe_version": source["version"], "step_map": [],
            "video": {"url": video["url"], "title": video["title"], "duration_sec": video["duration_sec"]}}


def render_shared_result(result, pending):
    st.write({k: result["identity"].get(k) for k in ("menu_name", "other_names")})
    recipe = result.get("video_recipe") or {}
    basis = result.get("db_lookup", {})
    applied = (pending["key"], pending["input_token"])
    if st.session_state.get("video_shared_applied") != applied:
        lookup = result.get("db_lookup", {})
        st.session_state["recognition_candidates"] = other_recipes(lookup.get("candidates", []))
        st.session_state["recognition_result"] = lookup
        request = shared_menu_request(result)
        if request:
            st.session_state["recognition_menu_request"] = request
            reference = video_reference(result)
            st.session_state.setdefault("video_results", {})[(reference["recipe_id"], reference["recipe_version"])] = reference
        else:
            st.session_state.pop("recognition_menu_request", None)
        st.session_state["video_shared_source"] = {"url": pending["url"], "input_token": pending["input_token"]}
        st.session_state["video_shared_applied"] = applied
        st.rerun()
    if recipe.get("planning_source"):
        st.success(f"{VIDEO_RECIPE_LABEL} · {ORIGIN_TEXT.get(recipe['origin'], '')}. 아래 메뉴 선택에서 [영상] 항목으로 계획을 만들 수 있어요.")
        report = recipe.get("report") or {}
        if report.get("numeric_total"):
            st.caption(f"영상에서 근거를 확인한 수치 {report['numeric_backed']}/{report['numeric_total']}개만 썼어요. "
                       "근거 없는 분량·시간·온도는 비워 두었어요.")
        if basis.get("candidates"):
            st.caption(f"DB에 같은 이름의 레시피가 있지만 영상과 재료·순서가 다를 수 있어 '{OTHER_RECIPE}'로만 보여 드려요.")
        return
    st.warning("영상에서 조리법을 충분히 확인하지 못했어요. 아래 중 하나로 계속할 수 있어요.")
    st.markdown(("- DB의 같은 이름 레시피: 아래 메뉴 선택에서 고를 수 있어요(영상과 다른 레시피예요).\n" if basis.get("candidates") else "")
                + "- 웹 레시피 검색: 같은 메뉴 이름으로 웹 레시피를 찾아요(허용한 경우만).\n"
                + "- 메뉴 이름 직접 입력: 위 입력란에 메뉴 이름(예: 카레라이스)을 넣어 주세요.")
    allowed = bool(st.session_state.get("recognition_allow_web", False))
    need = web_search_need(result, allowed)
    if need in WEB_SEARCH_SKIPPED and need != "NOT_ALLOWED":
        st.info(WEB_SEARCH_SKIPPED[need])
    elif not basis.get("candidates"):
        disabled = need != "SEARCH"
        if disabled:
            st.caption("웹 레시피 검색을 쓰려면 입력 아래 \"웹 레시피 검색 허용\"을 켜 주세요.")
        if st.button("웹 레시피 검색 (Tavily 실제 호출)", key="video_shared_web_" + pending["key"][:12], disabled=disabled):
            # R04: only on the user's choice, through the same typed-menu path (DB, then the allowed web search).
            from playground.recognition_panel import run_menu_request_step
            with st.spinner("같은 메뉴의 웹 레시피를 찾는 중이에요."):
                try:
                    # Handover v2 E04: the next Korean spelling of the same dish is tried only when the previous
                    # name found neither a DB menu nor a verified web recipe (카차푸리 -> 하차푸리).
                    for name in menu_names(result["identity"]):
                        run_menu_request_step(st, {"kind": "TEXT", "text": name}, "공유 영상 메뉴")
                        if menu_request_found(st.session_state.get("recognition_menu_request")):
                            break
                except Exception as exc:  # noqa: BLE001 - shown in user words; the video result stays
                    st.session_state["video_shared_web_error"] = (applied, getattr(exc, "code", type(exc).__name__))
            st.rerun()
    failed = st.session_state.get("video_shared_web_error")
    if failed and failed[0] == applied:
        st.warning("웹 레시피 검색을 끝내지 못했어요. 메뉴 이름을 텍스트로 입력해 다시 시도해 주세요.")


WEB_SEARCH_SKIPPED = {
    "NOT_ALLOWED": "DB에 같은 메뉴가 없어요. 웹 레시피 검색을 허용하지 않아 찾지 않았어요. 입력 아래 \"웹 레시피 검색 허용\"을 켜고 다시 분석하거나 다른 메뉴를 입력해 주세요.",
    "UNCERTAIN": "영상의 메뉴를 확실히 알아보지 못해 웹 검색은 하지 않았어요. 메뉴 이름을 텍스트로 입력해 주세요.",
}


def menu_names(identity):
    """The identified name, then the model's other Korean spellings of the same dish (at most 3, no duplicates)."""
    names = [identity.get("menu_name") or "", *(identity.get("other_names") or [])]
    return [n for n in dict.fromkeys(x.strip() for x in names) if n][:4]


def menu_request_found(out):
    """A DB menu or a verified web recipe was found, so no other spelling is searched."""
    out = out or {}
    return bool(((out.get("recognition") or {}).get("candidates")) or ((out.get("menu_source") or {}).get("status") == "FOUND"))


def web_search_need(result, allowed):
    """SEARCH when the identified video menu has no DB menu and the identity is certain; else why not (or None)."""
    identity = (result or {}).get("identity") or {}
    lookup = (result or {}).get("db_lookup") or {}
    if lookup.get("candidates") or lookup.get("status") == "UNAVAILABLE" or not identity.get("menu_name"):
        return None
    if identity.get("uncertain") is not False or not identity.get("media_observed") or not identity.get("cooking_observed"):
        return "UNCERTAIN"
    return "SEARCH" if allowed else "NOT_ALLOWED"


def render_task_video(ui, adapter, row):
    """Cooking only reads an existing result; never submits or reanalyzes a video."""
    plan = adapter.case["plan"]["plan"] if hasattr(adapter, "case") else None
    if plan is None:
        return
    task = next((t for t in plan["cooking_tasks"] if t["task_id"] == row["task_id"]), None)
    if not task:
        return
    recipe = next((r for r in plan["recipes"] if r.get("recipe_id") == task["recipe_id"]), {})
    rid = task["recipe_id"]
    version = recipe.get("version", recipe.get("recipe_version", 1))
    result = st.session_state.get("video_results", {}).get((rid, version))
    mock = adapter.case["context"]["data_origin"] == "TEST_FIXTURE" and st.session_state.get("cooking_mock_video", False)
    if mock:
        # Explicit UI test data, never cached or passed to a live plan / Agent engine.
        result = {"recipe_id": rid, "recipe_version": version,
                  "video": {"url": "https://www.youtube.com/watch?v=eIo2BaE6LxI", "title": "MOCK UI 재생 시험", "duration_sec": 745},
                  "step_map": []}
        ui.warning("MOCK 영상 매핑 · 10~20초는 UI 시험 값이며 이 작업의 실제 조리 장면이 아닙니다. API 호출 0회.")
    if not mock:
        # TASK 5 (12/18): the active task's scene from the same link rule as the plan's video timeline (source step,
        # current plan); no reanalysis. A failure never stops cooking.
        from playground.video_timeline import REASON_TEXT, play, task_row
        try:
            found = task_row(plan, row["task_id"])
        except Exception:  # noqa: BLE001 - a video problem never blocks cooking
            found = None
        if found and found["matched"]:
            ui.markdown(f"**이 단계 참고 영상** · {found['video_title'] or ''}")
            play(ui, found, key="cooking_video_link_" + row["task_id"])
        elif found and found["url"]:
            ui.caption(f"이 단계 영상 구간 없음({REASON_TEXT[found['reason']]}) · 조리는 계속할 수 있어요.")
            ui.link_button("전체 참고 영상 보기", found["url"])
        elif found and found["reason"] in {"ANALYZING", "ANALYSIS_FAILED"}:
            ui.caption(f"참고 영상 {REASON_TEXT[found['reason']]} · 영상 없이 조리를 계속할 수 있어요.")
        return
    source_ref = adapter.case["context"].get("task_source_refs", {}).get(row["task_id"], row["task_id"])
    prefix = rid + ":"
    source_id = source_ref[len(prefix):] if source_ref.startswith(prefix) else ""
    result["step_map"] = [{"recipe_step_id": source_id, "video_start_sec": 10, "video_end_sec": 20}]
    item = playback(result, source_id, recipe_id=rid, version=version, adapted=False)
    if item is None:
        return
    ui.caption("참고 영상 · 조리 시간/가전 설정/안전 판단의 근거로 사용하지 않습니다.")
    with ui.expander("이 단계 참고 영상"):
        ui.video(item["url"], start_time=item["start_sec"], end_time=item["end_sec"])
