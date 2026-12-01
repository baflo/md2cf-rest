"""Tests for /publish: update by page_id, optimistic locking and error mapping."""

from unittest.mock import MagicMock, patch

import pytest
import requests
from atlassian.errors import ApiError
from fastapi.testclient import TestClient

from md2cf.rest_api import app

TOKEN = "super-secret-token-123"
FORM = {
    "markdown": "# Notes\n\nupdated",
    "confluence_url": "https://confluence.example.com",
    "token": TOKEN,
    "space": "DEMO",
    "title": "Renamed task",
    "add_info_panel": "false",
}


@pytest.fixture
def client():
    return TestClient(app)


def _page(version=2, title="Renamed task"):
    return {
        "id": "4711",
        "title": title,
        "space": {"key": "DEMO"},
        "version": {"number": version, "when": "2026-01-01T00:00:00Z", "by": {"displayName": "x"}},
    }


@pytest.fixture
def cf():
    with patch("md2cf.rest_api.ConfluenceClient") as cls:
        mock = MagicMock()
        cls.return_value = mock
        mock.get_space.return_value = {"key": "DEMO"}
        mock.get_page_url.return_value = "https://confluence.example.com/pages/4711"
        yield mock


def test_page_id_updates_that_page_and_renames_it(client, cf):
    cf.get_page_by_id.side_effect = [_page(1, "Old title"), _page(2)]
    cf.update_page.return_value = _page(2)

    r = client.post("/publish", data={**FORM, "page_id": "4711", "expected_version": "1"})

    assert r.status_code == 201, r.text
    assert r.json()["page_id"] == "4711"
    assert r.json()["version"] == 2
    cf.get_page_by_title.assert_not_called()
    cf.create_or_update_page.assert_not_called()
    kwargs = cf.update_page.call_args.kwargs
    assert kwargs["page_id"] == "4711"
    assert kwargs["title"] == "Renamed task"


def test_without_page_id_title_lookup_is_unchanged(client, cf):
    cf.get_page_by_title.return_value = None
    cf.create_or_update_page.return_value = _page(1)
    cf.get_page_by_id.return_value = _page(1)

    r = client.post("/publish", data=FORM)

    assert r.status_code == 201, r.text
    cf.get_page_by_title.assert_called_once()
    cf.create_or_update_page.assert_called_once()


def test_deleted_page_returns_page_not_found(client, cf):
    cf.get_page_by_id.side_effect = ApiError("There is no content with the given id")

    r = client.post("/publish", data={**FORM, "page_id": "4711"})

    assert r.status_code == 404
    assert r.json()["code"] == "page_not_found"
    cf.update_page.assert_not_called()


def test_version_conflict_when_edited_in_confluence(client, cf):
    cf.get_page_by_id.return_value = _page(5)

    r = client.post("/publish", data={**FORM, "page_id": "4711", "expected_version": "3"})

    assert r.status_code == 409
    assert r.json()["code"] == "version_conflict"
    assert r.json()["current_version"] == 5
    cf.update_page.assert_not_called()


def test_unknown_space_is_404_not_500(client, cf):
    cf.get_space.side_effect = ApiError("There is no space with the given key")

    r = client.post("/publish", data=FORM)

    assert r.status_code == 404
    assert r.json()["code"] == "space_not_found"


def test_expired_token_is_401_and_token_is_not_echoed(client, cf):
    resp = requests.Response()
    resp.status_code = 401
    cf.get_space.side_effect = requests.HTTPError(
        f"401 Unauthorized for token {TOKEN}", response=resp
    )

    r = client.post("/publish", data=FORM)

    assert r.status_code == 401
    assert r.json()["code"] == "auth_failed"
    assert TOKEN not in r.text


def test_unreachable_confluence_is_502(client, cf):
    cf.get_space.side_effect = requests.ConnectionError("Connection refused")

    r = client.post("/publish", data=FORM)

    assert r.status_code == 502
    assert r.json()["code"] == "confluence_unreachable"


def test_generic_error_redacts_token(client, cf):
    cf.get_page_by_title.side_effect = RuntimeError(f"boom {TOKEN}")

    r = client.post("/publish", data=FORM)

    assert r.status_code == 500
    assert TOKEN not in r.text
