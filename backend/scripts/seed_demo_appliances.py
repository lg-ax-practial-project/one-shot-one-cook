"""Prepare two mock appliances for one explicitly selected Google member.

This operator utility makes no PAT calls and exposes no public endpoint.
Use --target-file with a private JSON containing user_id. Default is read-only.
"""
import argparse
import json
from pathlib import Path

from app.repositories.catalog import catalog_connection
from app.repositories.db import Failure

from app.services.demo_appliances import MODELS, prepare_in_connection, validate_target


def prepare(owner, *, apply=False):
    validate_target(owner)
    with catalog_connection(read_only=not apply) as db:
        return prepare_in_connection(db, owner, apply=apply)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-file", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        target = json.loads(args.target_file.read_text(encoding="utf-8"))
        result = prepare(target.get("user_id"), apply=args.apply)
    except (Failure, OSError, ValueError, AttributeError) as error:
        # Never print the private target, credentials, or SQL parameter values.
        print(json.dumps({"error": error.code if isinstance(error, Failure) else "INVALID_TARGET_FILE"}))
        raise SystemExit(1)
    print(json.dumps(result, ensure_ascii=False))
