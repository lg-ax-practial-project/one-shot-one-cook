"""Explicit opt-in, persistent accounting for development live validations only."""
import json
import os
from pathlib import Path
from .planning.runtime import ExternalFailure

LIMITS={'planning_llm':40,'tavily':20,'youtube_search':6,'youtube_details':36,'embedding':20,'gemini_image':0,'gemini_video':0}


def reserve(kind, *, path=None):
    value=path or os.getenv('ONESHOT_DEV_BUDGET_FILE')
    if not value:return
    target=Path(value).resolve();backend=Path(__file__).resolve().parents[1]
    if not target.is_relative_to(backend/'.local'):
        raise ExternalFailure('DEVELOPMENT_BUDGET_PATH')
    target.parent.mkdir(parents=True,exist_ok=True)
    lock=target.with_suffix('.lock')
    try:fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError:raise ExternalFailure('DEVELOPMENT_BUDGET_BUSY') from None
    try:
        data=json.loads(target.read_text(encoding='utf-8')) if target.exists() else {'limits':LIMITS,'counts':{key:0 for key in LIMITS}}
        if kind not in LIMITS or data['counts'][kind]>=LIMITS[kind]:raise ExternalFailure('DEVELOPMENT_BUDGET_EXHAUSTED')
        data['counts'][kind]+=1
        temp=target.with_suffix('.tmp');temp.write_text(json.dumps(data,indent=2),encoding='utf-8');os.replace(temp,target)
    finally:
        os.close(fd);lock.unlink()
