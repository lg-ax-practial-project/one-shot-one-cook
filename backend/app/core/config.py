import os
from pathlib import Path

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
DATA = Path(os.getenv("DATA_DIR", ".local"))
BROKER = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
AGENT = os.getenv("AGENT_MODULE", "app.services.fixture_agent")
ENV = os.getenv("APP_ENV", "local")
TOKENS = {
    os.getenv("DEMO_TOKEN_01", ""): "user_demo_01",
    os.getenv("DEMO_TOKEN_02", ""): "user_demo_02",
}
TOKENS.pop("", None)
if ENV not in {"local", "development", "dev", "test"} or len(TOKENS) != 2:
    raise RuntimeError("Local integration stack needs two distinct development tokens.")
