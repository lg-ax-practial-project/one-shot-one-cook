"""Hotfix v4 T1: which settings the Playground's real paths need, checked without printing any secret value.

A missing optional setting never blocks the other paths (text, photo, planning replay); each row says which
feature it affects and how to fix it. Model IDs are not secrets and are shown; keys and URLs never are."""
import re

MODEL_ID = re.compile(r'^[a-z0-9][a-z0-9.\-]*$')
VISION_DEFAULT = 'gpt-4.1-mini'  # code default (agent/recognition/vision.py), kept by the 12/16 decision U3

# (name, kind, affected feature, team value or None, required for that feature)
SETTINGS = [
    ('OPENAI_API_KEY', 'secret', 'Planning 자동 생성 · 사진 인식 · 조리 사진 확인 · 조리 대화', None),
    ('PLANNING_LLM_MODEL', 'model', 'Planning 자동 생성(실제 모델)', 'gpt-6.1-terra'),
    ('RECOGNITION_VISION_MODEL', 'model', '재료·음식 사진 인식', None),
    ('COOKING_VISION_MODEL', 'model', '조리 사진 확인', None),
    ('REFERENCE_VIDEO_MODEL', 'model', 'YouTube 링크 요리 분석', 'gemini-3.5-flash-lite'),
    ('GEMINI_API_KEY', 'secret', 'YouTube 링크 요리 분석', None),
    ('YOUTUBE_API_KEY', 'secret', 'YouTube 영상 정보 확인 · 참고 영상 검색', None),
    ('TAVILY_API_KEY', 'secret', 'DB에 없는 메뉴의 웹 레시피 검색', None),
    ('DATABASE_URL', 'secret', '레시피 카탈로그(DB) 조회', None),
]
DB_PARTS = ('DB_HOST', 'DB_NAME', 'DB_USER', 'DB_PASSWORD')
DEFAULTS = {'RECOGNITION_VISION_MODEL': VISION_DEFAULT, 'COOKING_VISION_MODEL': 'RECOGNITION_VISION_MODEL 값 또는 ' + VISION_DEFAULT}


def report(env):
    """One row per setting: name, status (SET / DEFAULT / MISSING / INVALID_FORMAT), shown value (models only),
    affected feature and what to do. Never contains a key, password or URL."""
    rows = []
    for name, kind, feature, team in SETTINGS:
        value = (env.get(name) or '').strip()
        row = {'name': name, 'feature': feature, 'value': None, 'status': 'SET', 'fix': ''}
        if not value and name == 'DATABASE_URL' and all((env.get(k) or '').strip() for k in DB_PARTS):
            # v3 TASK 0: Playground builds DATABASE_URL from DB_* (+ DB_SSLMODE) for every catalog path.
            mode = (env.get('DB_SSLMODE') or '').strip()
            row.update(status='SET', fix='DATABASE_URL이 비어 있어 DB_HOST·DB_PORT·DB_NAME·DB_USER·DB_PASSWORD로 모든 DB 경로가 연결합니다. '
                       + (f'SSL 모드 {mode}.' if mode else 'DB_SSLMODE가 없어 SSL 모드는 드라이버 기본값(prefer)입니다.'))
        elif not value:
            if name in DEFAULTS:
                row.update(status='DEFAULT', value=DEFAULTS[name], fix='비워 두면 코드 기본값을 씁니다.')
            else:
                row.update(status='MISSING',
                           fix=f'backend/.env에 {name}=' + (team if team else '<값>') + ' 를 넣고 Playground를 다시 실행하세요. '
                               '이 기능만 쓸 수 없고 다른 경로는 그대로 동작합니다.')
        elif kind == 'model':
            row['value'] = value
            if not MODEL_ID.match(value):
                normalized = '-'.join(value.lower().split())
                row.update(status='INVALID_FORMAT',
                           fix=f'모델 ID 형식(소문자·하이픈, 예: {team or VISION_DEFAULT})이어야 합니다. '
                               f'launch.py는 실행할 때만 {normalized!r}로 바꿔 씁니다. .env 값을 고쳐 두세요.')
            elif team and value != team:
                row['fix'] = f'팀 실행 가이드 값은 {team}입니다. 다른 값을 쓰는 이유가 없으면 맞춰 주세요.'
        rows.append(row)
    return rows


def lines(rows):
    out = ['환경 점검 (비밀값은 표시하지 않습니다)']
    for r in rows:
        shown = f" = {r['value']}" if r['value'] else ''
        out.append(f"- {r['name']}: {r['status']}{shown} · 영향: {r['feature']}" + (f" · {r['fix']}" if r['fix'] else ''))
    return out
