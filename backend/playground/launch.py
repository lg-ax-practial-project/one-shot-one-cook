"""Run with backend/.venv Python; isolate the obsolete dependency overlay in child processes."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--port', type=int, default=8501)
    parser.add_argument('--vision-model')
    parser.add_argument('--video-model')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('invalid port')
    expected = BACKEND / '.venv/Scripts/python.exe' if os.name == 'nt' else BACKEND / '.venv/bin/python'
    if Path(sys.executable).resolve() != expected.resolve():
        parser.error('Use backend/.venv Python to run playground/launch.py')
    try:
        env = child_environment(BACKEND, vision_model=args.vision_model, video_model=args.video_model)
    except ValueError as exc:
        parser.error(str(exc))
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
