"""Regression tests for bugs found while making CI (ruff/mypy, Python 3.10+) green."""

import argparse
import json
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from md2cf.api.confluence import ConfluenceClient
from md2cf.api.jira import JiraClient
from md2cf.cli import jira_create_command
from md2cf.converter import MarkdownToJira
from md2cf.rest_api import app


def _confluence_client() -> tuple[ConfluenceClient, MagicMock]:
    with patch("md2cf.api.confluence.Confluence") as cls:
        lib = MagicMock()
        cls.return_value = lib
        return ConfluenceClient(url="https://cf.example.com", token="t"), lib


def test_search_pages_builds_cql_without_312_only_syntax() -> None:
    client, lib = _confluence_client()
    lib.cql.return_value = {"results": []}

    client.search_pages('Release "2"', space="DEMO")
    cql = lib.cql.call_args.kwargs.get("cql") or lib.cql.call_args.args[0]
    assert cql.startswith("type=page")
    assert 'title ~ "Release \\"2\\""' in cql
    assert 'text ~ "Release \\"2\\"*"' in cql
    assert "id =" not in cql
    assert 'space="DEMO"' in cql

    client.search_pages("12345")
    cql = lib.cql.call_args.kwargs.get("cql") or lib.cql.call_args.args[0]
    assert "OR id = 12345)" in cql


def test_delete_attachment_deletes_by_content_id() -> None:
    client, lib = _confluence_client()
    client.delete_attachment("123", "att456")
    lib.remove_content.assert_called_once_with("att456")
    lib.delete_attachment.assert_not_called()


def test_jira_issue_types_and_priorities_use_existing_library_methods() -> None:
    with patch("md2cf.api.jira.Jira") as cls:
        lib = MagicMock(spec=["get_issue_types", "get_all_priorities"])
        cls.return_value = lib
        lib.get_issue_types.return_value = [{"name": "Task"}]
        lib.get_all_priorities.return_value = [{"name": "High"}]
        client = JiraClient(url="https://jira.example.com", token="t")
        assert client.get_issue_types() == [{"name": "Task"}]
        assert client.get_priorities() == [{"name": "High"}]


def _jira_args(**overrides: object) -> argparse.Namespace:
    args = argparse.Namespace(
        jira_url="https://jira.example.com", jira_token="t", project="DEMO",
        summary="Sum", description="**bold**", issue_type="Bug", priority="High",
        assignee="jdoe", labels="a,b", custom_fields='{"customfield_1": "x"}',
        cloud=False, no_verify_ssl=False,
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


def test_jira_create_command_passes_fields_dict() -> None:
    with patch("md2cf.cli.JiraClient") as cls:
        client = MagicMock()
        cls.return_value = client
        client.create_issue.return_value = {"key": "DEMO-1", "id": "1"}

        assert jira_create_command(_jira_args()) == 0

        kwargs = client.create_issue.call_args.kwargs
        assert kwargs["project"] == "DEMO"
        assert json.loads(kwargs["issue_type"]) == {"name": "Bug"}
        assert kwargs["fields"] == {
            "description": "**bold**",
            "priority": {"name": "High"},
            "assignee": {"name": "jdoe"},
            "labels": ["a", "b"],
            "customfield_1": "x",
        }


def test_jira_create_command_accepts_issue_type_json_and_cloud_assignee() -> None:
    with patch("md2cf.cli.JiraClient") as cls:
        client = MagicMock()
        cls.return_value = client
        client.create_issue.return_value = {"key": "DEMO-2", "id": "2"}

        args = _jira_args(issue_type='{"id": "10001"}', cloud=True, assignee="acc-1")
        assert jira_create_command(args) == 0

        kwargs = client.create_issue.call_args.kwargs
        assert kwargs["issue_type"] == '{"id": "10001"}'
        assert kwargs["fields"]["assignee"] == {"accountId": "acc-1"}


def test_jira_renderer_replaces_leftover_list_markers() -> None:
    out = MarkdownToJira().convert("- one\n- two\n\n- [ ] task")
    assert "@JIRA_LI@" not in out


@patch("md2cf.rest_api.ConfluenceClient")
def test_publish_attachment_filename_cannot_escape_temp_dir(mock_cls: MagicMock) -> None:
    client = MagicMock()
    mock_cls.return_value = client
    client.get_space.return_value = {"key": "DEMO"}
    client.get_page_by_title.return_value = None
    page = {"id": "1", "title": "T", "space": {"key": "DEMO"}, "version": {"number": 1}}
    client.create_or_update_page.return_value = page
    client.get_page_by_id.return_value = page
    client.get_page_url.return_value = "https://cf.example.com/p/1"

    response = TestClient(app).post(
        "/publish",
        data={"markdown": "# T", "confluence_url": "https://cf.example.com", "token": "t",
              "space": "DEMO", "title": "T", "add_info_panel": "false"},
        files={"attachments": ("../../escape.txt", BytesIO(b"x"), "text/plain")},
    )

    assert response.status_code == 201, response.text
    uploaded = Path(client.attach_file.call_args.kwargs["file_path"])
    assert uploaded.name == "escape.txt"
    assert ".." not in uploaded.parts
    assert uploaded.parent.name.startswith("tmp")
