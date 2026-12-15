"""Run with backend/.venv Python; isolate the obsolete dependency overlay in child processes."""
import argparse
from pathlib import Path
import subprocess
import sys

import dotenv

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
from playground.bootstrap import child_environment


CHECK = '''
import json,importlib.util
from importlib.metadata import version
required=['psycopg','streamlit','dotenv','langgraph','openai','tavily','PIL']
missing=[name for name in required if importlib.util.find_spec(name) is None]
if missing:
 print(json.dumps({'error':'MISSING_DEVELOPMENT_DEPENDENCIES','packages':missing}));raise SystemExit(1)
import psycopg
from app.core import config
print(json.dumps({'status':'OK','psycopg':psycopg.__version__,'driver_impl':psycopg.pq.__impl__,
 'libpq':psycopg.pq.version(),'streamlit':version('streamlit'),'development_configuration':'ready'}))
'''


def uses_backend_venv(prefix):
    """backend/.venv of this checkout or of the main checkout when run from a worktree.

    Uses the interpreter prefix (the venv folder), not the executable path: on Linux and macOS the venv
    python is a symlink to the system interpreter, so resolving the executable left the venv."""
    venv = Path(prefix).resolve()
    return venv.name == '.venv' and venv.parent.name == 'backend'


def normalize_model_names(env):
    """Some local settings hold a display name ("Gpt 6.1 Terra"); APIs need the model ID form."""
    for key in ('RECOGNITION_LLM_MODEL', 'PLANNING_LLM_MODEL', 'COOKING_LLM_MODEL'):
        value = (env.get(key) or '').strip()
        if ' ' in value:
            env[key] = '-'.join(value.lower().split())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--port', type=int, default=8501)
    parser.add_argument('--vision-model')
    parser.add_argument('--video-model')
    parser.add_argument('--env-file', type=Path, help='read-only settings file for a worktree without backend/.env')
    parser.add_argument('--run-dir', type=Path, default=BACKEND / '.local/streamlit-playground',
                        help='this playground\'s own run records and uploaded test photos')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('invalid port')
    if not uses_backend_venv(sys.prefix):
        parser.error('Use backend/.venv Python to run playground/launch.py')
    try:
        env = child_environment(BACKEND, vision_model=args.vision_model, video_model=args.video_model)
    except ValueError as exc:
        parser.error(str(exc))
    if args.env_file:
        if not args.env_file.is_file():
            parser.error('env file not found')
        # Values already in the environment win; the file is only read, never written or copied.
        for key, value in dotenv.dotenv_values(args.env_file).items():
            if value is not None and not env.get(key):
                env[key] = value
    from playground.env_check import lines, report
    # Hotfix v4 T1: checked on the values as written (before the display-name fix-up below); never blocks a run.
    print('\n'.join(lines(report(env))))
    normalize_model_names(env)
    env.setdefault('PLAYGROUND_RUN_DIR', str(args.run_dir / 'runs'))
    env.setdefault('PLAYGROUND_IMAGE_DIR', str(args.run_dir / 'images'))
    check = subprocess.run([sys.executable, '-c', CHECK], cwd=BACKEND, env=env)
    if check.returncode or args.check:
        if check.returncode:
            print('Install declared dependencies: uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt')
        return check.returncode
    return subprocess.call([sys.executable, '-m', 'streamlit', 'run', 'playground/main.py',
        '--server.address', '127.0.0.1', '--server.port', str(args.port), '--server.headless', 'true',
        '--browser.gatherUsageStats', 'false'], cwd=BACKEND, env=env)


if __name__ == '__main__':
    raise SystemExit(main())
