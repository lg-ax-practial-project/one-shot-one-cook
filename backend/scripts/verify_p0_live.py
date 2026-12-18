"""P0 live check against a deployed API, through the same calls the app makes.

Standard library only, so it runs on any machine with Python 3.10+:

    python verify_p0_live.py https://<host> --menus 카레 가라아게 --new-menu <menu> --web <menu> ...

For each menu: text recognition -> detailed plan -> server-selected reference video (requested,
then the session is started while the analysis runs, which used to end in STALE_PLAN) -> the same
request again (must pick the same video, from the stored analysis) -> step pictures until none is
pending, with the focus call on a later step. Every picture URL is fetched. Web search menus go
through /v1/menu-plans with allow_external. Prints one JSON report; nothing here is a demo shortcut.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter

CONSENT = {"version": "v1", "items": {"privacy": True, "history_storage": True, "test_photo_storage": False}}


class Api:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.token = None
        self.calls = Counter()

    def call(self, method, path, body=None, key=True, raw=False):
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if method == "POST" and key:
            headers["Idempotency-Key"] = str(uuid.uuid4())
        self.calls[method + " " + path.split("?")[0]] += 1
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                payload = r.read()
                return r.status, (payload if raw else json.loads(payload or b"null")), dict(r.headers)
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            try:
                return e.code, json.loads(text), dict(e.headers)
            except ValueError:
                return e.code, text, dict(e.headers)

    def ok(self, method, path, body=None):
        status, data, _ = self.call(method, path, body)
        if status >= 300:
            raise RuntimeError(f"{method} {path} -> {status} {data}")
        return data

    def poll(self, job_id, limit):
        start = time.time()
        while time.time() - start < limit:
            job = self.ok("GET", "/v1/jobs/" + job_id)
            if job["status"] in {"completed", "waiting_input", "failed"}:
                return job, round(time.time() - start, 1)
            time.sleep(2)
        return {"status": "timeout"}, round(time.time() - start, 1)


def image_summary(api, session):
    tasks = session.get("tasks") or []
    statuses = Counter(t.get("image_status") or "none" for t in tasks)
    urls = sorted({t["image_url"] for t in tasks if t.get("image_url")})
    broken = []
    for url in urls:
        status, body, headers = api.call("GET", url if url.startswith("/") else "/v1/" + url, raw=True, key=False)
        if status != 200 or not body:
            broken.append([url, status])
    return {
        "steps": len(tasks),
        "with_image": sum(1 for t in tasks if t.get("image_url")),
        "status": dict(statuses),
        "unique_urls": len(urls),
        "broken_urls": broken,
    }


def timeline(session):
    tasks = session.get("tasks") or []
    linked = [t for t in tasks if t.get("video_start_sec") is not None]
    return {
        "steps": len(tasks),
        "linked_steps": len(linked),
        "videos": sorted({t.get("video_url") for t in linked}),
        "scenes": [[t["task_id"], t.get("label"), t["video_start_sec"], t.get("video_end_sec")] for t in linked],
        "unlinked_with_image": sum(1 for t in tasks if t.get("video_start_sec") is None and t.get("image_url")),
    }


def cleanup(api):
    me = api.ok("GET", "/v1/me")
    sid = me.get("active_session_id")
    if sid:
        s = api.ok("GET", "/v1/sessions/" + sid)
        api.call("POST", f"/v1/sessions/{sid}/cancel", {"plan_version": s["plan_version"], "reason": "user_stop"})
    return me


def cook(api, menu, image_wait):
    out = {"menu": menu}
    rec = api.ok("POST", "/v1/recognitions/text", {"text": menu})
    out["recognition"] = {k: rec.get(k) for k in ("status", "decision", "menu", "decision_reason")}
    if not rec["items"]:
        out["error"] = "no catalog recipe"
        return out
    item = rec["items"][0]
    rid = item["recipe_id"]
    out["recipe"] = {"recipe_id": rid, "title": item.get("title")}
    me = cleanup(api)
    body = {"recipe_ids": [rid], "servings": 2, "guide_mode": "detailed", "auto_generate": True,
            "preferences": {rid: {"spicy": "normal", "salt": "normal"}}, "appliance_ids": me.get("appliance_ids") or []}
    status, created, _ = api.call("POST", "/v1/sessions", body)
    if status != 202:
        body.pop("preferences")
        created = api.ok("POST", "/v1/sessions", body)
    sid = created["session_id"]
    url = "/v1/sessions/" + sid
    job, planning_s = api.poll(created["job_id"], 420)
    out["planning"] = {"status": job["status"], "seconds": planning_s, "error": job.get("error")}
    s = api.ok("GET", url)
    out["planning"]["state"] = s["state"]
    plan_done = time.time()
    out["images_at_plan"] = image_summary(api, s)
    if s["state"] != "ready":
        return out

    # 1) Video selection, with the session started while the analysis runs.
    v = api.ok("POST", url + "/video-links", {"recipe_id": rid})
    started = api.call("POST", url + "/start", {"plan_version": s["plan_version"]})
    job, video_s = api.poll(v["job_id"], 900)
    out["video_first"] = {"result": job.get("result"), "status": job["status"], "seconds": video_s,
                          "started_during_analysis": started[0]}
    s = api.ok("GET", url)
    out["timeline_first"] = timeline(s)

    # 2) Same request again: must keep the same video and come from the stored analysis.
    v = api.ok("POST", url + "/video-links", {"recipe_id": rid})
    job, video_s = api.poll(v["job_id"], 900)
    out["video_repeat"] = {"result": job.get("result"), "status": job["status"], "seconds": video_s}
    s = api.ok("GET", url)
    out["timeline_repeat"] = timeline(s)

    # 3) Step pictures: focus a later step (parallel task switch) and wait until none is pending.
    tasks = s.get("tasks") or []
    if len(tasks) > 2:
        status, focus, _ = api.call("POST", url + "/step-images/focus", {"task_id": tasks[-1]["task_id"]})
        out["focus"] = {"http": status, "result": focus}
    seen, first_generated, order = {}, None, []
    deadline = time.time() + image_wait
    while time.time() < deadline:
        s = api.ok("GET", url)
        for t in s.get("tasks") or []:
            if t.get("image_status") == "generated" and t["task_id"] not in seen:
                seen[t["task_id"]] = round(time.time() - plan_done, 1)
                order.append(t["task_id"])
                first_generated = first_generated or seen[t["task_id"]]
        if not any(t.get("image_status") == "pending" for t in s.get("tasks") or []):
            break
        time.sleep(5)
    out["images_final"] = image_summary(api, s)
    out["images_generation"] = {"first_generated_after_plan_s": first_generated, "generated_at_s": seen,
                                "order": order, "task_order": [t["task_id"] for t in tasks],
                                "still_pending": out["images_final"]["status"].get("pending", 0)}
    cleanup(api)
    return out


def web(api, menu):
    t0 = time.time()
    accepted = api.ok("POST", "/v1/menu-plans", {"menu": menu, "servings": 2, "allow_external": True})
    job, seconds = api.poll(accepted["job_id"], 300)
    result = job.get("result") or {}
    return {"menu": menu, "status": job["status"], "seconds": round(time.time() - t0, 1),
            "origin": result.get("origin"), "plan_status": result.get("plan_status"),
            "steps": len(result.get("tasks") or []), "external_recipe_id": result.get("external_recipe_id"),
            "issues": [i.get("code") for i in result.get("issues") or []][:6],
            "source_failure": result.get("source_failure"), "error": job.get("error")}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("base")
    p.add_argument("--menus", nargs="*", default=[], help="catalog menus to cook (twice each when --repeat)")
    p.add_argument("--new-menu", nargs="*", default=[], help="catalog menus with no cached step pictures")
    p.add_argument("--web", nargs="*", default=[], help="menus for the consented web recipe search")
    p.add_argument("--sentences", nargs="*", default=[], help="sentence-style inputs for text recognition")
    p.add_argument("--repeat", action="store_true", help="cook each --menus entry twice (new session)")
    p.add_argument("--image-wait", type=int, default=900)
    a = p.parse_args()
    api = Api(a.base)
    report = {"base": api.base, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    status, ready, _ = api.call("GET", "/ready", raw=True)
    report["ready"] = [status, ready[:80].decode(errors="replace")]
    api.token = api.ok("POST", "/v1/guest-tokens")["access_token"]
    api.ok("POST", "/v1/me/consents", CONSENT)
    report["cook"] = []
    for menu in a.menus + a.new_menu:
        for _ in range(2 if a.repeat and menu in a.menus else 1):
            try:
                report["cook"].append(cook(api, menu, a.image_wait))
            except Exception as exc:  # report and continue with the next menu
                report["cook"].append({"menu": menu, "error": str(exc)})
            print(json.dumps(report["cook"][-1], ensure_ascii=False), flush=True)
    report["sentences"] = []
    for text in a.sentences:
        status, rec, _ = api.call("POST", "/v1/recognitions/text", {"text": text})
        report["sentences"].append({"text": text, "http": status, **({k: rec.get(k) for k in (
            "status", "decision", "menu", "decision_reason", "web_search_available")} if isinstance(rec, dict) else {}),
            "items": [i.get("title") for i in (rec.get("items") or [])] if isinstance(rec, dict) else None})
    report["web"] = []
    for menu in a.web:
        try:
            report["web"].append(web(api, menu))
        except Exception as exc:
            report["web"].append({"menu": menu, "error": str(exc)})
        print(json.dumps(report["web"][-1], ensure_ascii=False), flush=True)
    report["api_calls"] = dict(api.calls)
    print("REPORT " + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
