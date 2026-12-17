"""Preparation help on the Cooking test screen (display only; never changes the cooking state).

Help text comes only from `oneshot.preparation_help` rows with status 'published', read through the Backend
repository (`app.repositories.preparation_help.find`, one query per request, no cache). A missing table row,
a draft-only row or a DB failure leaves the screen with its normal cooking guidance.
The picture is the existing step-image example of the same cut (#256), shown with its review status.
"""
from agent.cooking.prep_terms import detect
from agent.step_images import local_file
from agent.step_images.match import URL_PREFIX, catalog

SOURCE_LABELS = {'dictionary': '검수된 손질 도움말', 'recipe': '현재 레시피·조리 상태', 'llm': 'AI 답변 (현재 단계 기준)',
                 'safety': '안전 안내'}


def fetch_help(ids):
    """(published rows in the asked order, problem text or None). Never raises; drafts are never read."""
    ids = list(dict.fromkeys(i for i in ids if i))
    if not ids:
        return [], None
    try:
        from app.repositories import preparation_help as repository
        rows = repository.find(ids, include_draft=False)
    except Exception:
        return [], '도움말 DB를 지금 읽을 수 없어요. 조리는 그대로 계속할 수 있어요.'
    return [dict(rows[i]) for i in ids if i in rows and rows[i].get('status') == 'published'], None


def example_picture(help_id):
    """(path, caption) of the step-image example for this cut, or (None, None)."""
    try:
        asset = next((a for a in catalog() if a.get('asset_id') == 'common-' + help_id.replace('_', '-')
                      and a.get('usable')), None)
        path = local_file(URL_PREFIX + asset['file']) if asset else None
    except Exception:
        return None, None
    if not path:
        return None, None
    review = '사람 검수 완료' if asset.get('human_review') == 'APPROVED' else '사람 검수 전'
    return path, f"참고용 예시 그림 · {asset.get('alt', '')} · {review}"


def render_help_item(st, item, width=300):
    st.markdown(f"**{item.get('title', '')}**")
    if item.get('description'):
        st.write(item['description'])
    for n, step in enumerate(item.get('steps') or [], 1):
        st.write(f'{n}. {step}')
    for tip in item.get('tips') or []:
        st.caption('원샷 TIP! ' + (tip.get('text') if isinstance(tip, dict) else str(tip)))
    path, caption = example_picture(item.get('help_id', ''))
    if path:
        try:
            st.image(str(path), caption=caption, width=width)
        except Exception:
            pass


def render_task_help(st, plan, task_id, instruction):
    """'손질 도움말' button of one step: help for the cuts this step names (one DB read per press)."""
    ids = [hit['help_id'] for hit in detect(instruction)]
    if not ids:
        return
    key = 'cooking_help_' + task_id
    if st.button('손질 도움말', key=key + '_button'):
        items, problem = fetch_help(ids)
        st.session_state[key] = {'plan': id(plan), 'items': items, 'problem': problem}
    saved = st.session_state.get(key)
    if not saved or saved.get('plan') != id(plan):
        return
    with st.container(border=True):
        if saved['problem']:
            st.warning(saved['problem'])
        elif not saved['items']:
            st.info('이 손질법은 아직 검수·게시된 도움말이 없어요. 단계 안내를 따라 주세요.')
        for item in saved['items']:
            render_help_item(st, item)
