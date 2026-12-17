"""Deterministic preparation help selection; no model calls or cooking-state writes.

Term detection is shared with the Cooking Agent (agent.cooking.prep_terms), so the help button and the
cooking question answer read the same cutting words.
"""
from agent.cooking.prep_terms import COMMON, PATTERNS, detect  # noqa: F401  (PATTERNS kept for callers)
from app.core import config
from app.repositories import preparation_help as repository
from app.repositories.db import Failure


# Draft (unreviewed) help is a preview, never shown in production. All 14 catalog rows are still draft, so the
# shared EC2 demo server (APP_ENV=dev) shows them too (12/17, 김민); the app marks each draft as "검토 전".
# Elsewhere the app falls back to published help on this 403.
PREVIEW_ENVS = {"local", "test", "dev"}


def preview_allowed(include_draft):
    if include_draft and config.ENV not in PREVIEW_ENVS:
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
