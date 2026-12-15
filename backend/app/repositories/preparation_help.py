"""Read-only help catalog; latest permitted version per ID."""
from app.repositories.catalog import read_catalog


def find(help_ids, *, include_draft=False):
    if not help_ids:
        return {}
    statuses = ["published", "draft"] if include_draft else ["published"]
    with read_catalog() as conn:
        rows = conn.execute(
            """SELECT DISTINCT ON (help_id)
                      help_id, version, category, title, aliases, description,
                      steps, tips, image_refs, source, status
               FROM oneshot.preparation_help
               WHERE help_id = ANY(%s) AND status = ANY(%s)
               ORDER BY help_id, version DESC""", (help_ids, statuses),
        ).fetchall()
    return {row["help_id"]: row for row in rows}
