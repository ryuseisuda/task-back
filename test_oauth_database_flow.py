import asyncio
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

import api_server
from api_server import OrganizeAsTaskRequest
from notion_db_creator import NotionDatabaseCreator


class _FakeResponse:
    def __init__(self, status_code=200, data=None, text=""):
        self.status_code = status_code
        self._data = data or {}
        self.text = text

    def json(self):
        return self._data


class _FakeRequest:
    def __init__(self, headers=None, body=None):
        self.headers = headers or {}
        self._body = body or {}

    async def json(self):
        return self._body


class NotionDatabaseCreatorPayloadTests(unittest.TestCase):
    @patch("notion_db_creator.requests.post")
    def test_create_task_database_relation_payload_has_single_property(self, mock_post):
        # parent page creation, then database creation
        mock_post.side_effect = [
            _FakeResponse(200, {"id": "parent-page-id"}),
            _FakeResponse(200, {"id": "task-db-id"}),
        ]

        creator = NotionDatabaseCreator("dummy-token")
        creator.create_task_database(project_db_id="project-db-id")

        db_payload = mock_post.call_args_list[1].kwargs["json"]
        relation_payload = db_payload["properties"]["プロジェクト"]["relation"]

        self.assertEqual(relation_payload["database_id"], "project-db-id")
        self.assertIn("single_property", relation_payload)

    @patch("notion_db_creator.requests.patch")
    def test_add_task_relation_payload_has_single_property(self, mock_patch):
        mock_patch.return_value = _FakeResponse(200, {})

        creator = NotionDatabaseCreator("dummy-token")
        ok = creator._add_task_relation_to_project("project-db-id", "task-db-id")

        self.assertTrue(ok)
        payload = mock_patch.call_args.kwargs["json"]
        relation_payload = payload["properties"]["タスク"]["relation"]
        self.assertEqual(relation_payload["database_id"], "task-db-id")
        self.assertIn("single_property", relation_payload)

    @patch("notion_db_creator.requests.post")
    def test_create_inbox_database_has_expected_status_options(self, mock_post):
        # parent page creation, then database creation
        mock_post.side_effect = [
            _FakeResponse(200, {"id": "parent-page-id"}),
            _FakeResponse(200, {"id": "inbox-db-id"}),
        ]

        creator = NotionDatabaseCreator("dummy-token")
        creator.create_inbox_database()

        db_payload = mock_post.call_args_list[1].kwargs["json"]
        status_options = db_payload["properties"]["ステータス"]["status"]["options"]
        option_names = [opt["name"] for opt in status_options]
        self.assertEqual(option_names, ["未仕訳", "完了"])


class OAuthFlowBehaviorTests(unittest.TestCase):
    @patch("api_server.NotionOAuthHandler")
    @patch("notion_db_creator.NotionDatabaseCreator")
    def test_create_and_persist_user_databases_requires_non_null_ids(
        self, mock_creator_cls, mock_handler_cls
    ):
        mock_creator = mock_creator_cls.return_value
        mock_creator.create_user_databases.return_value = {
            "tasks": "t1",
            "projects": "p1",
            "inbox": None,
        }

        with self.assertRaises(Exception):
            api_server.create_and_persist_user_databases("user-1", "token-1")

        mock_handler_cls.return_value.update_database_ids.assert_not_called()

    @patch("api_server.create_and_persist_user_databases", side_effect=Exception("db create failed"))
    @patch("api_server.NotionOAuthHandler")
    def test_notion_callback_returns_error_redirect_when_db_creation_fails(
        self, mock_handler_cls, _mock_create
    ):
        mock_handler = mock_handler_cls.return_value
        mock_handler.exchange_code_for_token.return_value = {
            "access_token": "token",
            "workspace_id": "ws1",
            "workspace_name": "ws",
            "workspace_icon": None,
            "bot_id": "bot",
            "owner": {},
            "duplicated_template_id": None,
            "expires_at": None,
        }

        response = asyncio.run(api_server.notion_callback(code="c1", state="s1:user-1"))
        location = response.headers.get("location", "")

        self.assertIn("notion=error", location)
        self.assertIn("db create failed", unquote(location))

    @patch("api_server.ensure_user_inbox_database_id")
    @patch("api_server.GoogleOAuthHandler")
    @patch("api_server.NotionOAuthHandler")
    @patch("api_server.get_user_id_from_request", return_value="user-1")
    def test_auth_status_auto_creates_inbox_when_missing(
        self,
        _mock_user,
        mock_notion_cls,
        mock_google_cls,
        mock_ensure_inbox,
    ):
        notion_handler = mock_notion_cls.return_value
        notion_handler.get_token.side_effect = [
            {
                "workspace_name": "MyWS",
                "task_database_id": "task-db",
                "project_database_id": "project-db",
                "inbox_database_id": None,
            },
            {
                "workspace_name": "MyWS",
                "task_database_id": "task-db",
                "project_database_id": "project-db",
                "inbox_database_id": "inbox-db",
            },
        ]
        mock_google_cls.return_value.get_token.return_value = None
        mock_ensure_inbox.return_value = "inbox-db"

        request = _FakeRequest(headers={"Authorization": "Bearer token"})
        response = asyncio.run(api_server.auth_status(request))

        self.assertTrue(response["notion"]["connected"])
        self.assertEqual(response["notion"]["inbox_database_id"], "inbox-db")
        mock_ensure_inbox.assert_called_once_with("user-1")

    @patch("api_server.get_user_notion_client")
    @patch("api_server.ensure_user_inbox_database_id", return_value="inbox-db")
    @patch("api_server.get_user_id_from_request", return_value="user-1")
    def test_inbox_add_auto_creates_inbox_when_missing(
        self,
        _mock_user,
        mock_ensure_inbox,
        mock_get_notion_client,
    ):
        notion = MagicMock()
        notion.pages.create.return_value = {"id": "page-1", "url": "https://notion.so/p1"}
        mock_get_notion_client.return_value = notion

        request = _FakeRequest(
            headers={"Authorization": "Bearer token"},
            body={"title": "Inbox title", "detail": "memo"},
        )
        response = asyncio.run(api_server.add_inbox_item(request))

        self.assertTrue(response["success"])
        mock_ensure_inbox.assert_called_once_with("user-1")
        notion.pages.create.assert_called_once()
        properties = notion.pages.create.call_args.kwargs["properties"]
        self.assertEqual(properties["ステータス"]["status"]["name"], "未仕訳")

    @patch("api_server.get_user_notion_client")
    @patch("api_server.get_user_database_id", return_value="task-db")
    @patch("api_server.get_user_id_from_request", return_value="user-1")
    def test_organize_as_task_marks_inbox_complete(
        self,
        _mock_user,
        _mock_get_db,
        mock_get_notion_client,
    ):
        notion = MagicMock()
        notion.pages.retrieve.return_value = {
            "properties": {"名前": {"title": [{"plain_text": "InboxItem"}]}}
        }
        mock_get_notion_client.return_value = notion

        payload = OrganizeAsTaskRequest(
            inbox_item_id="inbox-page-1",
            task_type="作業",
            priority="中",
            min=30,
            deadline=None,
        )
        request = _FakeRequest(headers={"Authorization": "Bearer token"})
        response = asyncio.run(api_server.organize_as_task(request, payload))

        self.assertTrue(response["success"])
        first_update = notion.pages.update.call_args_list[0].kwargs
        self.assertEqual(first_update["page_id"], "inbox-page-1")
        self.assertEqual(first_update["properties"]["ステータス"]["status"]["name"], "完了")


if __name__ == "__main__":
    unittest.main()
