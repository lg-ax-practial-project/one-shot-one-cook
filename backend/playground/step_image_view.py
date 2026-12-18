"""Picture on a cooking step card, the same rules as the app (P0 TASK 3). Display only.

Every step shows a picture: its existing example picture, else a picture generated and checked for this very step,
else the step guide drawing (agent.step_images.fallback). A missing picture is generated in the background (at most
2 at a time, 2 attempts per step, one file per step content key under backend/.local/step_images_generated), and the
card swaps it in by itself. Any failure keeps the guide drawing; it never stops cooking. Pictures are examples only.
"""
import os
import threading
from pathlib import Path

from agent.step_images import local_file
from agent.step_images.fallback import complete_step_images

CAPTION = '참고용 예시 그림 · {alt} · 실제 내 요리 상태나 익은 정도를 뜻하지 않아요.'
GUIDE_CAPTION = '단계 안내 그림 · {alt}'
PENDING_CAPTION = '단계 안내 그림 · 예시 사진을 준비하고 있어요'
GENERATED_CAPTION = 'AI 생성 예시 그림 · {alt} · 실제 음식 상태 판단에 쓰지 않아요.'
GEN_DIR = Path(__file__).resolve().parents[1] / '.local' / 'step_images_generated'
_LOCK = threading.Lock()
_SLOTS = threading.Semaphore(2)
_JOBS = {}  # key -> {'status': 'pending'|'failed', 'attempts': int}


def _make(key, spec):
    from agent.step_images import generation
    with _SLOTS:
        for _ in range(2):
            try:
                api = generation.client()
                data = generation.generate(api, generation.IMAGE_MODEL, spec)
                verdict = generation.review(api, generation.REVIEW_MODEL, spec, data) or {}
                if verdict.get('verdict') == 'PASS':
                    GEN_DIR.mkdir(parents=True, exist_ok=True)
                    (GEN_DIR / (key + '.jpg')).write_bytes(data)
                    with _LOCK:
                        _JOBS.pop(key, None)
                    return
            except Exception:  # noqa: BLE001 - keep the guide drawing
                pass
    with _LOCK:
        _JOBS[key] = {'status': 'failed'}


def _start(key, spec):
    if not os.getenv('OPENAI_API_KEY'):
        return 'failed'
    with _LOCK:
        job = _JOBS.get(key)
        if job:
            return job['status']
        _JOBS[key] = {'status': 'pending'}
    threading.Thread(target=_make, args=(key, spec), daemon=True).start()
    return 'pending'


def picture_for(plan, task_id):
    """(picture, path, status) with status existing | generated | pending | fallback; (None, None, None) on failure."""
    try:
        picture = complete_step_images(plan).get(task_id)
        if not picture:
            return None, None, None
        path = local_file(picture['image_url'])
        if not picture.get('needs_generation'):
            return picture, path, 'existing' if picture['image_source'] != 'fallback' else 'fallback'
        from agent.step_images.generation import cache_key, spec_for
        task = next(t for t in plan.get('cooking_tasks') or [] if t.get('task_id') == task_id)
        key = cache_key(task, plan)
        made = GEN_DIR / (key + '.jpg')
        if made.is_file():
            return {**picture, 'image_alt': spec_for(task, plan)['action_ko'] + ' 예시'}, made, 'generated'
        status = _start(key, spec_for(task, plan))
        return picture, path, 'pending' if status == 'pending' else 'fallback'
    except Exception:  # noqa: BLE001
        return None, None, None


def _show(st, picture, path, status, width):
    caption = (PENDING_CAPTION if status == 'pending' else GENERATED_CAPTION.format(alt=picture['image_alt'])
               if status == 'generated' else GUIDE_CAPTION.format(alt=picture['image_alt']) if status == 'fallback'
               else CAPTION.format(alt=picture['image_alt']))
    if str(path).endswith('.svg'):
        st.image(Path(path).read_text(encoding='utf-8'), caption=caption, width=width)
    else:
        st.image(str(path), caption=caption, width=width)


def render_step_image(st, plan, task_id, width=360):
    picture, path, status = picture_for(plan, task_id)
    if not picture or not path:
        return False
    try:
        if status != 'pending' or not hasattr(st, 'fragment'):
            _show(st, picture, path, status, width)
            return True

        @st.fragment(run_every=4)
        def waiting():  # swaps in the generated picture by itself
            current, current_path, current_status = picture_for(plan, task_id)
            _show(st, current or picture, current_path or path, current_status or status, width)
        waiting()
        return True
    except Exception:  # noqa: BLE001
        return False
