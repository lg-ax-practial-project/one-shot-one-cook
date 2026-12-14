"""Allowlist an explicitly confirmed Kakao subject from a private operator file."""
import argparse
import json
from pathlib import Path

from app.repositories.db import put, transaction
from app.services.google_login import digest


def configure(subject, *, apply=False):
    if not isinstance(subject, str) or not subject.isascii() or not subject.isdigit() or not 0 < len(subject) <= 30:
        raise ValueError("Invalid Kakao subject")
    if apply:
        with transaction() as db:
            put(db, "demo_team_kakao", "_auth", digest(subject), {"enabled": True, "version": 1})
    return {"applied": apply, "eligible_accounts": 1}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-file", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        target = json.loads(args.target_file.read_text(encoding="utf-8"))
        print(json.dumps(configure(target["provider_subject"], apply=args.apply)))
    except (OSError, ValueError, KeyError, TypeError):
        print('{"error":"INVALID_KAKAO_DEMO_TARGET"}')
        raise SystemExit(1)
