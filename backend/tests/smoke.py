"""End-to-end check against the running API and a separate Redis/Celery worker."""

import io
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
from PIL import Image

PLAN = {
    "recipe_ids": ["rcp_curry_v1", "rcp_karaage_v1"],
    "servings": 2,
    "preferences": {},
    "appliance_ids": ["app_ind_01", "app_oven_01"],
}

CONSENT = {
    "version": "v1",
    "items": {"privacy": True, "history_storage": True, "test_photo_storage": False},
}


def main(path=None):
    token = os.environ["DEMO_TOKEN_01"]
    with httpx.Client(
        base_url=os.getenv("SMOKE_URL", "http://localhost:8080"),
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    ) as client:

        def post(url, *, key=None, **kwargs):
            response = client.post(
                url, headers={"Idempotency-Key": key or str(uuid4())}, **kwargs
            )
            if not response.is_success:
                raise RuntimeError(f"{response.status_code} {response.text}")
            return response.json()

        def get(url):
            r = client.get(url)
            r.raise_for_status()
            return r.json()

        def poll(job_id):
            seen = None
            for _ in range(120):
                job = get("/v1/jobs/" + job_id)
                if seen != job["status"]:
                    seen = job["status"]
                    print(job_id, seen, flush=True)
                if seen in {"completed", "waiting_input"}:
                    return job
                if seen == "failed":
                    raise RuntimeError(job["error"])
                time.sleep(1)
            raise RuntimeError("Worker did not finish in time")

        if path:
            data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
        else:
            buffer = io.BytesIO()
            Image.new("RGB", (96, 72), "gray").save(buffer, "JPEG")
            data = buffer.getvalue()
        with Image.open(io.BytesIO(data)) as image:
            mime = Image.MIME[image.format]
        print("실제 Redis·Celery / AI 고정 응답", flush=True)
        post("/v1/me/consents", json=CONSENT)
        current = get("/v1/me")["active_session_id"]
        if current:
            raise SystemExit(
                f"진행 중인 세션 {current}이 있어. 완료 또는 취소 후 테스트해 줘."
            )
        k = str(uuid4())
        admission = post("/v1/sessions", json=PLAN, key=k)
        assert admission == post("/v1/sessions", json=PLAN, key=k)
        url = "/v1/sessions/" + admission["session_id"]
        poll(admission["job_id"])
        s = get(url)
        other = client.get(
            url, headers={"Authorization": "Bearer " + os.environ["DEMO_TOKEN_02"]}
        )
        assert other.status_code == 404
        s = post(url + "/start", json={"plan_version": s["plan_version"]})
        task = s["tasks"][0]["task_id"]

        def upload(name, parent=None):
            form = {"plan_version": str(s["plan_version"]), "task_id": task}
            if parent:
                form["retake_of_job_id"] = parent
            return post(url + "/photos", data=form, files={"photo": (name, data, mime)})

        photo = upload("blur_sample")
        j = poll(photo["job_id"])
        print("사진 결과", j["result"]["next_action"], flush=True)
        assert j["result"]["next_action"] == "RETAKE"
        s = get(url)
        j = poll(upload("ask_sample", j["job_id"])["job_id"])
        assert j["status"] == "waiting_input"
        s = get(url)
        post(
            url + "/events",
            json={
                "plan_version": s["plan_version"],
                "event_id": str(uuid4()),
                "type": "answer_submitted",
                "task_id": task,
                "job_id": j["job_id"],
                "question_id": j["result"]["question"]["question_id"],
                "answer": "yes",
            },
        )
        assert poll(j["job_id"])["result"]["next_action"] == "MEASURE"
        s = get(url)
        for task in list(s["tasks"]):
            s = post(
                url + "/events",
                json={
                    "plan_version": s["plan_version"],
                    "type": "task_completed",
                    "task_id": task["task_id"],
                    "confirm_unmet": False,
                    "event_id": str(uuid4()),
                },
            )
        s = post(url + "/finish", json={"plan_version": s["plan_version"]})
        saved = post(url + "/save", json={"plan_version": s["plan_version"]})
        assert (
            get("/v1/sessions?state=saved")["items"][0]["session_id"]
            == saved["session_id"]
        )
        print(
            "PASS · 사진 업로드 → 재촬영 → 추가 질문·답변 → 조리 완료 → 이력 조회",
            flush=True,
        )


if __name__ == "__main__":
    main(*sys.argv[1:])
