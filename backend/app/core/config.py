import os
from pathlib import Path

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
# Switch the API and workers together only after migrating the runtime data.
RECORDS_BACKEND = os.getenv("RECORDS_BACKEND", "sqlite")
if RECORDS_BACKEND not in {"sqlite", "postgresql"}:
    raise ValueError("Unknown RECORDS_BACKEND")
DATA = Path(os.getenv("DATA_DIR", ".local"))
BROKER = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
AGENT = os.getenv("AGENT_MODULE", "app.services.fixture_agent")
INGREDIENT_RECOGNITION_ENABLED = bool(os.getenv("RECOGNITION_VISION_PROVIDER", "").strip())
ENV = os.getenv("APP_ENV", "local")
# Read-only Agent menu plan preview (DB first, external web recipe fallback). Off unless enabled.
AGENT_MENU_PLANNING = os.getenv("AGENT_MENU_PLANNING", "").strip() == "1"
PLANNING_FIXTURE = ENV in {"local", "test"} and os.getenv("PLANNING_FIXTURE") == "1"
DETAILED_PLANNING_ENABLED = os.getenv("DETAILED_PLANNING_ENABLED") == "1"
# Start Agent Cooking on a detailed READY plan whose policy the Agent accepts. Off unless enabled.
AGENT_COOKING_ENABLED = os.getenv("AGENT_COOKING_ENABLED") == "1"
# Analyse a shared YouTube link with Gemini and look up same-identity DB menus. Off unless enabled.
# The single link flag; LINK_RECOGNITION_ENABLED (PR #129, never deployed) is retired, not aliased.
VIDEO_LINK_RECOGNITION_ENABLED = os.getenv("VIDEO_LINK_RECOGNITION_ENABLED") == "1"
# Natural-language menu input through the Recognition TEXT route. Off unless enabled.
TEXT_RECOGNITION_ENABLED = os.getenv("TEXT_RECOGNITION_ENABLED") == "1"
GUEST_DAILY_LIMIT = int(os.getenv("GUEST_DAILY_LIMIT", "0"))
GUEST_TTL_SECONDS = int(os.getenv("GUEST_TTL_SECONDS", "3600"))
if GUEST_DAILY_LIMIT < 0 or not 1 <= GUEST_TTL_SECONDS <= 86400:
    raise ValueError("Invalid guest token limit or lifetime")
TOKENS = {
    os.getenv("DEMO_TOKEN_01", ""): "user_demo_01",
    os.getenv("DEMO_TOKEN_02", ""): "user_demo_02",
}
TOKENS.pop("", None)
if ENV not in {"local", "development", "dev", "test"} or len(TOKENS) != 2:
    raise RuntimeError("Local integration stack needs two distinct development tokens.")

# Google web sign-in; disabled until client and a private JWT signing key are configured.
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
APP_JWT_SECRET = os.getenv("APP_JWT_SECRET", "")

KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY", "").strip()
KAKAO_CLIENT_SECRET = os.getenv("KAKAO_CLIENT_SECRET", "").strip()
KAKAO_REDIRECT_URI = os.getenv("KAKAO_REDIRECT_URI", "").strip()

GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "").strip()

# Explicit local-only shared-PAT demo lookup, off by default.
LOCAL_THINQ_DEMO_ENABLED = os.getenv("LOCAL_THINQ_DEMO_ENABLED") == "1"
THINQ_PAT = os.getenv("THINQ_PAT", "").strip()
THINQ_CLIENT_ID = os.getenv("THINQ_CLIENT_ID", "").strip()
THINQ_API_KEY = os.getenv("THINQ_API_KEY", "").strip()

# Explicit opt-in for shared-PAT lookup during eligible demo member sign-in.
THINQ_LOGIN_SYNC_ENABLED = os.getenv("THINQ_LOGIN_SYNC_ENABLED") == "1"
