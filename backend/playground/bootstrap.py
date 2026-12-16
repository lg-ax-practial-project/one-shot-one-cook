"""Prepare this development process before importing Agent/Backend dependencies."""
import os
from pathlib import Path
import secrets
import sys

import dotenv

TEST_ENVIRONMENTS = {'local', 'development', 'dev', 'test'}


def without_legacy_path(paths, backend):
    legacy = (Path(backend) / '.local/planning-deps').resolve()
    def is_legacy(value):
        return bool(value) and Path(os.path.expandvars(value)).resolve() == legacy
    return [value for value in paths if not is_legacy(value)]


def child_environment(backend, source=None, *, vision_model=None, video_model=None, load_file=True):
    """No persistent settings or auth changes. Tokens exist only in this dev process."""
    env = dict(os.environ if source is None else source)
    for key, value in (dotenv.dotenv_values(Path(backend) / '.env') if load_file else {}).items():
        if value is not None:
            env.setdefault(key, value)
    if env.get('APP_ENV', 'local') not in TEST_ENVIRONMENTS:
        raise ValueError('PLAYGROUND_DEVELOPMENT_ONLY')
    entries = env.get('PYTHONPATH', '').split(os.pathsep)
    entries = without_legacy_path(entries, backend)
    if any(entries):
        env['PYTHONPATH'] = os.pathsep.join(entries)
    else:
        env.pop('PYTHONPATH', None)
    for key in ('DEMO_TOKEN_01', 'DEMO_TOKEN_02'):
        if not env.get(key):
            env[key] = secrets.token_urlsafe(32)
    # v3 TASK 0: an empty DATABASE_URL with DB_* set (RDS tunnel) connects every catalog path to that DB.
    from app.core.db_settings import fill_database_url
    fill_database_url(env)
    if env['DEMO_TOKEN_01'] == env['DEMO_TOKEN_02']:
        raise ValueError('DISTINCT_DEVELOPMENT_TOKENS_REQUIRED')
    if vision_model:
        env['RECOGNITION_VISION_MODEL'] = vision_model
    if video_model:
        env['REFERENCE_VIDEO_MODEL'] = video_model
    return env


def prepare_playground(backend):
    # Streamlit can rerun with modules from a previous run. Removing a path must
    # never attempt to unload an already loaded native driver or its DLLs.
    legacy = (Path(backend) / '.local/planning-deps').resolve()
    loaded = sys.modules.get('psycopg')
    origin = getattr(loaded, '__file__', None)
    restart = bool(origin and Path(origin).resolve().is_relative_to(legacy))
    cleaned = without_legacy_path(sys.path, backend)
    removed = cleaned != sys.path
    sys.path[:] = cleaned
    dotenv.load_dotenv(Path(backend) / '.env', override=False)
    env = child_environment(backend, load_file=False)
    # Only development prerequisites/PYTHONPATH are initialized here. Existing
    # API keys, DB settings and explicitly configured model IDs are unchanged.
    for key in ('DEMO_TOKEN_01', 'DEMO_TOKEN_02', 'DATABASE_URL'):
        if not os.getenv(key) and env.get(key):
            os.environ[key] = env[key]
    if 'PYTHONPATH' in env:
        os.environ['PYTHONPATH'] = env['PYTHONPATH']
    else:
        os.environ.pop('PYTHONPATH', None)
    return {'removed_legacy_path': removed, 'restart_required': restart}
