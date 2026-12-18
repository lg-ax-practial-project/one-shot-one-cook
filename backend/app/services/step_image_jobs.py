"""Step pictures for an Agent cooking session (P0 TASK 3): every step shows a picture, and steps without an existing
one get a generated picture in the background.

- `annotate` (inside the plan transaction): every task gets its existing picture or a step guide drawing. Steps that
  can have a generated picture get `image_key` (recipe + step content + prompt version + model) and
  `image_status=pending`, unless the same picture was already made for any session (then it is used at once).
- `kick` (after commit): queues one batch on the dedicated `step_images` Celery queue (its own worker, so Agent
  jobs never wait behind a picture).
- `run_batch` (image worker): picks the next keys by priority (the step the user is looking at, then the active
  steps, then the next ones in plan order), claims each key server-wide so the same picture is never made twice,
  generates and reviews it, keeps it in shared records (bytes included) and the data volume, and swaps it into the
  tasks whose content still has that key. Then it queues the next batch.
Limits: 2 pictures at a time, 2 attempts per key, SESSION_LIMIT per session and DAILY_LIMIT image calls per day.
A picture problem never fails planning or cooking: the step keeps its guide drawing. Pictures are examples only and
are never used to judge the user's food.
"""
import base64
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from app.core import config
from app.repositories.db import find, put, read, transaction, write_session
from app.repositories.shared_cache import OWNER

log = logging.getLogger(__name__)
KIND = "step_image"
BUDGET_KIND = "step_image_budget"
QUEUE = "step_images"
TASK_NAME = "oneshotcook.step_images"
URL_DIR = "step-images/generated/"
BATCH = 2
MAX_ATTEMPTS = 2
SESSION_LIMIT = 16
DAILY_LIMIT = 120
LEASE_SEC = 300


def storage_dir():
    return Path(config.DATA) / "step-images" / "generated"


def image_url(key):
    return URL_DIR + key + ".jpg"


def annotate(db, session):
    """Give every task a picture now; mark steps that will get a generated one. Never raises."""
    from agent.step_images.fallback import complete_step_images
    from agent.step_images.generation import cache_key, spec_for

    plan = ((session.get("planning_result") or {}).get("plan")) or {}
    try:
        pictures = complete_step_images(plan)
    except Exception as exc:  # noqa: BLE001
        log.warning("Step pictures unavailable error=%s", type(exc).__name__)
        return
    by_id = {t.get("task_id"): t for t in plan.get("cooking_tasks") or []}
    specs = {}
    for task in session.get("tasks") or []:
        picture = pictures.get(task["task_id"])
        if not picture:
            continue
        task.update(image_url=picture["image_url"], image_alt=picture["image_alt"],
                    image_status="existing" if picture["image_source"] != "fallback" else "fallback")
        task.pop("image_key", None)
        if not picture.get("needs_generation"):
            continue
        try:
            planned = by_id[task["task_id"]]
            key = cache_key(planned, plan)
            stored = find(db, KIND, OWNER, key)
            if isinstance(stored, dict) and stored.get("status") == "ready":
                task.update(image_url=image_url(key), image_alt=stored.get("alt") or task["image_alt"],
                            image_status="generated", image_key=key)
                continue
            if isinstance(stored, dict) and stored.get("status") == "failed" and stored.get("attempts", 0) >= MAX_ATTEMPTS:
                continue  # this step's picture failed before: keep the guide drawing
            task.update(image_status="pending", image_key=key)
            specs[key] = spec_for(planned, plan)
        except Exception as exc:  # noqa: BLE001
            log.warning("Step picture key skipped task=%s error=%s", task.get("task_id"), type(exc).__name__)
    session["_step_image_specs"] = specs


def pending(session):
    return [t for t in session.get("tasks") or [] if t.get("image_status") == "pending" and t.get("image_key")]


def kick(owner, session_id, *, countdown=0):
    """Queue the next batch for this session on the image queue. Never raises."""
    try:
        from app.workers.broker import queue
        queue.send_task(TASK_NAME, args=[owner, session_id], queue=QUEUE, countdown=countdown,
                        soft_time_limit=240, time_limit=280, retry=False)
        return True
    except Exception as exc:  # noqa: BLE001 - pictures never block cooking
        log.warning("Step picture batch not queued error=%s", type(exc).__name__)
        return False


def priority(session):
    """Pending keys in order: the step the user looks at, active steps, then the rest in plan order."""
    tasks = session.get("tasks") or []
    focus = session.get("image_focus")
    order = {t["task_id"]: i for i, t in enumerate(tasks)}
    active = {t["task_id"] for t in tasks if t.get("state") == "active"}
    current = {a.get("task_id") for a in ((session.get("cooking") or {}).get("current_actions") or [])
               if isinstance(a, dict)}
    first_open = next((i for i, t in enumerate(tasks) if t.get("state") != "done"), 0)

    def rank(task):
        if task["task_id"] == focus:
            return (0, 0)
        if task["task_id"] in active or task["task_id"] in current:
            return (1, order[task["task_id"]])
        position = order[task["task_id"]]
        return (2, position) if position >= first_open else (3, position)

    keys = []
    for task in sorted(pending(session), key=rank):
        if task["image_key"] not in keys:
            keys.append(task["image_key"])
    return keys


def _today():
    return datetime.now(UTC).strftime("%Y-%m-%d")


def claim(key):
    """'ready' | 'claimed' | 'busy' | 'failed' | 'budget'. One claim per key server-wide (lease)."""
    with transaction(owner=OWNER) as db:
        stored = find(db, KIND, OWNER, key) or {}
        status = stored.get("status")
        if status == "ready":
            return "ready", stored
        if status == "generating" and stored.get("lease_until", 0) > time.time():
            return "busy", stored
        if stored.get("attempts", 0) >= MAX_ATTEMPTS:
            return "failed", stored
        budget = find(db, BUDGET_KIND, OWNER, _today()) or {"calls": 0}
        if budget["calls"] >= DAILY_LIMIT:
            return "budget", stored
        budget["calls"] += 1
        put(db, BUDGET_KIND, OWNER, _today(), budget)
        stored.update(status="generating", lease_until=time.time() + LEASE_SEC, attempts=stored.get("attempts", 0) + 1)
        put(db, KIND, OWNER, key, stored)
        return "claimed", stored


def make(key, spec, *, client=None):
    """Generate and review one picture. Returns the stored record (status ready or failed)."""
    from agent.step_images import generation

    started = time.monotonic()
    record = {"key": key, "model": generation.IMAGE_MODEL, "review_model": generation.REVIEW_MODEL,
              "prompt_version": generation.PROMPT_VERSION}
    try:
        api = client or generation.client()
        data = generation.generate(api, generation.IMAGE_MODEL, spec)
        generated = time.monotonic()
        verdict = generation.review(api, generation.REVIEW_MODEL, spec, data) or {"verdict": "FAIL", "notes": "검수 불가"}
        record.update(generate_sec=round(generated - started, 1), review_sec=round(time.monotonic() - generated, 1),
                      review=verdict)
        if verdict.get("verdict") == "PASS":
            folder = storage_dir()
            folder.mkdir(parents=True, exist_ok=True)
            (folder / (key + ".jpg")).write_bytes(data)
            record.update(status="ready", alt=f"{spec.get('action_ko', '조리 단계')} 예시 (AI 생성 그림)",
                          bytes_b64=base64.b64encode(data).decode(), size=len(data))
        else:
            record.update(status="failed", error="REVIEW_FAILED")
    except Exception as exc:  # noqa: BLE001 - a picture problem never reaches cooking
        record.update(status="failed", error=type(exc).__name__, generate_sec=round(time.monotonic() - started, 1))
    with transaction(owner=OWNER) as db:
        stored = find(db, KIND, OWNER, key) or {}
        record["attempts"] = stored.get("attempts", 1)
        record["updated_at"] = time.time()
        put(db, KIND, OWNER, key, record)
    log.info("Step picture key=%s status=%s generate_sec=%s review_sec=%s error=%s", key[:12], record["status"],
             record.get("generate_sec"), record.get("review_sec"), record.get("error"))
    return record


def _apply(owner, session_id, outcomes):
    """Swap finished pictures into the tasks that still carry the same key (a changed step never gets it)."""
    with transaction(owner=owner) as db:
        session = read(db, "session", owner, session_id)
        changed = False
        for task in session.get("tasks") or []:
            outcome = outcomes.get(task.get("image_key"))
            if not outcome or task.get("image_status") != "pending":
                continue
            status, record = outcome
            if status == "ready":
                task.update(image_url=image_url(task["image_key"]), image_status="generated",
                            image_alt=record.get("alt") or task.get("image_alt"))
                changed = True
            elif status in {"failed", "budget", "limit"} and (status != "failed" or record.get("attempts", 0) >= MAX_ATTEMPTS):
                task["image_status"] = "fallback"  # keeps its guide drawing
                changed = True
        if changed:
            write_session(db, owner, session, bump=False)
        return session


def run_batch(owner, session_id, *, client=None):
    """One batch of at most BATCH pictures for a session, then the next batch is queued. Returns a summary."""
    with transaction(False, owner=owner) as db:
        session = read(db, "session", owner, session_id)
    if session.get("state") not in {"ready", "cooking"}:
        return {"status": "SESSION_CLOSED"}
    keys = priority(session)
    if not keys:
        return {"status": "DONE"}
    specs = session.get("_step_image_specs") or {}
    made = int(session.get("_step_image_made") or 0)
    outcomes, todo, busy = {}, [], False
    for key in keys:
        if len(todo) >= BATCH:
            break
        if made + len(todo) >= SESSION_LIMIT:
            outcomes[key] = ("limit", {})
            continue
        status, stored = claim(key)
        if status == "claimed":
            todo.append(key)
        elif status == "busy":
            busy = True
        else:
            outcomes[key] = (status, stored)
    if todo:
        with ThreadPoolExecutor(max_workers=BATCH) as pool:
            for key, record in zip(todo, pool.map(lambda k: make(k, specs.get(k) or {}, client=client), todo)):
                outcomes[key] = (record["status"], record)
        with transaction(owner=owner) as db:
            current = read(db, "session", owner, session_id)
            current["_step_image_made"] = int(current.get("_step_image_made") or 0) + len(todo)
            write_session(db, owner, current, bump=False)
    session = _apply(owner, session_id, outcomes)
    more = bool(priority(session))
    if more:
        kick(owner, session_id, countdown=5 if busy and not todo else 0)
    return {"status": "MORE" if more else "DONE", "made": todo, "outcomes": {k: v[0] for k, v in outcomes.items()}}


def focus(db, owner, session, task_id):
    """The user is looking at this step (parallel cooking): its picture comes next. No plan version change."""
    if task_id in {t["task_id"] for t in session.get("tasks") or []}:
        session["image_focus"] = task_id
        write_session(db, owner, session, bump=False)
    return {"pending": len(pending(session))}


def stored_bytes(key):
    """JPEG bytes of a finished picture: the data volume first, else the shared record (restores the file)."""
    if not key or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        return None
    path = storage_dir() / (key + ".jpg")
    if path.is_file():
        return path.read_bytes()
    with transaction(False, owner=OWNER) as db:
        stored = find(db, KIND, OWNER, key) or {}
    if stored.get("status") != "ready" or not stored.get("bytes_b64"):
        return None
    data = base64.b64decode(stored["bytes_b64"])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:
        pass
    return data
