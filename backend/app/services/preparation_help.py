"""Deterministic preparation help selection; no model calls or cooking-state writes."""
import re
import unicodedata

from app.core import config
from app.repositories import preparation_help as repository
from app.repositories.db import Failure

# Specific forms are matched before generic slicing; no substring matches inside a technique.
PATTERNS = [
    ("dice", r"깍[둑뚝]\s*(?:썰|썬|썰기|모양)|깍[둑뚝](?=으로|하게)"),
    ("julienne", r"(?<![가-힣])채\s*(?:썰|썬)"),
    ("round", r"송송\s*(?:썰|썬)"),
    ("mince", r"다지|다져|다진다|다진\s*(?:후|뒤)|다질"),
    ("diagonal", r"어슷\s*(?:썰|썬)|어슷하게\s*(?:썰|썬)"),
    ("thin_slice", r"(?<![가-힣])편\s*(?:썰|썬)|편으로\s*(?:썰|썬)"),
    ("flat_square", r"나박\s*(?:썰|썬)|나박하게\s*(?:썰|썬)"),
    ("half_moon", r"반달\s*(?:썰|썬|모양)"),
    ("rotary_peel", r"돌려\s*깎|돌려\s*깍"),
]
COMMON = ("hand_safety", "knife_parts", "thin_cut_tips", "knife_cautions")


def detect(text):
    text = unicodedata.normalize("NFC", text)
    hits = []
    for help_id, pattern in PATTERNS:
        for match in re.finditer(pattern, text):
            # Do not recommend an explicitly forbidden operation in the same clause.
            tail = re.split(r"[,.;\n]|대신", text[match.end():], maxsplit=1)[0]
            if re.search(r"지\s*(?:말|마|않)|하지\s*마", tail):
                continue
            hits.append({"help_id": help_id, "matched_text": match.group(),
                         "start": match.start(), "end": match.end()})
    hits.sort(key=lambda hit: (hit["start"], hit["end"]))
    # A generic '썰기' must never override or accompany a more specific technique.
    if not hits:
        match = re.search(r"썰|썬", text)
        if match and not re.search(r"지\s*(?:말|마|않)", text):
            hits.append({"help_id": "slice", "matched_text": match.group(),
                         "start": match.start(), "end": match.end()})
    return hits


def preview_allowed(include_draft):
    if include_draft and config.ENV not in {"local", "test", "dev", "development"}:
        raise Failure(403, "PREPARATION_PREVIEW_DISABLED", "검토용 도움말은 개발 환경에서만 확인할 수 있어요.")


def resolve(text, include_draft=False):
    preview_allowed(include_draft)
    matches = detect(text)
    ids = list(dict.fromkeys(hit["help_id"] for hit in matches))
    rows = repository.find(ids + list(COMMON), include_draft=include_draft)
    return {"matches": matches, "items": [rows[key] for key in ids if key in rows],
            "common": [rows[key] for key in COMMON if key in rows], "preview": include_draft}


def detail(help_id, include_draft=False):
    preview_allowed(include_draft)
    row = repository.find([help_id], include_draft=include_draft).get(help_id)
    if row is None:
        raise Failure(404, "PREPARATION_HELP_NOT_FOUND", "사용 가능한 손질 도움말이 없어요.")
    return row
