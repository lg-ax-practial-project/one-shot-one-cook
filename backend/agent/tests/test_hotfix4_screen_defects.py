"""Hotfix v4 PC screen E2E defects: Shorts links, reset text inputs, simmering after '볶아 놓은', raw codes."""
from agent.planning.appliance.guidance import phases
from agent.tests.test_reference_video_search import titled
from playground.plan_view import reason_text
from playground.user_session import clear_user_state
from playground.video_adapter import shared_candidate


class Client:
    def __init__(self, item):
        self.item = item

    def details(self, ids):
        return [self.item]


def test_a_shared_shorts_link_is_analysed_but_search_still_skips_shorts():
    from agent.reference_video.search import SearchConfig, filter_candidate
    short = titled('김치볶음밥 1분 레시피', duration='PT45S')
    assert shared_candidate(Client(short), 'https://www.youtube.com/shorts/abcdefghijk')
    assert filter_candidate(short, '김치볶음밥', (), SearchConfig())[1] == 'DURATION'


def test_reset_clears_the_visible_text_input():
    state = {'recognition_text': '카레', 'recognition_result': {}, 'agent_runs': []}
    clear_user_state(state)
    assert state['recognition_text'] == '' and 'recognition_result' not in state and 'agent_runs' in state


def test_simmering_after_an_earlier_stir_fry_is_not_a_stir_fry_step():
    assert phases('볶아 놓은 쇠고기와 채소가 든 냄비에 물을 자작하게 부어 끓인다.')[0] == []
    assert phases('구워 둔 연어를 담는다.')[0] == []
    assert phases('냄비에 버터를 넣고 볶는다.')[0][0]['category_id'] == 'STIR_GRILL_PAN'


def test_task_reasons_are_words_not_codes():
    text = reason_text(['TOOL_MISSING', 'SOMETHING_NEW'])
    assert 'TOOL_MISSING' not in text and 'SOMETHING' not in text and '도구' in text


def test_agent_shared_link_path_also_accepts_shorts():
    from agent.recognition.video_link import youtube_video
    short = titled('김치볶음밥 1분 레시피', duration='PT55S')
    assert youtube_video(Client(short), 'https://www.youtube.com/shorts/abcdefghijk')


def test_mock_device_end_button_only_until_the_device_reports_an_end():
    from playground.cooking_panel import show_device_end
    applied = {'approval': 'approved', 'settings_status': 'applied', 'device_status': None}
    assert show_device_end({'appliance': applied})
    assert not show_device_end({'appliance': {**applied, 'device_status': 'finished'}})
    assert not show_device_end({'appliance': {**applied, 'settings_status': 'requested'}})
    assert not show_device_end({'appliance': {**applied, 'approval': 'rejected'}})
    assert not show_device_end({'appliance': None})
