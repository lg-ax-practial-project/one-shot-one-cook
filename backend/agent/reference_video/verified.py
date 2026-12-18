"""Verified reference videos (TASK 1): a recipe with a confirmed video always gets that video first.

The list is data (`verified_videos.json`), not code: an entry names recipe families (recipe id without the
trailing -vN, so a newer DB version of the same recipe keeps its video) and the menu titles the search list
uses. Backend can also remember the video a selection settled on for a recipe (see app.services.video_links),
which goes through the same `verified_url` path so a repeated run gets the same video.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).with_name("verified_videos.json")


@lru_cache(maxsize=1)
def entries():
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    return tuple(e for e in data.get("videos") or [] if isinstance(e, dict) and e.get("url") and e.get("video_id"))


def family(recipe_id):
    return re.sub(r"-v\d+$", "", str(recipe_id or ""))


def for_recipe(recipe):
    """The verified entry for a recipe (dict with url, video_id, title, channel, duration_sec) or None."""
    rid = (recipe or {}).get("recipe_id")
    if not rid:
        return None
    for entry in entries():
        if rid in (entry.get("recipe_ids") or []) or family(rid) in (entry.get("recipe_families") or []):
            return entry
    return None


def _compact(text):
    return re.sub(r"\s+", "", str(text or "")).casefold()


def for_menu(menu):
    """The verified entry whose menu title is exactly this search text (spaces and case ignored)."""
    key = _compact(menu)
    if not key:
        return None
    return next((e for e in entries() if key in {_compact(t) for t in e.get("menu_titles") or []}), None)
