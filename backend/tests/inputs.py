import io
import os
from time import sleep
from uuid import uuid4

import httpx
from PIL import Image
from tests.smoke import CONSENT


def main():
    with httpx.Client(
        base_url="http://localhost:8080",
        headers={"Authorization": "Bearer " + os.environ["DEMO_TOKEN_01"]},
    ) as c:
        c.post("/v1/me/consents", json=CONSENT, headers={"Idempotency-Key": str(uuid4())}).raise_for_status()
        photo = io.BytesIO()
        Image.new("RGB", (64, 64), "gray").save(photo, "PNG")
        for kind in ("ingredients_photo", "dish_photo", "link"):
            args = (
                {"json": {"kind": kind, "url": "https://youtu.be/DEMOCOOK001"}}
                if kind == "link"
                else {
                    "data": {"kind": kind},
                    "files": {"photo": ("test.png", photo.getvalue(), "image/png")},
                }
            )
            r = c.post(
                "/v1/menu-recognitions",
                headers={"Idempotency-Key": str(uuid4())},
                **args,
            )
            r.raise_for_status()
            job_id = r.json()["job_id"]
            for _ in range(90):
                r = c.get("/v1/jobs/" + job_id)
                r.raise_for_status()
                j = r.json()
                if j["status"] == "completed":
                    break
                if j["status"] == "failed":
                    raise RuntimeError(j["error"])
                sleep(1)
            else:
                raise RuntimeError("Worker did not finish")
            print(kind, job_id, j["result"], flush=True)
            if kind == "ingredients_photo":
                r = c.post(
                    "/v1/recipe-recommendations",
                    json={"ingredients": j["result"]["detected_ingredients"]},
                    headers={"Idempotency-Key": str(uuid4())},
                )
                r.raise_for_status()
                assert r.json()["items"][0]["recipe_id"] == "rcp_curry_v1"
        r = c.get("/v1/recipes", params={"q": "치킨"})
        r.raise_for_status()
        assert r.json()["items"][0]["recipe_id"] == "rcp_karaage_v1"
        print("PASS · 재료 사진 / 음식 사진 / 영상 링크 / 메뉴명 검색 (샘플 데이터)")


if __name__ == "__main__":
    main()
