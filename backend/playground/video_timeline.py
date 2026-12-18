"""TASK 4/5 (12/18): per-task reference-video segments in the Playground.

Reads only results already in the session (the Gemini analysis of a searched reference video, or the step times
the shared-video recipe extraction returned) and links them to the current plan's tasks with the same Agent code
the Backend uses (`agent.planning.video_link`): a task is linked through its source recipe step, never by its
display number, and a link whose task or plan changed is refused. Nothing here calls a model or a video API.
"""
import copy

REASON_TEXT = {
    'NO_VIDEO': '영상 없음',
    'ANALYZING': '영상 분석 중',
    'NO_SCENE': '해당 조리 장면 없음',
    'ANALYSIS_FAILED': '영상 분석 실패',
    'TASK_UNMATCHED': 'Task 매칭 실패',
    'STALE': '현재 계획과 불일치',
}
SOURCE_TEXT = {'shared': '공유 영상', 'search': '자동 검색 참고 영상'}
SESSION = 'playground'


def mmss(seconds):
    if seconds is None:
        return '-'
    seconds = int(seconds)
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


def originals(plan):
    """The plan's original recipes with a step_key on every step (same rule as the Backend video_links service)."""
    recipes = copy.deepcopy(plan.get('recipes') or [])
    for recipe in recipes:
        for index, step in enumerate(recipe.get('steps') or [], start=1):
            if isinstance(step, dict) and not step.get('step_key'):
                step['step_key'] = f"step-{step.get('seq') or index}"
    return recipes


def _version(raw):
    return raw.get('version', raw.get('recipe_version', 1))


def analysis_for(raw, results):
    """(analysis, source kind) for one recipe. A shared-video recipe uses its own extracted step times."""
    from agent.planning.video_link import analysis_from_video_recipe
    shared = analysis_from_video_recipe(raw)
    if shared:
        return shared, 'shared'
    result = (results or {}).get((raw['recipe_id'], _version(raw)))
    if result and result.get('step_map') and result.get('recipe_fingerprint'):
        return result, 'search'
    return None, None


def task_video_rows(plan, results=None, statuses=None, titles=None):
    """One row per cooking task, in plan order: number, title, video, source, start/end, matched, reason, url."""
    from agent.planning.video_link import link_request, link_result, start_job
    raws = originals(plan)
    request = link_request(plan, raws)
    job = start_job(request, SESSION, 1)
    current = {'plan_version': 1, 'plan_fingerprint': request['plan_fingerprint'],
               'tasks': {k: v['task_version'] for k, v in request['tasks'].items()},
               'recipes': {k: v['recipe_fingerprint'] for k, v in request['recipes'].items()}}
    by_recipe = {}
    for raw in raws:
        analysis, kind = analysis_for(raw, results)
        status = (statuses or {}).get((raw['recipe_id'], _version(raw)))
        outcome = link_result(job, analysis, current) if analysis else None
        by_recipe[raw['recipe_id']] = {'analysis': analysis, 'kind': kind, 'status': status, 'outcome': outcome,
                                       'links': {l['task_id']: l for l in (outcome or {}).get('links', [])}}
    rows = []
    for number, task in enumerate(plan.get('cooking_tasks') or [], 1):
        info = by_recipe.get(task['recipe_id']) or {}
        analysis, link = info.get('analysis'), (info.get('links') or {}).get(task['task_id'])
        video = (analysis or {}).get('video') or {}
        matched = bool(link and link.get('start_sec') is not None)
        if matched:
            reason = None
        elif analysis is None:
            reason = {'RUNNING': 'ANALYZING', 'PENDING': 'ANALYZING', 'FAILED': 'ANALYSIS_FAILED'}.get(info.get('status'), 'NO_VIDEO')
        elif (info.get('outcome') or {}).get('status') in {'STALE_PLAN', 'STALE_RECIPE'}:
            reason = 'STALE'
        elif (info.get('outcome') or {}).get('status') == 'FAILED':
            reason = 'ANALYSIS_FAILED'
        elif task['task_id'] not in request['tasks']:
            reason = 'TASK_UNMATCHED'  # a code-added step (tools, safety check) has no source step to match
        else:
            reason = 'NO_SCENE'
        rows.append({'number': number, 'task_id': task['task_id'],
                     'title': (titles or {}).get(task['task_id']) or task.get('title') or task['instruction'][:30],
                     'video_title': video.get('title'), 'source': SOURCE_TEXT.get(info.get('kind')),
                     'url': video.get('url'), 'start_sec': link['start_sec'] if matched else None,
                     'end_sec': link['end_sec'] if matched else None, 'matched': matched,
                     'match_status': (link or {}).get('match_status'), 'reason': reason,
                     'evidence': (link or {}).get('evidence')})
    return rows


def table(rows):
    """User table (no JSON): step, title, video, source, start, end, matched or the reason it is not."""
    return [{'단계': r['number'], '조리 단계': r['title'], '참고 영상': r['video_title'] or '-', '영상 출처': r['source'] or '-',
             '시작': mmss(r['start_sec']), '종료': mmss(r['end_sec']),
             '매칭': '매칭됨' if r['matched'] else REASON_TEXT[r['reason']]} for r in rows]


def play(ui, row, *, key):
    """The project's existing player (st.video): starts at the scene and stops at its end (YouTube embed end=)."""
    ui.video(row['url'], start_time=int(row['start_sec']), end_time=int(row['end_sec']))
    ui.caption(f"{mmss(row['start_sec'])}~{mmss(row['end_sec'])} 구간 · 자동 재생이 막히면 영상의 재생 버튼을 눌러 주세요. "
               '참고 영상은 조리 시간·가전 설정·안전 판단의 근거가 아닙니다.')
    ui.link_button('YouTube에서 이 구간 열기', f"{row['url']}&t={int(row['start_sec'])}s" if '?' in row['url']
                   else f"{row['url']}?t={int(row['start_sec'])}", key=key)


def render_planning_timeline(st, plan, titles=None):
    """TASK 4: the whole plan's task-by-task video table with a play button per matched row."""
    results = st.session_state.get('video_results', {})
    statuses = st.session_state.get('video_statuses', {})
    rows = task_video_rows(plan, results, statuses, titles)
    st.markdown('**참고 영상 타임라인**')
    if not any(r['source'] for r in rows) and not statuses:
        st.caption('이 계획에 연결된 참고 영상이 없어요. 영상 없이도 조리를 진행할 수 있어요.')
    st.dataframe(table(rows), hide_index=True)
    matched = [r for r in rows if r['matched']]
    st.caption(f"영상 구간이 있는 단계 {len(matched)}/{len(rows)}개 · 구간은 원본 레시피 단계 기준으로 연결했어요.")
    for row in matched:
        if st.button(f"{row['number']}단계 구간 재생 ({mmss(row['start_sec'])}~{mmss(row['end_sec'])})",
                     key='video_timeline_play_' + row['task_id']):
            st.session_state['video_timeline_selected'] = row['task_id']
    selected = next((r for r in matched if r['task_id'] == st.session_state.get('video_timeline_selected')), None)
    if selected:
        st.markdown(f"**{selected['number']}. {selected['title']}**")
        play(st, selected, key='video_timeline_link_' + selected['task_id'])
    return rows


def task_row(plan, task_id):
    """TASK 5: the active task's row, read from the session's existing results (no new analysis)."""
    import streamlit as st
    rows = task_video_rows(plan, st.session_state.get('video_results', {}), st.session_state.get('video_statuses', {}))
    return next((r for r in rows if r['task_id'] == task_id), None)
