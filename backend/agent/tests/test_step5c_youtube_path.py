"""STEP 5-C TASK 6: YouTube links reach the video path, never the menu-name web search; errors read as Korean."""
import pytest

from agent.reference_video.search import VideoError, video_id_from_url
from agent.tests.test_recognition_step5c_text_routing import ask
from playground.video_messages import video_message, youtube_link

VID = 'abcdefghijk'


@pytest.mark.parametrize('url', [f'https://youtube.com/shorts/{VID}?si=x', f'https://www.youtube.com/live/{VID}',
                                 f'https://m.youtube.com/watch?v={VID}&t=3', f'https://www.youtube.com/embed/{VID}',
                                 f'https://youtu.be/{VID}?si=share'])
def test_share_link_forms_give_the_video_id(url):
    assert video_id_from_url(url) == VID and youtube_link(url)


@pytest.mark.parametrize('url', [f'http://youtube.com/shorts/{VID}', f'https://evil.com/shorts/{VID}',
                                 'https://youtube.com/shorts/bad', f'https://youtube.com/channel/{VID}',
                                 f'https://youtube.com/shorts/{VID}/extra', '카레라이스', ''])
def test_other_text_is_not_a_video_link(url):
    with pytest.raises((VideoError, ValueError)):
        video_id_from_url(url)
    assert not youtube_link(url)


@pytest.mark.parametrize('text', [f'https://youtu.be/{VID}', 'https://www.10000recipe.com/recipe/1', 'www.example.com/curry'])
def test_a_link_typed_as_text_never_triggers_the_web_recipe_search(text):
    out = ask(text)
    assert out['web_search']['triggered'] is False and out['menu_source'] is None
    assert out['decision'] == 'NO_FALLBACK'


def test_messages_are_korean_and_unknown_codes_stay_visible():
    assert 'REFERENCE_VIDEO_MODEL' in video_message('VIDEO_MODEL_NOT_CONFIGURED')
    assert '요리 영상이 아니' in video_message('VIDEO_IDENTITY_UNCONFIRMED')
    assert 'YouTube 영상 링크가 아니에요' in video_message('INVALID_VIDEO_URL')
    assert 'SOMETHING_NEW' in video_message('SOMETHING_NEW')
