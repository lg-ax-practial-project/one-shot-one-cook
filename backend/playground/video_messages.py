"""Plain Korean messages for YouTube link and reference-video error codes (STEP 5-C TASK 6). No Streamlit import."""
from agent.reference_video.search import VideoError, video_id_from_url

MESSAGES = {
    'VIDEO_MODEL_NOT_CONFIGURED': '영상 분석 모델이 설정되지 않았어요. backend/.env의 REFERENCE_VIDEO_MODEL 또는 실행 옵션 --video-model을 확인해 주세요.',
    'VIDEO_KEY_MISSING': '영상 분석 키(GEMINI_API_KEY)가 없어 영상을 볼 수 없어요.',
    'YOUTUBE_NOT_CONFIGURED': 'YouTube 키(YOUTUBE_API_KEY)가 없어 영상 정보를 가져올 수 없어요.',
    'INVALID_VIDEO_URL': 'YouTube 영상 링크가 아니에요. https://www.youtube.com/watch?v=… 또는 https://youtu.be/… 형식으로 넣어 주세요.',
    'VIDEO_UNSUPPORTED': 'YouTube 영상 링크가 아니에요. https://www.youtube.com/watch?v=… 또는 https://youtu.be/… 형식으로 넣어 주세요.',
    'VIDEO_UNAVAILABLE': '영상을 찾을 수 없거나 비공개·삭제된 영상이에요.',
    'DURATION': '영상 길이가 허용 범위를 벗어났어요. 공유한 영상은 40분까지 분석하고, 자동으로 찾는 참고 영상은 1~20분 영상만 씁니다.',
    'EXCLUDED_TOPIC': '요리 과정 영상이 아닌 것 같아요(먹방·리뷰 등). 조리 과정이 나오는 영상을 넣어 주세요.',
    'VIDEO_IDENTITY_UNCONFIRMED': '영상에서 어떤 요리인지 확인하지 못했어요. 요리 영상이 아니거나 화면만으로 메뉴를 알 수 없어요. 메뉴명을 직접 입력해 주세요.',
    'VIDEO_MEDIA_OR_MENU_UNCONFIRMED': '영상에서 어떤 요리인지 확인하지 못했어요. 메뉴명을 직접 입력해 주세요.',
    'VIDEO_JOB_TIMEOUT': '영상 분석이 시간 안에 끝나지 않았어요. 다시 시도하거나 메뉴명을 직접 입력해 주세요.',
    'VIDEO_DEADLINE': '영상 분석이 시간 안에 끝나지 않았어요. 다시 시도하거나 메뉴명을 직접 입력해 주세요.',
}


def video_message(code):
    """User text for a video error code; unknown codes keep the code so nothing is hidden."""
    base = (code or '').split(' · ')[0]
    return MESSAGES.get(base, '영상 처리 오류 · ' + (code or '알 수 없음') + ' · 메뉴명을 직접 입력해도 계속할 수 있어요.')


def youtube_link(text):
    """True for a YouTube video link the shared-video path accepts."""
    try:
        video_id_from_url((text or '').strip())
        return True
    except (VideoError, ValueError):
        return False
