"""v3 TASK 11.1: the plan-tab menu search offers only non-retired recipe versions (RDS: FS-2959-v1, MF-8-v1 retired)."""
from contextlib import contextmanager

from agent.planning.repository import LiveRecipeRepository


def test_catalog_search_excludes_retired_versions():
    seen = []

    class Conn:
        def execute(self, sql, params):
            seen.append((sql, params))
            return type('R', (), {'fetchall': lambda self: []})()

    @contextmanager
    def factory():
        yield Conn()
    LiveRecipeRepository(connection_factory=factory).list_recipes('카레')
    sql, params = seen[0]
    assert "verification <> 'retired'" in sql and params == ('%카레%',)
