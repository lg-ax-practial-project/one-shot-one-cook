"""P0 TASK 3: every step shows a picture; missing ones are generated in the background (fake OpenAI, no API call)."""
import base64
import io
import json
from types import SimpleNamespace

import pytest

from app.repositories.db import read, transaction
from app.services import step_image_jobs
from tests.test_agent_cooking import generated, planned_session  # noqa: F401  (fixture reuse)
from tests.test_contract import api, post  # noqa: F401  (fixture reuse)


def jpeg():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (1536, 1024), (200, 150, 100)).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


class FakeOpenAI:
    def __init__(self, verdicts=("PASS",)):
        self.verdicts, self.generated, self.reviewed = list(verdicts), 0, 0
        self.images = SimpleNamespace(generate=self._generate)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._review))

    def _generate(self, **kwargs):
        self.generated += 1
        assert "No text" in kwargs["prompt"]
        return SimpleNamespace(data=[SimpleNamespace(b64_json=jpeg())])

    def _review(self, **kwargs):
        self.reviewed += 1
        verdict = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        content = {"ingredients_match": True, "action_match": True, "tools_match": True, "state_match": True,
                   "unsafe": False, "extra_items": [], "text_or_logo": False, "cartoon": False, "verdict": verdict,
                   "notes": "확인"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(content)))])


def stored(session_id):
    with transaction(False, owner="user_demo_01") as db:
        return read(db, "session", "user_demo_01", session_id)


def drain(session_id, client, rounds=20):
    for _ in range(rounds):
        if step_image_jobs.run_batch("user_demo_01", session_id, client=client)["status"] != "MORE":
            return


@pytest.fixture
def planned(api, monkeypatch, generated, picture_queue):
    path = planned_session(api, monkeypatch, generated)
    return path, path.rsplit("/", 1)[1]


def test_every_step_has_a_picture_right_after_planning(api, planned, picture_queue):
    path, session_id = planned
    tasks = api.get(path).json()["tasks"]
    assert tasks and all(t["image_url"] and t["image_url"].startswith("step-images/") for t in tasks)
    assert {t["image_status"] for t in tasks} <= {"existing", "pending", "fallback"}
    pending = [t for t in tasks if t["image_status"] == "pending"]
    assert pending and all(t["image_url"].startswith("step-images/fallback/") and t["image_key"] for t in pending)
    assert picture_queue == [("user_demo_01", session_id)]  # one batch queued after the plan was stored
    for task in tasks:  # every picture URL is served
        response = api.get("/v1/" + task["image_url"])
        assert response.status_code == 200 and response.headers["content-type"].startswith("image/")


def test_generated_pictures_replace_guide_drawings_and_are_served(api, planned):
    path, session_id = planned
    client = FakeOpenAI()
    drain(session_id, client)
    tasks = api.get(path).json()["tasks"]
    assert not [t for t in tasks if t["image_status"] == "pending"]
    made = [t for t in tasks if t["image_status"] == "generated"]
    assert made and all(t["image_url"] == f"step-images/generated/{t['image_key']}.jpg" for t in made)
    keys = {t["image_key"] for t in made}
    assert client.generated == len(keys) == client.reviewed  # one call per distinct step content
    response = api.get("/v1/" + made[0]["image_url"])
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"


def test_same_step_in_another_session_reuses_the_picture_without_a_call(api, monkeypatch, generated, planned):
    path, session_id = planned
    drain(session_id, FakeOpenAI())
    from app.repositories.db import write_session
    with transaction(owner="user_demo_01") as db:  # the first cook is over
        first = read(db, "session", "user_demo_01", session_id)
        first["state"] = "cancelled"
        write_session(db, "user_demo_01", first, bump=False)
    second = planned_session(api, monkeypatch, generated)
    tasks = api.get(second).json()["tasks"]
    assert not [t for t in tasks if t["image_status"] == "pending"]
    assert [t for t in tasks if t["image_status"] == "generated"]


def test_failed_review_keeps_the_guide_drawing_and_cooking_goes_on(api, planned):
    path, session_id = planned
    client = FakeOpenAI(verdicts=("FAIL",))
    drain(session_id, client)
    tasks = api.get(path).json()["tasks"]
    assert all(t["image_status"] in {"existing", "fallback"} for t in tasks)
    assert all(t["image_url"] for t in tasks)
    keys = {t["image_key"] for t in tasks if t.get("image_key")}
    assert client.generated == step_image_jobs.MAX_ATTEMPTS * len(keys)  # retried once per step, then stopped
    session = api.get(path).json()
    started = post(api, path + "/start", {"plan_version": session["plan_version"]})
    assert started.status_code == 200 and started.json()["state"] == "cooking"


def test_focus_and_active_steps_come_first(api, planned):
    path, session_id = planned
    session = stored(session_id)
    pending = [t for t in session["tasks"] if t.get("image_status") == "pending"]
    last = pending[-1]
    with transaction(owner="user_demo_01") as db:
        step_image_jobs.focus(db, "user_demo_01", read(db, "session", "user_demo_01", session_id), last["task_id"])
    assert step_image_jobs.priority(stored(session_id))[0] == last["image_key"]
    response = post(api, path + "/step-images/focus", {"task_id": pending[0]["task_id"]})
    assert response.status_code == 200
    assert step_image_jobs.priority(stored(session_id))[0] == pending[0]["image_key"]


def test_changed_step_never_gets_the_old_picture(api, planned):
    from app.repositories.db import write_session

    path, session_id = planned
    with transaction(owner="user_demo_01") as db:
        session = read(db, "session", "user_demo_01", session_id)
        target = next(t for t in session["tasks"] if t.get("image_status") == "pending")
        old_key = target["image_key"]
        target["image_key"] = "f" * 64  # the step was replanned: another content key
        write_session(db, "user_demo_01", session, bump=False)
    step_image_jobs._apply("user_demo_01", session_id, {old_key: ("ready", {"alt": "x"})})
    after = next(t for t in stored(session_id)["tasks"] if t["task_id"] == target["task_id"])
    assert after["image_status"] == "pending" and not after["image_url"].startswith("step-images/generated/")


def test_daily_limit_stops_generation(api, planned, monkeypatch):
    path, session_id = planned
    monkeypatch.setattr(step_image_jobs, "DAILY_LIMIT", 0)
    client = FakeOpenAI()
    drain(session_id, client)
    assert client.generated == 0
    assert all(t["image_status"] in {"existing", "fallback"} for t in api.get(path).json()["tasks"])


def test_key_is_claimed_once_while_another_worker_makes_it(api, planned):
    path, session_id = planned
    key = step_image_jobs.priority(stored(session_id))[0]
    assert step_image_jobs.claim(key)[0] == "claimed"
    assert step_image_jobs.claim(key)[0] == "busy"


def test_picture_survives_a_lost_data_volume(api, planned, tmp_path, monkeypatch):
    path, session_id = planned
    drain(session_id, FakeOpenAI())
    made = next(t for t in api.get(path).json()["tasks"] if t["image_status"] == "generated")
    (step_image_jobs.storage_dir() / (made["image_key"] + ".jpg")).unlink()
    assert api.get("/v1/" + made["image_url"]).status_code == 200  # restored from the shared record


def test_unknown_or_unsafe_generated_names_are_not_served(api):
    assert api.get("/v1/step-images/generated/abc.jpg").status_code == 404
    assert api.get("/v1/step-images/generated/" + "../" * 3 + "x.jpg").status_code == 404
