from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.core import config
from app.repositories import preparation_help as repository
from app.services import preparation_help as service


@pytest.mark.parametrize("text,expected", [
    ("감자를 깍뚝썰어 주세요", ["dice"]),
    ("감자를 깍둑 모양으로 썬다", ["dice"]),
    ("양파는 채 썰고 대파는 송송 썬다", ["julienne", "round"]),
    ("마늘을 다져 주세요", ["mince"]),
    ("고추를 어슷하게 썰어요", ["diagonal"]),
    ("마늘은 편으로 썬다", ["thin_slice"]),
    ("무는 나박하게 썬다", ["flat_square"]),
    ("호박을 반달 모양으로 썰어요", ["half_moon"]),
    ("오이를 돌려깍아 주세요", ["rotary_peel"]),
    ("야채 썰어 주세요", ["slice"]),
    ("고기를 볶아 주세요", []),
    ("다진 마늘을 넣으세요", []),
    ("채 썰지 말고 깍둑썰어 주세요", ["dice"]),
    ("양파를 썰지 마세요", []),
])
def test_detect_only_requested_methods(text, expected):
    assert [hit["help_id"] for hit in service.detect(text)] == expected


def row(help_id="dice", status="draft", version=1):
    return dict(help_id=help_id, version=version, category="technique", title="깍둑썰기",
                aliases=[], description="정육면체 모양", steps=["일정하게 썰어요"],
                tips=[{"label": "원샷 TIP!", "text": "크기를 맞춰요"}],
                image_refs=[], source={"rights_status": "unconfirmed"}, status=status)


@pytest.fixture
def client(monkeypatch):
    main.app.dependency_overrides[main.owner] = lambda: "test-user"
    monkeypatch.setattr(config, "ENV", "test")
    # No background worker/Redis is needed for these read-only routes.
    api = TestClient(main.app, raise_server_exceptions=False)
    yield api
    api.close()
    main.app.dependency_overrides.clear()


def test_resolve_dedup_keeps_occurrences(client, monkeypatch):
    find = Mock(return_value={"dice": row()})
    monkeypatch.setattr(repository, "find", find)
    result = client.get("/v1/preparation-help", params={"q": "깍둑썰고 깍뚝썰어요", "include_draft": True})
    assert result.status_code == 200
    data = result.json()
    assert len(data["matches"]) == 2 and len(data["items"]) == 1
    assert data["items"][0]["tips"][0]["label"] == "원샷 TIP!"
    assert find.call_args.kwargs == {"include_draft": True}


def test_preview_default_validation_and_production_guard(client, monkeypatch):
    find = Mock(return_value={})
    monkeypatch.setattr(repository, "find", find)
    assert client.get("/v1/preparation-help/dice").status_code == 404
    assert find.call_args.kwargs == {"include_draft": False}
    assert client.get("/v1/preparation-help", params={"q": ""}).status_code == 422
    monkeypatch.setattr(config, "ENV", "production")
    find.reset_mock()
    assert client.get("/v1/preparation-help/dice?include_draft=true").status_code == 403
    find.assert_not_called()


def test_authentication_and_storage_failure(client):
    main.app.dependency_overrides.clear()
    assert client.get("/v1/preparation-help/dice").status_code == 401
    main.app.dependency_overrides[main.owner] = lambda: "test-user"
    assert client.get("/v1/preparation-help/dice").status_code == 503


def test_repository_parameterizes_ids_and_published_filter(monkeypatch):
    from contextlib import contextmanager
    conn = Mock()
    conn.execute.return_value.fetchall.return_value = [row(status="published")]

    @contextmanager
    def connection():
        yield conn

    monkeypatch.setattr(repository, "read_catalog", connection)
    assert repository.find(["dice"])["dice"]["status"] == "published"
    sql, params = conn.execute.call_args.args
    assert "DISTINCT ON" in sql and params == (["dice"], ["published"])


def test_shared_dev_server_shows_drafts_for_the_demo(client, monkeypatch):
    find = Mock(return_value={})
    monkeypatch.setattr(repository, "find", find)
    monkeypatch.setattr(config, "ENV", "dev")
    response = client.get("/v1/preparation-help", params={"q": "깍둑썰기", "include_draft": True})
    assert response.status_code == 200 and response.json()["preview"] is True
    assert find.call_args.kwargs == {"include_draft": True}


def test_production_does_not_preview_drafts(client, monkeypatch):
    find = Mock(return_value={})
    monkeypatch.setattr(repository, "find", find)
    monkeypatch.setattr(config, "ENV", "prod")
    response = client.get("/v1/preparation-help", params={"q": "깍둑썰기", "include_draft": True})
    assert response.status_code == 403 and response.json()["error"]["code"] == "PREPARATION_PREVIEW_DISABLED"
    find.assert_not_called()
    assert client.get("/v1/preparation-help", params={"q": "깍둑썰기"}).status_code == 200
