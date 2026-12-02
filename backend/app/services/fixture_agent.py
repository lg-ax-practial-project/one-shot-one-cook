"""Local contract double. Synthetic steps carry no cooking or appliance settings."""


def run_plan(data):
    return {
        "task_drafts": [
            {"recipe_id": rid, "label": "연결 테스트용 확인 단계"}
            for rid in data["recipe_ids"]
        ]
    }


def run_photo_check(data):
    # Confirm that the separate worker can actually read the private upload.
    from app.core.config import DATA
    from PIL import Image

    with Image.open(DATA / data["image_ref"]) as image:
        image.verify()
    if data["scenario"] == "normal":
        return {
            "status": "completed",
            "judgement": "NORMAL",
            "next_action": "GO_NEXT",
            "message": "테스트 단계를 확인해 주세요.",
        }
    if data["scenario"] == "ask" or data["retakes"] >= 2:
        return {
            "status": "waiting_input",
            "next_action": "ANSWER_QUESTION",
            "message": "사진을 확인해 주세요.",
            "question": {
                "question_id": "visible",
                "message": "촬영 대상을 확인했나요?",
            },
        }
    return {
        "status": "completed",
        "judgement": "UNKNOWN",
        "unknown_reason": "BLUR",
        "next_action": "RETAKE",
        "message": "연결 테스트용 응답이에요. 흔들리지 않게 다시 찍어 주세요.",
    }


def resume_photo_check(data):
    return {
        "status": "completed",
        "judgement": "UNKNOWN",
        "unknown_reason": "NOT_VISIBLE_IN_PHOTO",
        "next_action": "MEASURE",
        "message": "연결 테스트가 끝났어요. 실제 조리 상태는 확인이 필요해요.",
    }


def run_menu_recognition(data):
    if data["kind"] != "link":
        from app.core.config import DATA
        from PIL import Image

        with Image.open(DATA / data["image_ref"]) as image:
            image.verify()
    ingredients = data["kind"] == "ingredients_photo"
    return {
        "source": "fixture",
        "detected_ingredients": ["감자", "양파"] if ingredients else [],
        "recipe_ids": [] if ingredients else ["rcp_curry_v1"],
        "next_action": "confirm_ingredients" if ingredients else "confirm_menu",
    }
