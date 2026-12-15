"""Per-user state for the Playground. A user switch starts a fresh cooking flow.

User-scoped browser state (inputs, recognition results, plans, cooking state, the selected user's appliance
context) is removed when another test user is selected, so nothing carries over from the previous user. Shared
external-response caches (`st.cache_resource`, e.g. YouTube search) are user-independent and stay. Run records are
kept but tagged with the user and shown only for the selected user.
"""
from playground.test_users import USERS, user_context

USER_SCOPED_PREFIXES = ('recognition_', 'planning_', 'cooking_', 'phase3_', 'appliance_', 'flow_')
KEEP = {'agent_code_version', 'playground_user', 'agent_runs'}
EMPTY_TEXT_WIDGETS = ('recognition_text', 'recognition_excluded', 'recognition_required', 'recognition_allergens',
                      'recognition_style', 'flow_catalog_query', 'cooking_question_text')


def clear_user_state(state):
    """Remove every user-scoped key. Returns the removed keys (for tests and the developer view)."""
    removed = [key for key in list(state.keys())
               if key not in KEEP and str(key).startswith(USER_SCOPED_PREFIXES)]
    for key in removed:
        del state[key]
    # Hotfix v4 (PC E2E): a deleted text-input key left the old text visible in the browser while the Agent side read
    # '' (so '분석 실행' stayed disabled). Setting the empty value explicitly makes the browser show the reset too.
    for key in EMPTY_TEXT_WIDGETS:
        if key in removed:
            state[key] = ''
    return removed


def select_user(state, key):
    """Apply a test user. Switching from another user clears that user's flow."""
    if key not in USERS:
        raise ValueError('UNKNOWN_TEST_USER')
    current = state.get('playground_user')
    if current is not None and current['key'] == key:
        return False
    if current is not None:  # first selection of a browser session starts empty; nothing to clear
        clear_user_state(state)
    state['playground_user'] = user_context(key)
    return True


def current_user(state):
    return state.get('playground_user')


def current_user_id(state):
    user = current_user(state)
    return user['user_id'] if user else None
