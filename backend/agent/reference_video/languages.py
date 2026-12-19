"""Search words in other languages for the reference-video search (P0 12/18 TASK 3).

Korean first, then English, then the dish's own language (Japanese for 가라아게, Thai for 똠얌꿍...). The English and
native menu names and core ingredients come from one small Gemini text call per recipe content, kept in the shared
cache, so a recipe is translated once. The words only widen the YouTube search; whether a video fits is still
decided by watching it (analysis.analyze_candidates) and the per-task scene check. No call is made when no other
language is needed.
"""
import hashlib
import json
import os
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .gemini import generate_structured

PROMPT_VERSION = "reference-video-languages/2"  # v2: Korean aliases, decided from the recipe content
# YouTube relevanceLanguage / regionCode for each language a native search may use. Unknown codes are skipped.
REGIONS = {"en": "US", "ja": "JP", "zh": "TW", "th": "TH", "vi": "VN", "it": "IT", "fr": "FR", "es": "ES",
           "de": "DE", "id": "ID", "hi": "IN", "tr": "TR", "el": "GR", "pt": "BR", "ru": "RU", "ar": "AE",
           "ms": "MY", "tl": "PH", "ka": "GE", "fa": "IR", "ko": "KR"}
# Words that say "this is a cooking video" in each search language (the Korean ones are in SearchConfig).
COOKING_TERMS = ("recipe", "how to", "cook", "make", "homemade", "作り方", "レシピ", "做法", "食谱", "食譜", "สูตร", "วิธีทำ",
                 "cách làm", "công thức", "ricetta", "recette", "receta", "rezept", "resep", "tarifi", "receita", "рецепт",
                 "وصفة", "طريقة", "रेसिपी", "συνταγή", "რეცეპტი")
EXCLUDED_TERMS = ("mukbang", "asmr", "review", "compilation", "먹방", "리뷰", "모음", "大食い", "吃播")


class LanguageWords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: str = Field(pattern=r"^[a-z]{2}$")
    menu: str = Field(min_length=1, max_length=80)
    ingredients: list[str] = Field(default_factory=list, max_length=2)

    # The wire schema cannot carry maxItems/maxLength (Gemini rejects them), so the model may return a third
    # ingredient or a long name. That used to fail validation and silently drop every wider search (똠얌꿍 on prod):
    # keep the first two words and a bounded name instead.
    @field_validator("ingredients", mode="before")
    @classmethod
    def _first_two(cls, value):
        return [str(v).strip() for v in value if str(v).strip()][:2] if isinstance(value, list) else value

    @field_validator("menu", mode="before")
    @classmethod
    def _bounded(cls, value):
        return " ".join(str(value).split())[:80] if isinstance(value, str) else value

    @field_validator("language", mode="before")
    @classmethod
    def _code(cls, value):
        return value.strip().lower()[:2] if isinstance(value, str) else value


class SearchLanguages(BaseModel):
    model_config = ConfigDict(extra="forbid")
    english: LanguageWords
    # The dish's own language when it is neither Korean nor English (null for 된장찌개 or a burger).
    native: LanguageWords | None = None
    # TASK 1-2: other Korean names Korean video titles use for this same dish (제육볶음 for 제육불고기), from the recipe
    # content; never another dish. They widen the Korean search and keep titles that do not spell the menu exactly.
    korean_aliases: list[str] = Field(default_factory=list)

    @field_validator("korean_aliases", mode="before")
    @classmethod
    def _aliases(cls, value):
        if not isinstance(value, list):
            return []
        names = [" ".join(str(v).split())[:40] for v in value if isinstance(v, str) and re.search(r"[가-힣]", v)]
        return list(dict.fromkeys(n for n in names if n))[:3]


def recipe_context(recipe):
    """What the translation is decided from: the recipe's ingredients and step texts (bounded), not the name alone."""
    if not isinstance(recipe, dict):
        return None
    ingredients = [str(i.get("name"))[:30] for i in recipe.get("ingredients") or [] if isinstance(i, dict) and i.get("name")]
    steps = [str(s.get("instruction"))[:120] for s in recipe.get("steps") or [] if isinstance(s, dict) and s.get("instruction")]
    return {"ingredients": ingredients[:20], "steps": steps[:10]}


def cache_key(menu, core, model, context=None):
    data = [PROMPT_VERSION, model, menu, list(core)] + ([context] if context else [])
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def search_languages(menu, core, *, model=None, cache=None, client=None, timeout=20, recipe=None):
    """(SearchLanguages | None, gemini_calls). Never raises: a failure only means no wider search.
    recipe: the confirmed recipe; its ingredients and steps decide the translated names and Korean aliases."""
    model = model if model is not None else os.getenv("REFERENCE_VIDEO_MODEL", "")
    context = recipe_context(recipe)
    key = cache_key(menu, core, model, context)
    if cache is not None:
        stored = cache.get(key)
        if isinstance(stored, dict) and stored.get("cache_key") == key:
            try:
                return SearchLanguages.model_validate(stored["languages"]), 0
            except (ValidationError, KeyError, TypeError):
                pass
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", model or "") or (client is None and not os.getenv("GEMINI_API_KEY")):
        return None, 0
    prompt = ("한국어 요리 이름과 핵심 재료를 YouTube 요리 영상 검색어로 옮긴다. 레시피를 바꾸거나 새 재료를 더하지 않는다. "
              "english: 영어권 요리 영상 제목에 실제로 쓰는 메뉴 이름과 재료 이름(최대 2개). "
              "native: 이 요리가 한국·영어권이 아닌 특정 나라의 요리면 그 나라 언어 코드(ISO 639-1)와 현지 표기 메뉴 이름·재료 이름. "
              "한국 요리이거나 영어권 요리, 또는 원산지가 분명하지 않으면 null. 추측으로 다른 요리 이름을 만들지 않는다. "
              "korean_aliases: 아래 레시피(재료·조리 과정)와 같은 요리를 한국어 요리 영상 제목에서 부르는 다른 이름(표기 변형·흔한 별칭, 최대 3개). "
              "메뉴 이름 그대로는 넣지 않고, 재료나 조리법이 다른 요리 이름은 넣지 않는다. 없으면 빈 목록. "
              "번역과 별칭은 메뉴 이름이 아니라 실제 레시피 내용을 기준으로 정한다. "
              + json.dumps({"menu": menu, "core_ingredients": list(core), "recipe": context}, ensure_ascii=False))
    schema = SearchLanguages.model_json_schema()
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": _wire(schema),
                                 "maxOutputTokens": 768, "temperature": 0}}
    try:
        text = generate_structured(model, body, timeout=timeout, client=client)
        languages = SearchLanguages.model_validate_json(text)
    except Exception:  # noqa: BLE001 - a missing translation never blocks the Korean search or cooking
        return None, 1
    if languages.native is not None and (languages.native.language in {"ko", "en"} or
                                         languages.native.language not in REGIONS):
        languages = languages.model_copy(update={"native": None})
    if languages.korean_aliases:
        own = re.sub(r"\s+", "", menu)
        languages = languages.model_copy(update={"korean_aliases": [a for a in languages.korean_aliases
                                                                    if re.sub(r"\s+", "", a) != own]})
    if cache is not None:
        cache.put(key, {"cache_key": key, "languages": languages.model_dump()})
    return languages, 1


def _wire(schema):
    def visit(node):
        if isinstance(node, dict):
            for name in ("maxItems", "minItems", "maxLength", "minLength", "title", "default", "pattern"):
                node.pop(name, None)
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)
    visit(schema)
    return schema
