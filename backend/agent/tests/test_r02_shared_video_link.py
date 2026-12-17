"""R02: a shared YouTube link never stays RUNNING without end, never fails without a named reason, and the
same link can be tried again after a failure. Offline: fake YouTube and Gemini, no network."""
import json
from threading import Event
from time import monotonic, sleep

import pytest

from agent.recognition.errors import RecognitionTemporaryError
from agent.reference_video.analysis import GeminiVideoProvider, identify_shared_video
from agent.reference_video.search import VideoCandidate, VideoError, canonical_video_url, video_id_from_url
from playground.video_adapter import DevelopmentVideoJobs, job_key, limited_db_lookup, shared_operation
from playground.video_messages import MESSAGES, shared_video_status, video_message, youtube_link, youtube_link_refusal

VID = 'abcdefghijk'


# ---- 1.1 link normalisation -------------------------------------------------------------------------------

LINK_FORMS = [
    f'https://www.youtube.com/watch?v={VID}',
    f'https://youtu.be/{VID}',
    f'https://youtube.com/shorts/{VID}',
    f'https://m.youtube.com/watch?v={VID}',
    f'https://www.youtube.com/live/{VID}',
    f'https://www.youtube.com/embed/{VID}',
    f'https://youtu.be/{VID}?si=AbCdEf',
    f'https://www.youtube.com/watch?v={VID}&t=42s',
    f'https://www.youtube.com/watch?v={VID}&list=PL0123&index=2',
    f'https://m.youtube.com/watch?feature=share&v={VID}',
    # Share text from the YouTube app: title, then the link.
    f'초간단 카레라이스 만들기 #shorts https://youtube.com/shorts/{VID}?si=x1',
    f'백종원의 요리비책\nhttps://youtu.be/{VID}',
    # No scheme, http.
    f'youtu.be/{VID}',
    f'www.youtube.com/watch?v={VID}',
    f'http://youtu.be/{VID}',
    f'http://m.youtube.com/watch?v={VID}',
]


@pytest.mark.parametrize('text', LINK_FORMS)
def test_every_share_form_gives_the_same_video_and_canonical_https_link(text):
    assert video_id_from_url(text) == VID and youtube_link(text)
    assert canonical_video_url(text) == 'https://www.youtube.com/watch?v=' + VID


@pytest.mark.parametrize('text,code', [
    (f'https://music.youtube.com/watch?v={VID}', 'VIDEO_MUSIC_LINK'),
    ('https://www.youtube.com/playlist?list=PL0123', 'VIDEO_PLAYLIST_LINK'),
    ('https://www.youtube.com/watch?list=PL0123', 'VIDEO_PLAYLIST_LINK'),
    ('https://www.youtube.com/@paikscuisine', 'VIDEO_CHANNEL_LINK'),
    ('https://youtube.com/channel/UC0123', 'VIDEO_CHANNEL_LINK'),
])
def test_music_playlist_and_channel_links_are_refused_with_their_own_words(text, code):
    with pytest.raises(VideoError) as err:
        video_id_from_url(text)
    assert err.value.code == code and youtube_link_refusal(text) == code and not youtube_link(text)
    assert code in MESSAGES and '링크' in video_message(code)


@pytest.mark.parametrize('text', [f'https://notyoutube.com/watch?v={VID}', f'https://youtube.com.evil.com/watch?v={VID}',
                                  f'https://evil.com/?u=https://youtu.be/{VID}', f'ftp://youtu.be/{VID}',
                                  f'https://user@youtube.com/watch?v={VID}', f'https://youtube.com:8443/watch?v={VID}',
                                  '카레라이스', ''])
def test_other_hosts_and_text_stay_invalid(text):
    with pytest.raises(VideoError):
        video_id_from_url(text)
    assert youtube_link_refusal(text) is None


# ---- fakes ------------------------------------------------------------------------------------------------

def item(*, privacy='public', duration='PT8M', title='카레라이스 만들기'):
    return {'id': VID, 'snippet': {'title': title, 'description': '', 'channelTitle': '채널', 'liveBroadcastContent': 'none'},
            'status': {'privacyStatus': privacy, 'embeddable': True, 'uploadStatus': 'processed'},
            'contentDetails': {'duration': duration}, 'statistics': {'viewCount': '10'}}


class YouTube:
    def __init__(self, items):
        self.items, self.counts = items, {'search_calls': 0, 'details_calls': 0}

    def details(self, ids, region='KR'):
        self.counts['details_calls'] += 1
        return self.items


class Gemini(GeminiVideoProvider):
    def __init__(self, answer):
        super().__init__(model='gemini-3.5-flash-lite', client=object())
        self.answer, self.calls, self.timeouts = answer, 0, []

    def _generate(self, body, timeout):
        self.calls += 1
        self.timeouts.append(timeout)
        return self.answer() if callable(self.answer) else self.answer


def identity(**changes):
    return json.dumps({'media_observed': True, 'cooking_observed': True, 'menu_name': '카레라이스',
                       'visual_evidence': '카레를 끓인다', 'audio_evidence': None, 'uncertain': False, **changes})


def db(request):
    return {'status': 'CANDIDATES', 'candidates': [{'recipe_id': 'MF-8-v1', 'menu_name': '카레라이스'}], 'statistics': {}}


def wait_end(jobs, key, limit=5):
    end = monotonic() + limit
    while monotonic() < end:
        snap = jobs.snapshot(key)
        if snap['status'] in {'DONE', 'FAILED'}:
            return snap
        sleep(0.01)
    raise AssertionError('job still ' + jobs.snapshot(key)['status'])


def run_shared(items, answer, *, jobs=None, recognize=db):
    jobs = jobs or DevelopmentVideoJobs()
    youtube, gemini = YouTube(items), Gemini(answer)
    key = job_key('shared', canonical_video_url(f'https://youtu.be/{VID}'), gemini.model)
    jobs.submit(key, shared_operation(f'https://www.youtube.com/watch?v={VID}', gemini.model, client=youtube,
                                      provider=gemini, recognize=recognize), shared=True)
    return jobs, key, wait_end(jobs, key), youtube, gemini


# ---- 1.3 link table: the shared-link job ------------------------------------------------------------------

def test_success_reaches_done_with_db_candidates():
    _, _, snap, youtube, gemini = run_shared([item()], identity())
    assert snap['status'] == 'DONE' and gemini.calls == 1 and youtube.counts['details_calls'] == 1
    assert snap['result']['db_lookup']['candidates'][0]['recipe_id'] == 'MF-8-v1'
    assert shared_video_status(snap, needs_choice=True) == ('choose', '사용할 레시피를 확인해 주세요')


@pytest.mark.parametrize('items,code,words', [
    ([item(privacy='private')], 'NOT_PUBLIC_EMBEDDABLE', '비공개'),
    ([], 'VIDEO_UNAVAILABLE', '비공개·삭제'),
    ([item(duration='PT41M')], 'DURATION', '40분'),
])
def test_private_deleted_and_too_long_videos_fail_at_once_without_gemini(items, code, words):
    _, _, snap, _, gemini = run_shared(items, identity())
    assert snap['status'] == 'FAILED' and snap['error'] == code and snap['failed_phase'] == 'VIDEO_METADATA'
    assert gemini.calls == 0
    kind, text = shared_video_status(snap)
    assert kind == 'failed' and words in text and code not in text


def test_not_a_cooking_video_says_so():
    _, _, snap, _, gemini = run_shared([item(title='뮤직비디오')], identity(cooking_observed=False, menu_name=''))
    assert snap['error'] == 'VIDEO_NOT_COOKING' and gemini.calls == 1
    assert '요리 영상이 아니에요' in shared_video_status(snap)[1]


def test_uncertain_menu_has_its_own_words():
    _, _, snap, _, _ = run_shared([item()], identity(uncertain=True))
    assert snap['error'] == 'VIDEO_IDENTITY_UNCONFIRMED' and '확실히 알아보지 못했어요' in shared_video_status(snap)[1]


def test_gemini_timeout_ends_failed_with_a_reason_and_no_paid_retry():
    def slow():
        raise RecognitionTemporaryError('PROVIDER_TIMEOUT')
    _, _, snap, _, gemini = run_shared([item()], slow)
    assert snap['status'] == 'FAILED' and snap['error'] == 'PROVIDER_TIMEOUT' and gemini.calls == 1
    assert snap['failed_phase'] == 'GEMINI_VIDEO_IDENTITY' and '응답이 늦어' in shared_video_status(snap)[1]


def test_an_unexpected_exception_keeps_its_type_not_an_unnamed_failure():
    def broken():
        raise KeyError('candidates')
    _, _, snap, _, _ = run_shared([item()], broken)
    assert snap['status'] == 'FAILED' and snap['error'].startswith('VIDEO_JOB_FAILED · ')
    assert '오류가 났어요' in shared_video_status(snap)[1]


def test_a_hanging_job_ends_failed_at_the_job_limit_and_the_same_link_starts_a_new_job():
    now = [0.0]
    jobs = DevelopmentVideoJobs(clock=lambda: now[0], timeout=480)
    release, entered, calls = Event(), Event(), []
    def hanging(update):
        calls.append(1); update('GEMINI_VIDEO_IDENTITY'); entered.set(); release.wait(5); return {'api_counts': {}}
    try:
        first = jobs.submit('k', hanging, shared=True)
        assert entered.wait(2)
        assert shared_video_status(jobs.snapshot('k'))[0] == 'running'
        now[0] = 480
        snap = jobs.snapshot('k')
        assert snap['status'] == 'FAILED' and snap['error'] == 'VIDEO_JOB_TIMEOUT' and snap['failed_phase'] == 'GEMINI_VIDEO_IDENTITY'
        second = jobs.submit('k', hanging, shared=True)
        assert second != first and wait_calls(calls, 2)
    finally:
        release.set()
    # The late result of the first job never lands on the new one's record.
    assert jobs.snapshot('k')['job_id'] == second


def wait_calls(calls, n):
    end = monotonic() + 2
    while len(calls) < n and monotonic() < end:
        sleep(0.01)
    return len(calls) == n


def test_same_link_after_failure_runs_again_and_after_success_never_calls_gemini_again():
    jobs = DevelopmentVideoJobs()
    answers = iter([RecognitionTemporaryError('PROVIDER_TEMPORARY'), identity()])
    def answer():
        value = next(answers)
        if isinstance(value, Exception):
            raise value
        return value
    gemini, youtube = Gemini(answer), YouTube([item()])
    op = lambda: shared_operation(f'https://www.youtube.com/watch?v={VID}', gemini.model, client=youtube, provider=gemini, recognize=db)
    first = jobs.submit('k', op(), shared=True)
    assert wait_end(jobs, 'k')['status'] == 'FAILED'
    second = jobs.submit('k', op(), shared=True)
    assert second != first and wait_end(jobs, 'k')['status'] == 'DONE' and gemini.calls == 2
    assert jobs.submit('k', op(), shared=True) == second and jobs.submit('k', op(), shared=True) == second
    sleep(0.05)
    assert gemini.calls == 2  # DONE is reused: no Gemini call on the same link again


def test_reference_video_jobs_never_make_a_shared_link_wait():
    jobs, blocked, release = DevelopmentVideoJobs(), [], Event()
    def reference(update):
        blocked.append(1); release.wait(5); return {'api_counts': {}}
    try:
        jobs.submit('recipe-1', reference)
        jobs.submit('recipe-2', reference)
        jobs.submit('recipe-3', reference)  # waits for one of the two reference slots
        assert wait_calls(blocked, 2)
        started = monotonic()
        snap_jobs, key, snap, _, gemini = run_shared([item()], identity(), jobs=jobs)
        assert snap['status'] == 'DONE' and monotonic() - started < 2 and gemini.calls == 1
        assert jobs.snapshot('recipe-3')['status'] == 'PENDING'
    finally:
        release.set()


def test_failed_reference_video_jobs_are_still_never_resubmitted_on_a_rerun():
    jobs = DevelopmentVideoJobs()
    def failing(update):
        raise VideoError('VIDEO_CANDIDATES_UNAVAILABLE')
    first = jobs.submit('recipe', failing)
    wait_end(jobs, 'recipe')
    assert jobs.submit('recipe', failing) == first


def test_a_stuck_db_lookup_has_its_own_limit():
    hang = Event()
    def stuck(request):
        hang.wait(5)
    try:
        started = monotonic()
        out = limited_db_lookup({'menu_name': '카레라이스', 'uncertain': False}, stuck, limit=0.2)
        assert monotonic() - started < 1 and out['status'] == 'UNAVAILABLE' and out['issues'] == ['DB_LOOKUP_TIMEOUT']
    finally:
        hang.set()
    def broken(request):
        raise ConnectionError('tunnel closed')
    assert limited_db_lookup({'menu_name': '카레라이스'}, broken)['issues'] == ['DB_LOOKUP_UNAVAILABLE', 'ConnectionError']


# ---- Gemini stage budget ----------------------------------------------------------------------------------

def video(duration):
    return VideoCandidate(video_id=VID, url='https://www.youtube.com/watch?v=' + VID, title='t', channel='c', description='',
                          view_count=1, duration_sec=duration, embeddable=True, menu_match=True, selection_reason='s',
                          fetched_at='2026-12-17T00:00:00+00:00', rank=1)


def test_schema_retry_only_runs_when_the_stage_budget_has_room():
    now = [0.0]
    def malformed():
        now[0] += 390  # a slow first answer that also failed the schema
        return '{"media_observed": true}'
    gemini = Gemini(malformed)
    with pytest.raises(VideoError) as err:
        identify_shared_video(video(1500), gemini, clock=lambda: now[0])
    assert err.value.code == 'VIDEO_DEADLINE' and gemini.calls == 1 and gemini.timeouts == [200]


def test_retry_timeout_is_cut_to_the_remaining_budget():
    now, answers = [0.0], iter(['{"media_observed": true}', identity()])
    def answer():
        now[0] += 300
        return next(answers)
    gemini = Gemini(answer)
    out = identify_shared_video(video(1500), gemini, clock=lambda: now[0])
    assert out['api_counts'] == {'gemini_calls': 2, 'schema_recoveries': 1} and gemini.timeouts == [200, 100]


def test_short_videos_keep_the_90_second_call_limit():
    gemini = Gemini(identity())
    identify_shared_video(video(600), gemini)
    assert gemini.timeouts == [90]


# ---- screen words -----------------------------------------------------------------------------------------

@pytest.mark.parametrize('phase,words', [('QUEUED', '영상 링크를 확인하고 있어요'), ('VIDEO_METADATA', '영상 정보를 불러오고 있어요'),
                                         ('GEMINI_VIDEO_IDENTITY', '영상에서 요리와 조리법을 확인하고 있어요 (37초)'),
                                         ('DB_MENU_CANDIDATES', '레시피를 정리하고 있어요')])
def test_running_shows_the_step_not_a_status_code(phase, words):
    kind, text = shared_video_status({'status': 'RUNNING', 'phase': phase, 'elapsed_sec': 37.4})
    assert kind == 'running' and words in text and 'RUNNING' not in text
    assert shared_video_status({'status': 'DONE', 'result': {}}) == ('done', '조리 계획을 만들 준비가 됐어요')


@pytest.mark.parametrize('code', ['INVALID_VIDEO_URL', 'VIDEO_MUSIC_LINK', 'VIDEO_PLAYLIST_LINK', 'VIDEO_CHANNEL_LINK',
                                  'VIDEO_UNAVAILABLE', 'NOT_PUBLIC_EMBEDDABLE', 'REGION_RESTRICTED', 'AGE_OR_LIVE_RESTRICTED',
                                  'DURATION', 'VIDEO_NOT_COOKING', 'VIDEO_IDENTITY_UNCONFIRMED', 'VIDEO_MODEL_NOT_CONFIGURED',
                                  'VIDEO_KEY_MISSING', 'YOUTUBE_NOT_CONFIGURED', 'PROVIDER_AUTHENTICATION', 'PROVIDER_QUOTA_EXHAUSTED',
                                  'YOUTUBE_QUOTA_EXHAUSTED', 'PROVIDER_RATE_LIMIT', 'PROVIDER_TIMEOUT', 'PROVIDER_TEMPORARY',
                                  'VIDEO_JOB_TIMEOUT', 'VIDEO_DEADLINE', 'VIDEO_SCHEMA_INVALID', 'PROVIDER_RESPONSE_INVALID',
                                  'YOUTUBE_NETWORK_OR_RESPONSE', 'YOUTUBE_HTTP_500', 'VIDEO_JOB_FAILED · KeyError'])
def test_every_failure_reason_has_user_words_without_the_code(code):
    text = video_message(code)
    assert code.split(' · ')[0] not in text and '영상 처리 오류' not in text


# ---- the Streamlit panel ----------------------------------------------------------------------------------

def panel_app():
    import streamlit as st
    import playground.video_panel as panel
    jobs = st.session_state.get('_jobs')
    panel.video_jobs = lambda: jobs
    panel.shared_operation = st.session_state['_operation']
    st.session_state.setdefault('recognition_input_token', 't1')
    panel.render_shared_video()


def test_panel_shows_reason_and_retry_for_a_failed_link_then_a_new_job_runs(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv('REFERENCE_VIDEO_MODEL', 'gemini-3.5-flash-lite')
    jobs, calls = DevelopmentVideoJobs(), []
    def operation(url, model):
        def run(update):
            calls.append(url)
            if len(calls) == 1:
                raise RecognitionTemporaryError('PROVIDER_TIMEOUT')
            return {'identity': {'menu_name': '카레라이스'}, 'db_lookup': {'candidates': []}, 'api_counts': {}}
        return run
    url = canonical_video_url(f'https://youtu.be/{VID}')
    key = job_key('shared', url, 'gemini-3.5-flash-lite')
    jobs.submit(key, operation(url, 'm'), shared=True)
    wait_end(jobs, key)
    app = AppTest.from_function(panel_app)
    app.session_state['_jobs'], app.session_state['_operation'] = jobs, operation
    app.session_state['video_shared_pending'] = {'key': key, 'url': url, 'input_token': 't1'}
    app.run(timeout=20)
    assert not app.exception
    shown = ' '.join(w.value for w in app.warning)
    assert '응답이 늦어' in shown and 'PROVIDER_TIMEOUT' not in shown and 'RUNNING' not in shown
    app.button(key='video_shared_retry_' + key[:12]).click().run(timeout=20)
    assert wait_end(jobs, key)['status'] == 'DONE' and len(calls) == 2
