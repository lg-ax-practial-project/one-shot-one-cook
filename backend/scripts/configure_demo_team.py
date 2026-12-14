"""Store private demo eligibility hashes without pre-creating Google accounts."""
import argparse
import json
from pathlib import Path

from app.repositories.db import Failure, put, transaction
from app.services.demo_appliances import email_key


def configure(emails, *, apply=False):
    if not isinstance(emails, list) or not 1 <= len(emails) <= 20:
        raise ValueError("Invalid roster")
    keys = {email_key(email) for email in emails}
    if apply:
        with transaction() as db:
            for key in keys:
                put(db, "demo_team_email", "_auth", key, {"enabled": True, "version": 1})
    return {"applied": apply, "team_members": len(keys)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team-file", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        private = json.loads(args.team_file.read_text(encoding="utf-8"))
        print(json.dumps(configure(private.get("emails"), apply=args.apply)))
    except (Failure, ValueError, OSError, AttributeError):
        print(json.dumps({"error": "INVALID_DEMO_TEAM"}))
        raise SystemExit(1)
