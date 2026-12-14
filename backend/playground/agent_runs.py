"""Run records for the Agent test screen: timing, call counts, secret-free JSON and the code SHA.

Nothing here calls a model. Every record is made right after one real Agent call that the user
started with a button, so a screen refresh only re-renders what is already in session state.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import time

NOT_MEASURED = 'NOT_MEASURED'
BACKEND = Path(__file__).resolve().parents[1]
COUNTERS = ['vision_calls', 'llm_calls', 'embedding_calls', 'search_calls', 'extract_calls', 'recipe_calls', 'evidence_calls']
SECRET_KEY = re.compile(r'(^|_)(api_?key|secret|password|passwd|authorization|dsn|database_url|access_token|auth_token|bearer)$', re.I)
SECRET_VALUE = re.compile(r'(sk-[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{20,}|postgres(?:ql)?://\S+|Bearer\s+\S+)')


def redact(value):
    """Copy of value with credential-like keys and values replaced. Token counts stay."""
    if isinstance(value, dict):
        return {k: '***' if isinstance(k, str) and SECRET_KEY.search(k) else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return SECRET_VALUE.sub('***', value)
    return value


def error_code(exc):
    """Short, secret-free description: Agent error codes as they are, other errors by type only."""
    code = getattr(exc, 'code', None)
    if isinstance(code, str):
        message = getattr(exc, 'message', '')
        return code + (f' · {message}' if isinstance(message, str) and message else '')
    return type(exc).__name__


def usage(stats):
    """Call counts and tokens from an Agent statistics/api_usage block; missing values are NOT_MEASURED."""
    stats = stats or {}
    row = {key: stats.get(key, NOT_MEASURED) for key in COUNTERS}
    complete = stats.get('token_usage_complete')
    for key in ['input_tokens', 'output_tokens']:
        row[key] = stats[key] if key in stats and complete is not False else NOT_MEASURED
    row['model'] = stats.get('model') or NOT_MEASURED
    row['agent_elapsed_sec'] = stats.get('elapsed_sec', NOT_MEASURED)
    row['cache_events'] = sum(1 for e in stats.get('events', []) if 'cache' in str(e.get('status', '')))
    return row


def timed(fn):
    started = time.perf_counter()
    try:
        return fn(), round(time.perf_counter() - started, 3), None
    except Exception as exc:  # noqa: BLE001 - recorded and shown, never hidden
        return None, round(time.perf_counter() - started, 3), exc


def record(state, stage, request, output, elapsed, *, stats=None, error=None, note=None, origin='LIVE'):
    """Keep one run (LIVE, or REPLAY for recorded model answers) in this browser session and, if configured, a redacted copy on disk."""
    user = state.get('playground_user') or {}
    entry = {'stage': stage, 'origin': origin, 'user_id': user.get('user_id'), 'called_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
             'elapsed_sec': elapsed, 'error': error, 'note': note, 'usage': usage(stats),
             'request': redact(request), 'output': redact(output)}
    state.setdefault('agent_runs', []).append(entry)
    folder = os.getenv('PLAYGROUND_RUN_DIR')
    if folder:
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f') + '-' + re.sub(r'\W+', '-', stage) + '.json'
        (path / name).write_text(json.dumps({**entry, 'code': code_version()}, ensure_ascii=False, indent=1, default=str),
                                 encoding='utf-8')
    return entry


def code_version():
    def git(*args):
        try:
            return subprocess.run(['git', *args], cwd=BACKEND, capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ''
    sha = git('rev-parse', 'HEAD') or NOT_MEASURED
    dirty = bool(git('status', '--porcelain', '--', 'agent', 'app', 'playground'))
    return {'sha': sha, 'branch': git('rev-parse', '--abbrev-ref', 'HEAD') or NOT_MEASURED, 'uncommitted_changes': dirty}


def render_runs(st, state, code, *, stages=None):
    user = (state.get('playground_user') or {}).get('user_id')
    runs = [r for r in state.get('agent_runs', []) if (stages is None or r['stage'] in stages)
            and r.get('user_id') == user]
    st.write(f"코드 SHA `{code['sha'][:12]}` · 브랜치 `{code['branch']}`" + (' · 커밋 안 된 변경 있음' if code['uncommitted_changes'] else ''))
    if not runs:
        st.caption('아직 실제 호출이 없습니다.')
        return
    st.caption('선택한 테스트 사용자의 실행 기록만 표시합니다. LIVE = 이 세션에서 버튼으로 실제 호출한 결과, REPLAY = 저장된 모델 응답 재생. 화면 갱신은 저장된 결과를 다시 그릴 뿐 재호출하지 않습니다. '
               'Agent 내부 캐시 적중은 cache_events로 표시합니다.')
    st.dataframe([{'단계': r['stage'], '출처': r['origin'], '호출 시각(UTC)': r['called_at'], '응답 시간(초)': r['elapsed_sec'],
                   '오류': r['error'] or '', **{k: str(v) for k, v in r['usage'].items()}} for r in runs], hide_index=True)
    for i, run in enumerate(reversed(runs)):
        with st.expander(f"{run['stage']} · {run['called_at']} 입력·출력 JSON"):
            if run['note']:
                st.caption(run['note'])
            st.json({'request': run['request'], 'output': run['output']}, expanded=False)
