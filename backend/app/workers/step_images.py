"""Image worker task (P0 TASK 3-B). Runs only on the `step_images` queue (its own worker), so Planning, photo checks
and video jobs never wait behind a picture."""
from app.services import step_image_jobs
from app.workers.broker import queue


@queue.task(name=step_image_jobs.TASK_NAME, ignore_result=True, acks_late=False)
def run_step_images(owner, session_id):
    try:
        return step_image_jobs.run_batch(owner, session_id)
    except Exception as exc:  # noqa: BLE001 - a picture problem never reaches cooking
        step_image_jobs.log.warning("Step picture batch failed session=%s error=%s", session_id[-6:], type(exc).__name__)
        return {"status": "FAILED"}
