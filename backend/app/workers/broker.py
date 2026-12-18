from app.core.config import BROKER
from app.repositories.db import Failure
from celery import Celery
from kombu.exceptions import OperationalError

queue = Celery("oneshotcook", broker=BROKER, include=["app.workers.jobs", "app.workers.step_images"])
queue.conf.update(
    task_default_queue="oneshotcook",
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={
        "visibility_timeout": 360,
        "socket_connect_timeout": 2,
        "socket_timeout": 3,
    },
)


def publish(owner, job_id, kind, attempt):
    try:
        queue.send_task(
            "oneshotcook.process",
            args=[owner, job_id, attempt],
            task_id=f"{job_id}-{attempt}",
            soft_time_limit=290 if kind in ("plan", "menu_plan", "video_link") else 45,
            time_limit=300 if kind in ("plan", "menu_plan", "video_link") else 55,
            retry=False,
        )
    except (OperationalError, OSError):
        raise Failure(
            503,
            "QUEUE_UNAVAILABLE",
            "작업 접수에 실패했어요. 같은 요청 키로 다시 시도해 주세요.",
        ) from None
