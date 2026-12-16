"""v3 TASK 0: the RDS tunnel settings (DB_* + DB_SSLMODE, DATABASE_URL empty) reach every catalog path."""
import pytest

from app.core.db_settings import conninfo_from_parts, fill_database_url, sslmode

RDS = {'DB_HOST': 'localhost', 'DB_PORT': '25432', 'DB_NAME': 'oneshotcook', 'DB_USER': 'oneshot_lead',
       'DB_PASSWORD': "p a'ss\\word", 'DB_SSLMODE': 'require', 'DATABASE_URL': ''}


def test_parts_become_one_libpq_string_with_tls_mode():
    psycopg = pytest.importorskip('psycopg')
    info = psycopg.conninfo.conninfo_to_dict(conninfo_from_parts(RDS))
    assert info == {'host': 'localhost', 'port': '25432', 'dbname': 'oneshotcook', 'user': 'oneshot_lead',
                    'password': "p a'ss\\word", 'sslmode': 'require'}


def test_existing_database_url_wins_and_missing_parts_do_nothing():
    env = {**RDS, 'DATABASE_URL': 'postgresql://other/db'}
    assert fill_database_url(env) == 'DATABASE_URL' and env['DATABASE_URL'] == 'postgresql://other/db'
    env = {**RDS, 'DB_PASSWORD': ''}
    assert fill_database_url(env) is None and env['DATABASE_URL'] == ''
    env = dict(RDS)
    assert fill_database_url(env) == 'DB_PARTS' and "sslmode='require'" in env['DATABASE_URL']


def test_sslmode_is_optional_and_validated():
    assert sslmode({}) is None and "sslmode" not in conninfo_from_parts({**RDS, 'DB_SSLMODE': ''})
    with pytest.raises(ValueError, match='DB_SSLMODE_INVALID'):
        sslmode({'DB_SSLMODE': 'required'})


def test_playground_environment_fills_database_url(tmp_path):
    from playground.bootstrap import child_environment
    env = child_environment(tmp_path, source={**RDS, 'APP_ENV': 'local'}, load_file=False)
    assert "host='localhost'" in env['DATABASE_URL'] and "sslmode='require'" in env['DATABASE_URL']


def test_planning_repository_passes_the_tls_mode(monkeypatch):
    import psycopg
    from agent.planning import repository
    seen = {}

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def connect(**kwargs):
        seen.update(kwargs)
        return Conn()
    monkeypatch.setattr(psycopg, 'connect', connect)
    for key, value in RDS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('DATABASE_URL')
    with repository.read_planning_catalog():
        pass
    assert seen['sslmode'] == 'require' and seen['port'] == '25432'
