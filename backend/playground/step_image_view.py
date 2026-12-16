"""Example picture on a cooking step card (step-images/v1). Display only.

The picture comes from a fixed lookup on the current plan (agent.step_images), so a new plan after a menu change
or a replan shows its own pictures and nothing of the old one. Any failure (no picture, missing file, bad catalog)
leaves the card with its text only; it never stops cooking.
"""
from agent.step_images import local_file, step_images

CAPTION = '참고용 예시 그림 · {alt} · 실제 내 요리 상태나 익은 정도를 뜻하지 않아요.'


def picture_for(plan, task_id):
    try:
        picture = step_images(plan).get(task_id)
        path = local_file(picture['image_url']) if picture else None
        return (picture, path) if path else (None, None)
    except Exception:
        return None, None


def render_step_image(st, plan, task_id, width=360):
    picture, path = picture_for(plan, task_id)
    if not picture:
        return False
    try:
        st.image(str(path), caption=CAPTION.format(alt=picture['image_alt']), width=width)
        return True
    except Exception:
        return False
