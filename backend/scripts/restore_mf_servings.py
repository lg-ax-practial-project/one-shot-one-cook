"""Recover missing servings in imported MF v1 recipes from the original export.

Run from backend with DATABASE_URL and CATALOG_TARGET_DB set. Pass the original
ZIP containing recipes.csv, recipe_ingredients.csv and recipe_steps.csv.
Default is a read-only audit. To commit, add --apply --expected-count N using
the audited count. Add --retire-curry-v1 to include the duplicate curry cleanup
in the same transaction. A completed run can be repeated with the same arguments.
"""

import argparse
import csv
import hashlib
import io
import os
import re
from collections import defaultdict
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def original_rows(archive, filename):
    members = [name for name in archive.namelist() if name.split("/")[-1] == filename]
    if len(members) != 1:
        raise ValueError(f"Expected one {filename}")
    with archive.open(members[0]) as file:
        for row in csv.DictReader(io.TextIOWrapper(file, encoding="utf-8-sig")):
            if None in row or None in row.values():
                raise ValueError(f"Malformed row in {filename}")
            if row["recipe_key"].startswith("MF-"):
                yield row


def load_export(path):
    recipes = {}
    ingredients = defaultdict(list)
    steps = defaultdict(list)
    with ZipFile(path) as archive:
        for row in original_rows(archive, "recipes.csv"):
            key = row["recipe_key"]
            if key in recipes:
                raise ValueError("Duplicate recipe key in export")
            recipes[key] = row
        for row in original_rows(archive, "recipe_ingredients.csv"):
            if row["name"].strip():
                ingredients[row["recipe_key"]].append((row["name"], row["amount_text"]))
        for row in original_rows(archive, "recipe_steps.csv"):
            if row["instruction"].strip():
                steps[row["recipe_key"]].append((int(row["step_no"]), row["instruction"]))
    return recipes, ingredients, steps


# Use the versioned source ID, never a fuzzy join by title. Existing versions
# with an assigned serving count (including both MF-8 rows) are out of scope.
CANDIDATES = """
    SELECT r.recipe_id, r.family_key, r.title, r.source, r.ingredients, r.steps,
           r.content_hash, r.checked_on,
           m.source AS stage_source, m.source_recipe_id::text AS stage_id,
           m.recipe_title, m.base_servings, m.servings_source, m.scaling_mode,
           EXISTS (SELECT 1 FROM oneshot.recipes other
                   WHERE other.family_key = r.family_key AND other.version > 1) AS has_newer
      FROM oneshot.recipes r
      LEFT JOIN public.staging_master_recipes m ON m.recipe_key = r.family_key
     WHERE r.family_key LIKE 'MF-%' AND r.version = 1
       AND r.base_servings IS NULL AND r.verification = 'imported'
     ORDER BY r.family_key
"""

INSERT_VERSION = """
    INSERT INTO oneshot.recipes (
        recipe_id, dish_id, family_key, version, title, base_servings,
        ingredients, steps, adjust_rules, verification, source, language, extra_metadata
    )
    SELECT family_key || '-v2', dish_id, family_key, 2, title, %(servings)s,
           ingredients, steps, adjust_rules, verification, source || %(evidence)s, language, extra_metadata
      FROM oneshot.recipes WHERE recipe_id = %(old_id)s
"""


def recovery_row(row, export, digest):
    recipes, ingredients, steps = export
    key = row["family_key"]
    raw = recipes.get(key)
    if not raw or row["has_newer"] or row["recipe_id"] != f"{key}-v1":
        raise ValueError(f"{key}: source missing or version conflict")
    if row["content_hash"] is not None or row["checked_on"] is not None:
        raise ValueError(f"{key}: existing review metadata requires review")

    # The original import accepted digits only and discarded values like 4인분.
    match = re.fullmatch(r"([1-9][0-9]*)\s*인분", raw["servings"].strip())
    if not match or int(match[1]) != row["base_servings"] or row["servings_source"] != "원본":
        raise ValueError(f"{key}: missing or conflicting serving evidence")
    if row["scaling_mode"] not in ("고정", "인분조절"):
        raise ValueError(f"{key}: unknown scaling mode")

    source = row["source"]
    if not (
        isinstance(source, dict)
        and raw["source"] == source.get("name") == row["stage_source"] == "농정원"
        and raw["source_recipe_id"] == source.get("source_recipe_id") == row["stage_id"]
        and raw["name"].strip() == row["title"] == row["recipe_title"]
    ):
        raise ValueError(f"{key}: recipe identity mismatch")
    amounts = [(item["name"], item.get("amount_text")) for item in row["ingredients"]]
    instructions = [step["instruction"] for step in row["steps"]]
    if not amounts or amounts != ingredients[key]:
        raise ValueError(f"{key}: ingredient mismatch")
    if not instructions or instructions != [text for _, text in sorted(steps[key])]:
        raise ValueError(f"{key}: step mismatch")

    evidence = {
        "servings_source": row["servings_source"],
        "scaling_mode": row["scaling_mode"],
        "servings_evidence": {
            "previous_recipe_id": row["recipe_id"],
            "export_sha256": digest,
            "servings_text": raw["servings"],
        },
    }
    if source.keys() & evidence.keys():
        raise ValueError(f"{key}: existing serving metadata requires review")
    return {"old_id": row["recipe_id"], "servings": int(match[1]), "evidence": Jsonb(evidence)}


def retire_duplicate_curry(conn, apply):
    rows = conn.execute(
        """SELECT recipe_id, verification, base_servings, dish_id, title, source, steps,
                  (SELECT jsonb_agg(item - 'amount' - 'unit' - 'amount_verified' ORDER BY ord)
                     FROM jsonb_array_elements(ingredients) WITH ORDINALITY AS i(item, ord))
                     AS original_ingredients
           FROM oneshot.recipes WHERE family_key = 'MF-8' ORDER BY version"""
    ).fetchall()
    if len(rows) != 2:
        raise ValueError("Unexpected curry version count")
    old, new = rows
    if (
        old["recipe_id"] != "MF-8-v1" or new["recipe_id"] != "MF-8-v2"
        or old["verification"] not in ("imported", "retired")
        or new["verification"] not in ("imported", "verified")
        or old["base_servings"] != 4 or new["base_servings"] != 4
        or any(old[key] != new[key] for key in ("dish_id", "title", "source", "steps", "original_ingredients"))
    ):
        raise ValueError("Curry versions differ from the audited records")
    pending = old["verification"] == "imported"
    print(f"Curry v1 to retire: {int(pending)}")
    if apply and pending:
        conn.execute(
            "UPDATE oneshot.recipes SET verification = 'retired' WHERE recipe_id = 'MF-8-v1'"
        )


def recover(conn, export, digest, target, expected_count, *, retire_curry=False):
    apply = expected_count is not None
    if not apply:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    if conn.info.dbname != target:
        raise ValueError("CATALOG_TARGET_DB does not match the connected database")
    if apply:
        # Serialize operators and keep the staging snapshot stable until commit.
        conn.execute("LOCK TABLE oneshot.recipes IN SHARE ROW EXCLUSIVE MODE NOWAIT")
        conn.execute("LOCK TABLE public.staging_master_recipes IN SHARE MODE NOWAIT")
    rows = conn.execute(CANDIDATES).fetchall()
    if len({row["recipe_id"] for row in rows}) != len(rows):
        raise ValueError("Ambiguous staging keys")
    changes = [recovery_row(row, export, digest) for row in rows]
    fixed = sum(row["scaling_mode"] == "고정" for row in rows)
    print(f"Candidates: {len(changes)}, fixed quantities: {fixed}")
    if apply and changes and len(changes) != expected_count:
        raise ValueError("Candidate count changed since audit")
    if retire_curry:
        retire_duplicate_curry(conn, apply)
    if not apply:
        return
    if not changes:
        print("No missing imported MF v1 rows.")
        return
    with conn.cursor() as cur:
        cur.executemany(INSERT_VERSION, changes)
        if cur.rowcount != len(changes):
            raise ValueError("Unexpected insert count")
        cur.execute(
            """UPDATE oneshot.recipes SET verification = 'retired'
               WHERE recipe_id = ANY(%s) AND verification = 'imported' AND base_servings IS NULL""",
            ([change["old_id"] for change in changes],),
        )
        if cur.rowcount != len(changes):
            raise ValueError("Unexpected retirement count")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--expected-count", type=int)
    parser.add_argument("--retire-curry-v1", action="store_true",
                        help="Also check or retire the older duplicate curry version")
    args = parser.parse_args()
    if args.apply != (args.expected_count is not None) or (args.apply and args.expected_count < 1):
        parser.error("Commit requires --apply and a positive --expected-count together")
    dsn = os.getenv("DATABASE_URL", "")
    target = os.getenv("CATALOG_TARGET_DB")
    if not dsn or not target:
        parser.error("Set DATABASE_URL and CATALOG_TARGET_DB")
    try:
        payload = args.archive.read_bytes()
        export = load_export(io.BytesIO(payload))
        digest = hashlib.sha256(payload).hexdigest()
        with psycopg.connect(
            dsn.replace("postgresql+psycopg://", "postgresql://", 1),
            row_factory=dict_row, connect_timeout=5, options="-c statement_timeout=30000",
        ) as conn:
            recover(conn, export, digest, target, args.expected_count,
                    retire_curry=args.retire_curry_v1)
    except psycopg.Error as exc:
        raise SystemExit(f"Database operation failed: {type(exc).__name__} ({exc.sqlstate})") from None
    except (OSError, BadZipFile, csv.Error, KeyError, UnicodeError) as exc:
        raise SystemExit(f"Invalid or unreadable input: {type(exc).__name__}") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("Committed." if args.apply else "Read-only audit complete.")


if __name__ == "__main__":
    main()
