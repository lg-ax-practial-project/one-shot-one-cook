from copy import deepcopy
import pytest

from agent.planning.repository import FixtureRecipeRepository


@pytest.fixture(autouse=True)
def isolate_developer_dotenv(monkeypatch):
    """Streamlit/CLI entrypoints load backend/.env; unit tests must not see local keys or models."""
    import dotenv
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: False)


@pytest.fixture
def request_data():
    return {"recipe_ids": ["fixture-prep-a", "fixture-prep-b"], "servings": 4,
            "preferences": {}, "appliance_ids": []}


@pytest.fixture
def repo():
    return FixtureRecipeRepository()


class MemoryRepository:
    def __init__(self, curated, originals=None, mode="live"):
        self.data_mode = mode
        self.curated = curated
        self.originals = originals if originals is not None else curated

    def get_curated(self, rid):
        return deepcopy(self.curated.get(rid))

    def get_original(self, rid):
        return deepcopy(self.originals.get(rid))


@pytest.fixture
def live_recipe(repo):
    raw = repo.get_curated("fixture-prep-a")
    raw["source"]["kind"] = "team_curated"
    return raw


@pytest.fixture
def memory_repository():
    return MemoryRepository
