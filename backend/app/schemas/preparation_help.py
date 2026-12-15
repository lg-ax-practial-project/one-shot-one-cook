from typing import Literal

from pydantic import BaseModel


class Tip(BaseModel):
    label: Literal["원샷 TIP!"] = "원샷 TIP!"
    text: str


class PreparationHelp(BaseModel):
    help_id: str
    version: int
    category: Literal["technique", "common"]
    title: str
    aliases: list[str]
    description: str
    steps: list[str]
    tips: list[Tip]
    image_refs: list[dict]
    source: dict
    status: Literal["draft", "published"]


class Match(BaseModel):
    help_id: str
    matched_text: str
    start: int
    end: int


class HelpResolution(BaseModel):
    matches: list[Match]
    items: list[PreparationHelp]
    common: list[PreparationHelp]
    preview: bool
