"""Plain Korean messages for YouTube link and reference-video error codes (STEP 5-C TASK 6). No Streamlit import."""
from agent.reference_video.search import VideoError, video_id_from_url

MESSAGES = {
    'VIDEO_MODEL_NOT_CONFIGURED': '영상 분석 모델이 설정되지 않았어요. backend/.env의 REFERENCE_VIDEO_MODEL 또는 실행 옵션 --video-model을 확인해 주세요.',
    'VIDEO_KEY_MISSING': '영상 분석 키(GEMINI_API_KEY)가 없어 영상을 볼 수 없어요.',
    'YOUTUBE_NOT_CONFIGURED': 'YouTube 키(YOUTUBE_API_KEY)가 없어 영상 정보를 가져올 수 없어요.',
    'INVALID_VIDEO_URL': 'YouTube 영상 링크가 아니에요. https://www.youtube.com/watch?v=… 또는 https://youtu.be/… 형식으로 넣어 주세요.',
    'VIDEO_UNSUPPORTED': 'YouTube 영상 링크가 아니에요. https://www.youtube.com/watch?v=… 또는 https://youtu.be/… 형식으로 넣어 주세요.',
    'VIDEO_UNAVAILABLE': '영상을 찾을 수 없거나 비공개·삭제된 영상이에요.',
    'DURATION': '40분이 넘는 영상은 분석하지 않아요(공유한 영상은 40분까지). 더 짧은 요리 영상 링크를 넣거나 메뉴 이름을 입력해 주세요.',
    'EXCLUDED_TOPIC': '요리 과정 영상이 아닌 것 같아요(먹방·리뷰 등). 조리 과정이 나오는 영상을 넣어 주세요.',
    'VIDEO_IDENTITY_UNCONFIRMED': '영상에서 어떤 요리인지 확실히 알아보지 못했어요. 요리 영상이 아니거나 화면만으로 메뉴를 알 수 없어요. 메뉴 이름을 직접 입력해 주세요.',
    'VIDEO_MEDIA_OR_MENU_UNCONFIRMED': '영상에서 어떤 요리인지 확인하지 못했어요. 메뉴명을 직접 입력해 주세요.',
    'VIDEO_JOB_TIMEOUT': '영상 분석이 시간 안에 끝나지 않았어요. 다시 시도하거나 메뉴명을 직접 입력해 주세요.',
    'VIDEO_DEADLINE': '영상 분석이 시간 안에 끝나지 않았어요. 다시 시도하거나 메뉴명을 직접 입력해 주세요.',
    # R02: every shared-link failure has words of its own; the code stays in the developer expander only.
    'VIDEO_MUSIC_LINK': 'YouTube Music 링크는 분석할 수 없어요. YouTube 앱에서 요리 영상의 "공유 → 링크 복사"로 받은 링크를 넣어 주세요.',
    'VIDEO_PLAYLIST_LINK': '재생목록 링크예요. 재생목록 안의 요리 영상 하나를 열어 그 영상의 링크를 넣어 주세요.',
    'VIDEO_CHANNEL_LINK': '채널 링크예요. 채널에서 요리 영상 하나를 열어 그 영상의 링크를 넣어 주세요.',
    'NOT_PUBLIC_EMBEDDABLE': '비공개이거나 외부 재생이 막힌 영상이라 볼 수 없어요. 공개된 다른 요리 영상 링크를 넣어 주세요.',
    'REGION_RESTRICTED': '한국에서 볼 수 없는 영상이에요. 다른 요리 영상 링크를 넣어 주세요.',
    'AGE_OR_LIVE_RESTRICTED': '연령 제한이 있거나 지금 생방송 중인 영상이라 볼 수 없어요. 다른 요리 영상 링크를 넣어 주세요.',
    'INVALID_METADATA': '영상 정보를 읽지 못했어요. 잠시 후 다시 시도해 주세요.',
    'VIDEO_NOT_COOKING': '요리 영상이 아니에요. 조리 과정이 나오는 영상 링크를 넣거나 메뉴 이름을 입력해 주세요.',
    'PROVIDER_AUTHENTICATION': '영상 분석 키(GEMINI_API_KEY)가 올바르지 않아요. 키를 확인해 주세요.',
    'PROVIDER_MODEL_INVALID': '영상 분석 모델 설정(REFERENCE_VIDEO_MODEL)이 올바르지 않아요.',
    'PROVIDER_QUOTA_EXHAUSTED': '영상 분석 사용량(할당량)을 모두 써서 지금은 분석할 수 없어요. 메뉴 이름으로 입력해 주세요.',
    'PROVIDER_RATE_LIMIT': '영상 분석 요청이 잠시 많아요. 1분쯤 뒤에 다시 시도해 주세요.',
    'YOUTUBE_QUOTA_EXHAUSTED': 'YouTube 조회 사용량(할당량)을 모두 써서 지금은 영상 정보를 가져올 수 없어요. 메뉴 이름으로 입력해 주세요.',
    'YOUTUBE_KEY_INVALID': 'YouTube 키(YOUTUBE_API_KEY)가 올바르지 않아요.',
    'YOUTUBE_API_DISABLED': 'YouTube 키에 YouTube Data API가 켜져 있지 않아요.',
    'YOUTUBE_KEY_RESTRICTION': 'YouTube 키의 사용 제한 때문에 영상 정보를 가져올 수 없어요.',
    'YOUTUBE_FORBIDDEN': 'YouTube가 영상 정보 조회를 거절했어요. 다른 링크로 시도해 주세요.',
    'YOUTUBE_NETWORK_OR_RESPONSE': 'YouTube에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 시도해 주세요.',
    'PROVIDER_TIMEOUT': '영상 분석 응답이 늦어 멈췄어요. 다시 시도하거나 메뉴 이름으로 입력해 주세요.',
    'PROVIDER_TEMPORARY': '영상 분석 서버가 잠시 응답하지 않아요. 다시 시도해 주세요.',
    'PROVIDER_RESPONSE_INVALID': '영상 분석 결과를 읽지 못했어요. 다시 시도해 주세요.',
    'VIDEO_SCHEMA_INVALID': '영상 분석 결과를 읽지 못했어요. 다시 시도해 주세요.',
    'VIDEO_SCHEMA_REJECTED': '영상 분석 요청 형식이 거절됐어요. 개발자 정보를 확인해 주세요.',
    'VIDEO_INPUT_REJECTED': '영상 분석 서비스가 이 영상을 읽지 못했어요. 다른 링크로 시도해 주세요.',
    'VIDEO_JOB_CAPACITY': '영상 분석 작업이 너무 많아요. 잠시 후 다시 시도해 주세요.',
    'VIDEO_JOB_FAILED': '영상 분석 중 오류가 났어요. 다시 시도하거나 메뉴 이름으로 입력해 주세요.',
}


def video_message(code):
    """User text for a video error code; unknown codes keep the code so nothing is hidden."""
    base = (code or '').split(' · ')[0]
    if base.startswith('YOUTUBE_HTTP_'):
        return 'YouTube 영상 정보를 가져오지 못했어요. 잠시 후 다시 시도해 주세요.'

    return MESSAGES.get(base, '영상 처리 오류 · ' + (code or '알 수 없음') + ' · 메뉴명을 직접 입력해도 계속할 수 있어요.')


REFUSED_LINKS = {'VIDEO_MUSIC_LINK', 'VIDEO_PLAYLIST_LINK', 'VIDEO_CHANNEL_LINK'}


def youtube_link_refusal(text):
    """R02: a YouTube Music, playlist or channel link gets its own refusal instead of a menu-name search."""
    try:
        video_id_from_url((text or '').strip())
    except VideoError as exc:
        return exc.code if exc.code in REFUSED_LINKS else None
    except ValueError:
        return None
    return None


def youtube_link(text):
    """True for a YouTube video link the shared-video path accepts."""
    try:
        video_id_from_url((text or '').strip())
        return True
    except (VideoError, ValueError):
        return False


# R02: the user sees the step the shared-link job is in, not a status code.
PHASE_TEXT = {
    'QUEUED': '영상 링크를 확인하고 있어요',
    'VIDEO_METADATA': '영상 정보를 불러오고 있어요',
    'GEMINI_VIDEO_IDENTITY': '영상에서 요리와 조리법을 확인하고 있어요',
    'DB_MENU_CANDIDATES': '레시피를 정리하고 있어요',
}
LONG_PHASE = 'GEMINI_VIDEO_IDENTITY'


def shared_video_status(snapshot, *, needs_choice=False):
    """(kind, text) for the shared-link job: kind is running / choose / done / failed."""
    status = (snapshot or {}).get('status')
    if status == 'FAILED' or status == 'UNAVAILABLE':
        return 'failed', video_message(snapshot.get('error'))
    if status == 'DONE':
        return ('choose', '사용할 레시피를 확인해 주세요') if needs_choice else ('done', '조리 계획을 만들 준비가 됐어요')
    phase = snapshot.get('phase') or 'QUEUED'
    text = PHASE_TEXT.get(phase, PHASE_TEXT['QUEUED'])
    if phase == LONG_PHASE:
        text += f" ({int(snapshot.get('elapsed_sec') or 0)}초) — 긴 영상은 몇 분 걸릴 수 있어요"
    return 'running', text
