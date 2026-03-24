"""
FastAPIサーバー - Notionデータを取得してJSONで返す
"""

import os
import datetime
import logging
import requests
import secrets
from typing import List, Dict, Any, Optional, Tuple
from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.requests import Request
from notion_client import Client
from dotenv import load_dotenv
from pydantic import BaseModel
from oauth_handler import NotionOAuthHandler, GoogleOAuthHandler
from auth_utils import get_user_id_from_request

# ログ設定
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# .envファイルのパスを明示的に指定
DOTENV_PATH = os.path.join(os.path.dirname(__file__), '.env')
load_dotenv(DOTENV_PATH)

# 日本時間（UTC+9）
JST = datetime.timezone(datetime.timedelta(hours=9))

# 1日の稼働時間設定
DAILY_WORK_HOURS = {
    "morning": {"start": datetime.time(7, 0), "end": datetime.time(12, 0), "hours": 5},
    "afternoon": {"start": datetime.time(13, 0), "end": datetime.time(18, 0), "hours": 5},
    "total_hours": 10
}

app = FastAPI(title="GTD API")

# CORS設定
# - デフォルトで localhost/127.0.0.1:3000 を許可
# - 開発時に 3001 など別ポートで起動しても通るよう regex を追加
# - 本番ドメインは FRONTEND_ORIGINS にカンマ区切りで追加可能
configured_origins = [
    origin.strip()
    for origin in os.getenv("FRONTEND_ORIGINS", "").split(",")
    if origin.strip()
]
default_origins = ["http://localhost:3000", "http://127.0.0.1:3000"]
allow_origins = list(dict.fromkeys(default_origins + configured_origins))

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check():
    """Health check endpoint for deploy platforms."""
    return {"ok": True}


def get_user_notion_client(user_id: str) -> Client:
    """
    Get user's Notion client with OAuth token

    Args:
        user_id: User ID from JWT

    Returns:
        Notion Client configured with user's OAuth token
    """
    notion_handler = NotionOAuthHandler()
    token = notion_handler.get_token(user_id)

    if not token:
        raise Exception("Notion not connected")

    access_token = token['access_token']
    return Client(auth=access_token)


def create_and_persist_user_databases(user_id: str, access_token: str) -> Dict[str, str]:
    """
    Create a fresh Task/Project/Inbox DB set and persist IDs to oauth_tokens.
    Raises on any failure so OAuth flow can return explicit error.
    """
    from notion_db_creator import NotionDatabaseCreator

    creator = NotionDatabaseCreator(access_token)
    database_ids = creator.create_user_databases()  # {"tasks": "...", "projects": "...", "inbox": "..."}

    task_db_id = database_ids.get("tasks")
    project_db_id = database_ids.get("projects")
    inbox_db_id = database_ids.get("inbox")

    if not task_db_id or not project_db_id or not inbox_db_id:
        raise Exception(f"Created database IDs are invalid: {database_ids}")

    handler = NotionOAuthHandler()
    handler.update_database_ids(
        user_id=user_id,
        task_database_id=task_db_id,
        project_database_id=project_db_id,
        inbox_database_id=inbox_db_id
    )

    return database_ids


def ensure_user_inbox_database_id(user_id: str) -> str:
    """
    Ensure user's inbox database exists, creating and persisting it if missing.

    Returns:
        Inbox database ID
    """
    from notion_db_creator import NotionDatabaseCreator

    notion_handler = NotionOAuthHandler()
    token = notion_handler.get_token(user_id)
    if not token:
        raise Exception("Notion not connected")

    inbox_db_id = token.get("inbox_database_id")
    if inbox_db_id:
        return inbox_db_id

    task_db_id = token.get("task_database_id")
    project_db_id = token.get("project_database_id")
    access_token = token.get("access_token")

    if not task_db_id or not project_db_id or not access_token:
        raise Exception(
            f"Cannot auto-create inbox DB for user {user_id}: "
            f"missing task/project/access token"
        )

    creator = NotionDatabaseCreator(access_token)
    inbox_db = creator.create_inbox_database()
    created_inbox_id = inbox_db.get("id")
    if not created_inbox_id:
        raise Exception(f"Failed to create inbox DB for user {user_id}")

    notion_handler.update_database_ids(
        user_id=user_id,
        task_database_id=task_db_id,
        project_database_id=project_db_id,
        inbox_database_id=created_inbox_id
    )
    logger.info(f"Auto-created inbox database for user {user_id}: {created_inbox_id[:8]}...")
    return created_inbox_id


def get_user_database_id(user_id: str, database_type: str = "task") -> str:
    """
    Get user's database ID from oauth_tokens

    Args:
        user_id: User ID from JWT
        database_type: 'task', 'project', or 'inbox'

    Returns:
        Database ID

    Raises:
        Exception: If Notion not connected or database ID not found
    """
    notion_handler = NotionOAuthHandler()
    token = notion_handler.get_token(user_id)

    if not token:
        raise Exception("Notion not connected")

    if database_type == "task":
        database_id = token.get("task_database_id")
        if database_id:
            return database_id
        # No fallback - require user to reconnect to Notion
        raise Exception(
            f"User {user_id} has no task_database_id. "
            f"Please disconnect and reconnect to Notion in settings to create your databases."
        )
    elif database_type == "project":
        database_id = token.get("project_database_id")
        if database_id:
            return database_id
        # No fallback - require user to reconnect to Notion
        raise Exception(
            f"User {user_id} has no project_database_id. "
            f"Please disconnect and reconnect to Notion in settings to create your databases."
        )
    elif database_type == "inbox":
        database_id = token.get("inbox_database_id")
        if database_id:
            return database_id
        # No fallback to task DB. For existing users, this should be auto-created via
        # auth/status or /api/inbox/add. If still missing, ask reconnect.
        raise Exception(
            f"User {user_id} has no inbox_database_id. "
            f"Please open settings (or add inbox item) to auto-create Inbox DB, "
            f"or reconnect to Notion."
        )
    else:
        raise ValueError(f"Invalid database_type: {database_type}")


def get_google_calendar_events(start_date: datetime.date, end_date: datetime.date) -> List[Tuple[datetime.datetime, datetime.datetime]]:
    """
    Google Calendar から指定された期間の予定を取得する（ICAL URL 使用）
    """
    ical_url = os.getenv("GOOGLE_CALENDAR_ICAL_URL")

    if not ical_url:
        logger.warning("GOOGLE_CALENDAR_ICAL_URL not set")
        return []

    try:
        response = requests.get(ical_url)
        response.raise_for_status()

        # ICALファイルをパース（簡易版）
        from icalendar import Calendar
        calendar = Calendar.from_ical(response.text)
        events = []

        for component in calendar.walk():
            if component.name == "VEVENT":
                start = component.get('dtstart')
                end = component.get('dtend')

                if start and end:
                    if hasattr(start, 'dt'):
                        start_dt = start.dt
                    else:
                        start_dt = datetime.datetime.combine(start, datetime.time.min)

                    if hasattr(end, 'dt'):
                        end_dt = end.dt
                    else:
                        end_dt = datetime.datetime.combine(end, datetime.time.min)

                    # 終日の予定（VALUE=DATE）をスキップ
                    if isinstance(start_dt, datetime.date) and not isinstance(start_dt, datetime.datetime):
                        continue
                    if isinstance(end_dt, datetime.date) and not isinstance(end_dt, datetime.datetime):
                        continue

                    # タイムゾーン情報を削除
                    if start_dt.tzinfo is not None:
                        start_dt = start_dt.replace(tzinfo=None)
                    if end_dt.tzinfo is not None:
                        end_dt = end_dt.replace(tzinfo=None)

                    if start_dt.date() >= start_date and start_dt.date() <= end_date:
                        events.append((start_dt, end_dt))
                        logger.info(f"  Google Calendar event: {start_dt.strftime('%m/%d %H:%M')}-{end_dt.strftime('%H:%M')}")

        return events

    except Exception as e:
        logger.error(f"❌ Google Calendar の取得に失敗: {e}")
        return []


class Task(BaseModel):
    id: str
    name: str
    status: str
    priority: str
    deadline: Optional[str]
    estimate: float
    task_type: str
    scheduled: Optional[str]
    url: str
    project: Optional[str] = None
    project_id: Optional[str] = None


class InboxItem(BaseModel):
    id: str
    name: str
    url: str


class Project(BaseModel):
    id: str
    name: str
    deadline: Optional[str]
    is_someday: bool
    status: str
    url: str


class NotionData(BaseModel):
    tasks: List[Task]
    inbox: List[InboxItem]
    projects: List[Project] = []
    updated: str


class OrganizeAsTaskRequest(BaseModel):
    inbox_item_id: str
    task_type: Optional[str] = "カエル"
    priority: Optional[str] = "弱"
    min: Optional[int] = 30
    deadline: Optional[str] = None


class ProjectTask(BaseModel):
    name: str
    task_type: Optional[str] = "カエル"
    priority: Optional[str] = "弱"
    min: Optional[int] = 30
    deadline: Optional[str] = None


class OrganizeAsProjectRequest(BaseModel):
    inbox_item_id: str
    project_name: str
    tasks: List[ProjectTask]
    deadline: Optional[str] = None
    is_someday: Optional[bool] = False


def process_task(task: Dict[str, Any]) -> Task:
    """タスクデータを整形"""
    properties = task.get("properties", {})

    title_prop = properties.get("名前", properties.get("Name", {}))
    name = title_prop.get("title", [{}])[0].get("plain_text", "Unnamed")

    status_prop = properties.get("ステータス", {})
    if "status" in status_prop:
        status = status_prop.get("status", {}).get("name", "未着手")
    else:
        status = status_prop.get("select", {}).get("name", "未着手")

    priority = properties.get("優先度", {}).get("select", {}).get("name", "弱")

    deadline = None
    deadline_prop = properties.get("締切日", {})
    if deadline_prop.get("date"):
        deadline_str = deadline_prop["date"].get("start", "")
        if deadline_str:
            deadline = deadline_str.split('T')[0]

    estimate = properties.get("min", {}).get("number", 60)

    task_type = properties.get("タスクタイプ", {}).get("select", {}).get("name", "作業")

    scheduled = None
    scheduled_prop = properties.get("実行日時", {})
    if scheduled_prop.get("date"):
        scheduled = scheduled_prop["date"].get("start", "")

    # プロジェクト情報を取得（Rollupから直接取得）
    project = None
    project_rollup = properties.get("projectRollup", {})
    if project_rollup.get("rollup"):
        try:
            rollup_array = project_rollup["rollup"].get("array", [])
            if rollup_array and len(rollup_array) > 0:
                project = rollup_array[0].get("text", {}).get("content", "")
        except:
            pass

    # プロジェクトIDを取得（Relationから取得）
    project_id = None
    project_relation = properties.get("プロジェクト", {})
    if project_relation.get("relation"):
        try:
            relation_array = project_relation["relation"]
            if relation_array and len(relation_array) > 0:
                project_id = relation_array[0].get("id")
        except:
            pass

    return Task(
        id=task.get("id"),
        name=name,
        status=status,
        priority=priority,
        deadline=deadline,
        estimate=estimate,
        task_type=task_type,
        scheduled=scheduled,
        url=task.get("url", ""),
        project=project,
        project_id=project_id
    )


def process_inbox(item: Dict[str, Any]) -> InboxItem:
    """Inboxデータを整形"""
    properties = item.get("properties", {})

    title_prop = properties.get("名前", properties.get("Name", {}))
    name = title_prop.get("title", [{}])[0].get("plain_text", "Unnamed")

    return InboxItem(
        id=item.get("id"),
        name=name,
        url=item.get("url", "")
    )


async def fetch_all_tasks(database_id: str, user_id: str) -> List[Task]:
    """すべてのタスクを取得"""
    # Get user's Notion client
    notion = get_user_notion_client(user_id)

    tasks = []
    has_more = True
    start_cursor = None

    while has_more:
        response = notion.databases.query(
            database_id=database_id,
            start_cursor=start_cursor
        )
        tasks.extend([process_task(task) for task in response.get("results", [])])
        has_more = response.get("has_more", False)
        start_cursor = response.get("next_cursor")

    return tasks


async def fetch_all_inbox(database_id: str, user_id: str) -> List[InboxItem]:
    """Inboxアイテムを取得（旧ステータスとの互換あり）"""
    # Get user's Notion client
    notion = get_user_notion_client(user_id)

    if not database_id:
        return []

    items = []
    has_more = True
    start_cursor = None
    query_filter = None

    # DBごとに有効なステータス選択肢が違うため、存在するものだけでフィルタを組み立てる
    db = notion.databases.retrieve(database_id=database_id)
    status_options = (
        db.get("properties", {})
        .get("ステータス", {})
        .get("status", {})
        .get("options", [])
    )
    available_status_names = {opt.get("name") for opt in status_options if opt.get("name")}

    preferred_inbox_statuses = ["未仕訳", "To-do"]
    active_filters = [
        {
            "property": "ステータス",
            "status": {"equals": status_name}
        }
        for status_name in preferred_inbox_statuses
        if status_name in available_status_names
    ]
    if active_filters:
        query_filter = {"or": active_filters}

    while has_more:
        query_kwargs = {
            "database_id": database_id,
            "start_cursor": start_cursor
        }
        if query_filter:
            query_kwargs["filter"] = query_filter

        response = notion.databases.query(**query_kwargs)
        items.extend([process_inbox(item) for item in response.get("results", [])])
        has_more = response.get("has_more", False)
        start_cursor = response.get("next_cursor")

    return items


def process_project(project: Dict[str, Any]) -> Project:
    """プロジェクトデータを整形"""
    properties = project.get("properties", {})

    title_prop = properties.get("名前", properties.get("Name", {}))
    name = title_prop.get("title", [{}])[0].get("plain_text", "Unnamed")

    # 締切日
    deadline = None
    deadline_prop = properties.get("締切", properties.get("締切日", {}))
    if deadline_prop.get("date"):
        deadline_str = deadline_prop["date"].get("start", "")
        if deadline_str:
            deadline = deadline_str.split('T')[0]

    # ステータス
    status_prop = properties.get("ステータス", {})
    if "status" in status_prop:
        status = status_prop.get("status", {}).get("name", "未着手")
    else:
        status = status_prop.get("select", {}).get("name", "未着手")

    # いつかフラグ（チェックボックスがなくてもステータスで判定）
    is_someday = properties.get("いつか", {}).get("checkbox", False) or status == "いつか"

    return Project(
        id=project.get("id"),
        name=name,
        deadline=deadline,
        is_someday=is_someday,
        status=status,
        url=project.get("url", "")
    )


async def fetch_all_projects(database_id: str, user_id: str) -> List[Project]:
    """すべてのプロジェクトを取得"""
    # Get user's Notion client
    notion = get_user_notion_client(user_id)

    if not database_id:
        return []

    projects = []
    has_more = True
    start_cursor = None

    while has_more:
        response = notion.databases.query(
            database_id=database_id,
            start_cursor=start_cursor
        )
        projects.extend([process_project(proj) for proj in response.get("results", [])])
        has_more = response.get("has_more", False)
        start_cursor = response.get("next_cursor")

    return projects


def get_project_related_task_ids(notion: Client, task_db_id: str, project_id: str) -> List[str]:
    """指定プロジェクトに紐づくタスクIDを取得"""
    task_ids: List[str] = []
    has_more = True
    start_cursor = None

    while has_more:
        response = notion.databases.query(
            database_id=task_db_id,
            start_cursor=start_cursor,
            filter={
                "property": "プロジェクト",
                "relation": {
                    "contains": project_id
                }
            }
        )
        task_ids.extend([row.get("id") for row in response.get("results", []) if row.get("id")])
        has_more = response.get("has_more", False)
        start_cursor = response.get("next_cursor")

    return task_ids


@app.get("/api/task-options")
async def get_task_options(request: Request):
    """タスクの選択肢を取得"""
    try:
        # Get user ID from JWT
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's Notion client and database ID
        notion = get_user_notion_client(user_id)
        task_db_id = get_user_database_id(user_id, "task")

        db = notion.databases.retrieve(task_db_id)

        # タスクタイプの選択肢
        task_type_prop = db["properties"]["タスクタイプ"]
        task_types = [opt["name"] for opt in task_type_prop["select"]["options"]]

        # 優先度の選択肢
        priority_prop = db["properties"]["優先度"]
        priorities = [opt["name"] for opt in priority_prop["select"]["options"]]

        return {
            "task_types": task_types,
            "priorities": priorities,
            "min_options": [10, 15, 30, 45, 60, 90]
        }
    except Exception as e:
        logger.error(f"Error fetching task options: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to fetch task options: {str(e)}"}
        )


@app.get("/api/notion", response_model=NotionData)
async def get_notion_data(request: Request):
    """Notionデータを取得"""
    try:
        # Get user ID from JWT
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's database IDs
        task_db_id = get_user_database_id(user_id, "task")
        project_db_id = get_user_database_id(user_id, "project")
        inbox_db_id = ensure_user_inbox_database_id(user_id)

        logger.info(f"Fetching data for user {user_id}: task_db={task_db_id[:8]}..., project_db={project_db_id[:8]}...")

        tasks = await fetch_all_tasks(task_db_id, user_id)
        inbox = await fetch_all_inbox(inbox_db_id, user_id)
        projects = await fetch_all_projects(project_db_id, user_id)

        return NotionData(
            tasks=tasks,
            inbox=inbox,
            projects=projects,
            updated=datetime.datetime.now().isoformat()
        )

    except Exception as e:
        logger.error(f"Error fetching data: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to fetch data: {str(e)}"}
        )


@app.post("/api/organize/task")
async def organize_as_task(http_request: Request, request: OrganizeAsTaskRequest):
    """インボックスをタスクとして整理"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)
        if not user_id:
            return JSONResponse(status_code=401, content={"error": "Unauthorized"})

        # Get user's task database ID
        task_db_id = get_user_database_id(user_id, "task")

        # Get user's Notion client
        notion = get_user_notion_client(user_id)
        task_db_id = get_user_database_id(user_id, "task")

        logger.info(f"Organizing as task: {request.inbox_item_id}")

        # インボックスのステータスを完了に変更
        notion.pages.update(
            page_id=request.inbox_item_id,
            properties={
                "ステータス": {
                    "status": {
                        "name": "完了"
                    }
                }
            }
        )
        logger.info("Updated inbox status to complete")

        # タスクDBにコピーを作成
        inbox_page = notion.pages.retrieve(page_id=request.inbox_item_id)
        inbox_name = inbox_page["properties"]["名前"]["title"][0]["plain_text"]
        logger.info(f"Creating task: {inbox_name}")

        # 締切日のデフォルト値（5日後）
        deadline = request.deadline
        if not deadline:
            deadline_date = datetime.date.today() + datetime.timedelta(days=5)
            deadline = deadline_date.isoformat()

        # タスクプロパティを構築
        task_properties = {
            "名前": {
                "title": [
                    {"text": {"content": inbox_name}}
                ]
            },
            "ステータス": {
                "status": {
                    "name": "未着手"
                }
            },
            "優先度": {
                "select": {
                    "name": request.priority
                }
            },
            "タスクタイプ": {
                "select": {
                    "name": request.task_type
                }
            },
            "min": {
                "number": request.min
            }
        }

        # 締切日が指定されている場合のみ追加
        if deadline:
            task_properties["締切日"] = {
                "date": {
                    "start": deadline
                }
            }

        notion.pages.create(
            parent={"database_id": task_db_id},
            properties=task_properties
        )
        logger.info("Task created successfully")

        return {"success": True}

    except Exception as e:
        logger.error(f"Error organizing as task: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to organize as task: {str(e)}"}
        )


@app.post("/api/organize/project")
async def organize_as_project(http_request: Request, request: OrganizeAsProjectRequest):
    """インボックスをプロジェクトとして整理"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)
        if not user_id:
            return JSONResponse(status_code=401, content={"error": "Unauthorized"})

        # Get user's database IDs
        task_db_id = get_user_database_id(user_id, "task")
        project_db_id = get_user_database_id(user_id, "project")

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        logger.info(f"Organizing as project: {request.inbox_item_id}, {request.project_name}")

        # インボックスのステータスを完了に変更
        notion.pages.update(
            page_id=request.inbox_item_id,
            properties={
                "ステータス": {
                    "status": {
                        "name": "完了"
                    }
                }
            }
        )
        logger.info("Updated inbox status to complete")

        # プロジェクトDBにプロジェクトを作成
        project_properties = {
            "名前": {
                "title": [
                    {"text": {"content": request.project_name}}
                ]
            }
        }

        # ステータスを設定（いつかの場合）
        if request.is_someday:
            project_properties["ステータス"] = {
                "status": {
                    "name": "進行中"
                }
            }

        # 締切日を設定
        if request.deadline:
            project_properties["締切"] = {
                "date": {
                    "start": request.deadline
                }
            }

        project = notion.pages.create(
            parent={"database_id": project_db_id},
            properties=project_properties
        )
        logger.info(f"Project created: {project['id']}")

        # プロジェクトの下にタスクを作成
        for task in request.tasks:
            # タスクプロパティを構築
            task_properties = {
                "名前": {
                    "title": [
                        {"text": {"content": task.name}}
                    ]
                },
                "ステータス": {
                    "status": {
                        "name": "未着手"
                    }
                },
                "優先度": {
                    "select": {
                        "name": task.priority
                    }
                },
                "タスクタイプ": {
                    "select": {
                        "name": task.task_type
                    }
                },
                "min": {
                    "number": task.min
                },
                "プロジェクト": {
                    "relation": [
                        {"id": project["id"]}
                    ]
                }
            }

            # 締切日：タスクに締切があれば使用、なければプロジェクトの締切を使用
            task_deadline = task.deadline or request.deadline
            if task_deadline:
                task_properties["締切日"] = {
                    "date": {
                        "start": task_deadline
                    }
                }

            notion.pages.create(
                parent={"database_id": task_db_id},
                properties=task_properties
            )
        logger.info(f"Created {len(request.tasks)} tasks for project")

        return {"success": True}

    except Exception as e:
        logger.error(f"Error organizing as project: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to organize as project: {str(e)}"}
        )


@app.post("/api/task/complete")
async def complete_task(http_request: Request):
    """タスクを完了にする"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        request_data = await http_request.json()
        task_id = request_data.get("task_id")
        if not task_id:
            return JSONResponse(
                status_code=400,
                content={"error": "task_id is required"}
            )

        logger.info(f"Completing task: {task_id}")

        # タスクのステータスを完了に更新
        notion.pages.update(
            page_id=task_id,
            properties={
                "ステータス": {
                    "status": {
                        "name": "完了"
                    }
                }
            }
        )
        logger.info("Task completed successfully")

        return {"success": True}

    except Exception as e:
        logger.error(f"Error completing task: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to complete task: {str(e)}"}
        )


@app.post("/api/task/reschedule")
async def reschedule_task(request: dict):
    """タスクをリスケジュールする"""
    try:
        task_id = request.get("task_id")
        scheduled_time = request.get("scheduled_time")

        if not task_id:
            return JSONResponse(
                status_code=400,
                content={"error": "task_id is required"}
            )

        if not scheduled_time:
            return JSONResponse(
                status_code=400,
                content={"error": "scheduled_time is required"}
            )

        logger.info(f"Rescheduling task: {task_id} to {scheduled_time}")

        # タスクの実行日時を更新
        notion.pages.update(
            page_id=task_id,
            properties={
                "実行日時": {
                    "date": {
                        "start": scheduled_time
                    }
                }
            }
        )
        logger.info("Task rescheduled successfully")

        return {"success": True}

    except Exception as e:
        logger.error(f"Error rescheduling task: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to reschedule task: {str(e)}"}
        )


@app.post("/api/task/reschedule-all")
async def reschedule_all_tasks(http_request: Request):
    """今後3日間のタスクをリスケジュールする（Python schedulerのロジックを採用）"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)
        if not user_id:
            return JSONResponse(status_code=401, content={"error": "Unauthorized"})

        # Get user's task database ID
        task_db_id = get_user_database_id(user_id, "task")

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        logger.info("=" * 60)
        logger.info("Rescheduling all tasks for next 3 days")
        logger.info("=" * 60)

        # 未完了のタスクを取得
        tasks = await fetch_all_tasks(task_db_id, user_id)
        incomplete_tasks = [t for t in tasks if t.status != '完了']

        logger.info(f"Found {len(incomplete_tasks)} incomplete tasks")

        # 優先度でソート（高 > 中 > 弱）
        priority_order = {'高': 0, '中': 1, '弱': 2}
        incomplete_tasks.sort(key=lambda t: priority_order.get(t.priority, 2))

        logger.info(f"Tasks sorted by priority: {[t.name for t in incomplete_tasks[:5]]}")

        # 既存のスケジュールをクリア
        logger.info("Clearing existing schedules...")
        for task in incomplete_tasks:
            try:
                notion.pages.update(
                    page_id=task.id,
                    properties={
                        "実行日時": None
                    }
                )
            except Exception as e:
                logger.warning(f"Failed to clear schedule for {task.name}: {e}")

        # 現在時刻
        now = datetime.datetime.now()
        current_date = now.date()

        # Google Calendar から既存の予定を取得（7日分）
        logger.info("Fetching Google Calendar events...")
        end_date = current_date + datetime.timedelta(days=7)
        google_events = get_google_calendar_events(current_date, end_date)
        logger.info(f"Found {len(google_events)} Google Calendar events")

        # 勤務時間の定義（7:00-18:00、休憩12:00-13:00）
        work_day_start = datetime.time(7, 0)
        work_day_end = datetime.time(18, 0)
        lunch_start = datetime.time(12, 0)
        lunch_end = datetime.time(13, 0)

        # スケジュール済みタスクリスト（重複チェック用）
        scheduled_tasks = []

        # 各タスクを順番にスケジュール（最も早い空き時間から詰める）
        for i, task in enumerate(incomplete_tasks):
            # タスクの推定時間を取得（デフォルト30分）
            duration_minutes = int(task.estimate) if task.estimate else 30

            logger.info(f"\n--- Task {i+1}/{len(incomplete_tasks)}: {task.name} ---")
            logger.info(f"  Duration: {duration_minutes} minutes")
            logger.info(f"  Priority: {task.priority}")

            task_scheduled = False

            # 既存スケジュールの日付を取得（次の空き日を探すため）
            scheduled_dates = set()
            for st in scheduled_tasks:
                scheduled_dates.add(st["start"].date())

            # 未スケジュールの日から探索開始
            day_offset = 0
            while not task_scheduled and day_offset < 7:
                target_date = current_date + datetime.timedelta(days=day_offset)
                logger.info(f"  Trying date: {target_date.strftime('%Y-%m-%d')}")

                # その日の開始可能時刻を初期化
                work_start_dt = datetime.datetime.combine(target_date, work_day_start)
                work_end_dt = datetime.datetime.combine(target_date, work_day_end)

                # 現在時刻より前の日は、その日の7:00から開始
                # 現在時刻を含む日は、現在時刻と7:00の遅い方から開始
                if day_offset == 0:
                    slot_available_start = max(work_start_dt, now)
                else:
                    slot_available_start = work_start_dt

                # 既存スケジュールとGoogle Calendarイベントを統合してソート
                all_blocks = []

                # 既存スケジュールを追加
                for st in scheduled_tasks:
                    if st["start"].date() == target_date:
                        all_blocks.append((st["start"], st["end"]))

                # Google Calendarイベントを追加
                for event_start, event_end in google_events:
                    if event_start.date() == target_date:
                        all_blocks.append((event_start, event_end))

                # ブロックを開始時刻でソート
                all_blocks.sort(key=lambda x: x[0])

                # 各ブロックの後ろから再開
                for block_start, block_end in all_blocks:
                    # 現在の候補時刻がこのブロックと重なる場合
                    if slot_available_start < block_end:
                        # ブロックの終了時刻後に候補を移動
                        slot_available_start = max(slot_available_start, block_end)
                        logger.info(f"    Block overlap: {block_start.strftime('%H:%M')}-{block_end.strftime('%H:%M')}, adjusting to {slot_available_start.strftime('%H:%M')}")

                # 休憩時間（12:00-13:00）を考慮
                lunch_start_dt = datetime.datetime.combine(target_date, lunch_start)
                lunch_end_dt = datetime.datetime.combine(target_date, lunch_end)

                # タスクが休憩時間と重なる場合
                task_end_candidate = slot_available_start + datetime.timedelta(minutes=duration_minutes)

                if slot_available_start < lunch_end_dt and task_end_candidate > lunch_start_dt:
                    # 休憩の後ろから再開
                    slot_available_start = max(slot_available_start, lunch_end_dt)
                    logger.info(f"    Lunch break overlap, adjusting to {slot_available_start.strftime('%H:%M')}")
                    # 再計算
                    task_end_candidate = slot_available_start + datetime.timedelta(minutes=duration_minutes)

                # 現在時刻より前なら調整
                if slot_available_start < now:
                    slot_available_start = now

                # タスク終了時刻を計算
                task_end = slot_available_start + datetime.timedelta(minutes=duration_minutes)

                # 勤務時間の終了時刻を超える場合は翌日へ
                if task_end > work_end_dt:
                    logger.info(f"  Cannot fit in work day (available until {work_end_dt.strftime('%H:%M')})")
                    day_offset += 1
                    continue

                # この時間を使用
                # タイムゾーン情報を付与（日本時間 UTC+9）
                scheduled_time = slot_available_start.replace(tzinfo=JST).isoformat()
                task_end_iso = task_end.replace(tzinfo=JST).isoformat()

                logger.info(f"    ✅ Scheduled: {slot_available_start.strftime('%Y-%m-%d %H:%M')} - {task_end.strftime('%H:%M')}")

                # Notionを更新
                notion.pages.update(
                    page_id=task.id,
                    properties={
                        "実行日時": {
                            "date": {
                                "start": scheduled_time,
                                "end": task_end_iso
                            }
                        }
                    }
                )

                # スケジュール済みタスクリストに追加
                scheduled_tasks.append({
                    "id": task.id,
                    "name": task.name,
                    "start": slot_available_start,
                    "end": task_end
                })

                task_scheduled = True
                break

            if not task_scheduled:
                day_offset += 1

            if not task_scheduled:
                logger.warning(f"  ⚠️  Could not schedule task: {task.name}")

        logger.info("=" * 60)
        logger.info(f"Rescheduled {len(scheduled_tasks)} tasks successfully")
        logger.info("=" * 60)

        # 最終スケジュールのサマリー
        logger.info("Final Schedule:")
        for i, st in enumerate(scheduled_tasks[:10]):  # 最初の10件を表示
            logger.info(f"  {i+1}. {st['name']}: {st['start'].strftime('%m/%d %H:%M')}-{st['end'].strftime('%H:%M')}")

        return {"success": True, "rescheduled_count": len(scheduled_tasks)}

    except Exception as e:
        logger.error(f"Error rescheduling all tasks: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to reschedule all tasks: {str(e)}"}
        )


@app.post("/api/task/add-time")
async def add_task_time(request: dict):
    """タスクに実績時間を追加"""
    try:
        task_id = request.get("task_id")
        minutes = request.get("minutes")

        if not task_id:
            return JSONResponse(
                status_code=400,
                content={"error": "task_id is required"}
            )

        if not minutes or minutes < 0:
            return JSONResponse(
                status_code=400,
                content={"error": "minutes must be a positive number"}
            )

        logger.info(f"Adding {minutes} minutes to task: {task_id}")

        # 現在のタスクを取得
        task = notion.pages.retrieve(page_id=task_id)
        current_estimate = task["properties"].get("実績時間", {}).get("number", 0) or 0

        # 実績時間を追加
        notion.pages.update(
            page_id=task_id,
            properties={
                "実績時間": {
                    "number": current_estimate + minutes
                }
            }
        )
        logger.info(f"Task time updated: {current_estimate} + {minutes} = {current_estimate + minutes}")

        return {"success": True, "new_total": current_estimate + minutes}

    except Exception as e:
        logger.error(f"Error adding task time: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to add task time: {str(e)}"}
        )


@app.post("/api/inbox/add")
async def add_inbox_item(http_request: Request):
    """インボックスにアイテムを追加"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)
        if not user_id:
            return JSONResponse(status_code=401, content={"error": "Unauthorized"})

        # Ensure dedicated inbox DB exists for this user.
        inbox_db_id = ensure_user_inbox_database_id(user_id)

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        request_data = await http_request.json()
        title = request_data.get("title")
        detail = request_data.get("detail", "")

        if not title:
            return JSONResponse(
                status_code=400,
                content={"error": "title is required"}
            )

        logger.info(f"Adding inbox item: {title}")

        # インボックスDBにアイテムを作成
        page_properties = {
            "名前": {
                "title": [
                    {"text": {"content": title}}
                ]
            },
            # Inbox DBの未仕訳ステータスで保存
            "ステータス": {
                "status": {
                    "name": "未仕訳"
                }
            }
        }

        # 詳細がある場合
        if detail:
            page_properties["テキスト"] = {
                "rich_text": [
                    {
                        "text": {
                            "content": detail
                        }
                    }
                ]
            }

        page = notion.pages.create(
            parent={"database_id": inbox_db_id},
            properties=page_properties
        )
        logger.info(f"Inbox item created: {page['id']}")

        return {
            "success": True,
            "id": page["id"],
            "url": page["url"]
        }

    except Exception as e:
        logger.error(f"Error adding inbox item: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to add inbox item: {str(e)}"}
        )


@app.post("/api/task/add")
async def add_task(http_request: Request):
    """タスクを直接追加（Inbox経由なし）"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's task database ID
        task_db_id = get_user_database_id(user_id, "task")

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        # Parse request body
        request_data = await http_request.json()
        name = request_data.get("name")
        task_type = request_data.get("task_type", "作業")
        priority = request_data.get("priority", "中")
        min = request_data.get("min", 30)
        deadline = request_data.get("deadline")
        project_id = request_data.get("project_id")  # プロジェクトID（任意）

        if not name:
            return JSONResponse(
                status_code=400,
                content={"error": "name is required"}
            )

        logger.info(f"Adding task for user {user_id}: {name}")

        # 締切日のデフォルト値（5日後）
        if not deadline:
            deadline_date = datetime.date.today() + datetime.timedelta(days=5)
            deadline = deadline_date.isoformat()

        # タスクプロパティを構築
        task_properties = {
            "名前": {
                "title": [
                    {"text": {"content": name}}
                ]
            },
            "ステータス": {
                "status": {
                    "name": "未着手"
                }
            },
            "優先度": {
                "select": {
                    "name": priority
                }
            },
            "タスクタイプ": {
                "select": {
                    "name": task_type
                }
            },
            "min": {
                "number": min
            },
            "締切日": {
                "date": {
                    "start": deadline
                }
            }
        }

        # プロジェクトが指定されている場合
        if project_id:
            task_properties["プロジェクト"] = {
                "relation": [{"id": project_id}]
            }

        page = notion.pages.create(
            parent={"database_id": task_db_id},
            properties=task_properties
        )
        logger.info(f"Task created for user {user_id}: {page['id']}")

        return {
            "success": True,
            "id": page["id"],
            "url": page["url"]
        }

    except Exception as e:
        logger.error(f"Error adding task: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to add task: {str(e)}"}
        )


@app.get("/api/task/{task_id}")
async def get_task(task_id: str, http_request: Request):
    """タスク詳細を取得"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)
        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        # プロパティを取得（完全なデータを得るため）
        task_with_properties = notion.pages.retrieve(page_id=task_id)

        # process_taskで処理するために、Notionのページ形式に変換
        task_data = process_task(task_with_properties)

        return task_data

    except Exception as e:
        logger.error(f"Error fetching task: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to fetch task: {str(e)}"}
        )


@app.post("/api/task/update")
async def update_task(http_request: Request):
    """タスクを更新"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)
        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        request_data = await http_request.json()
        task_id = request_data.get("task_id")
        name = request_data.get("name")
        task_type = request_data.get("task_type")
        priority = request_data.get("priority")
        min = request_data.get("min")
        deadline = request_data.get("deadline")
        project_id = request_data.get("project_id")
        status = request_data.get("status")

        if not task_id:
            return JSONResponse(
                status_code=400,
                content={"error": "task_id is required"}
            )

        logger.info(f"Updating task: {task_id}")

        # 更新するプロパティを構築
        update_properties = {}

        if name:
            update_properties["名前"] = {
                "title": [
                    {"text": {"content": name}}
                ]
            }

        if status:
            update_properties["ステータス"] = {
                "status": {
                    "name": status
                }
            }

        if priority:
            update_properties["優先度"] = {
                "select": {
                    "name": priority
                }
            }

        if task_type:
            update_properties["タスクタイプ"] = {
                "select": {
                    "name": task_type
                }
            }

        if min is not None:
            update_properties["min"] = {
                "number": min
            }

        if deadline:
            update_properties["締切日"] = {
                "date": {
                    "start": deadline
                }
            }

        if project_id is not None:  # プロジェクトを削除する場合もあるのでNoneチェック
            if project_id:
                update_properties["プロジェクト"] = {
                    "relation": [{"id": project_id}]
                }
            else:
                # プロジェクトをクリア
                update_properties["プロジェクト"] = {
                    "relation": []
                }

        page = notion.pages.update(
            page_id=task_id,
            properties=update_properties
        )
        logger.info(f"Task updated: {task_id}")

        return {
            "success": True
        }

    except Exception as e:
        logger.error(f"Error updating task: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to update task: {str(e)}"}
        )


@app.post("/api/project/add")
async def add_project(http_request: Request):
    """プロジェクトを直接追加"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's Notion client and database ID
        notion = get_user_notion_client(user_id)
        project_db_id = get_user_database_id(user_id, "project")
        task_db_id = get_user_database_id(user_id, "task")

        # Parse request body
        request_data = await http_request.json()
        name = request_data.get("name")
        deadline = request_data.get("deadline")
        is_someday = request_data.get("is_someday", False)
        tasks = request_data.get("tasks", [])  # タスクリスト（任意）

        if not name:
            return JSONResponse(
                status_code=400,
                content={"error": "name is required"}
            )

        logger.info(f"Adding project: {name}")

        # プロジェクトプロパティを構築
        project_properties = {
            "名前": {
                "title": [
                    {"text": {"content": name}}
                ]
            }
        }

        # ステータスを設定
        if is_someday:
            project_properties["ステータス"] = {
                "status": {
                    "name": "いつか"
                }
            }
        else:
            project_properties["ステータス"] = {
                "status": {
                    "name": "未着手"
                }
            }

        # 締切日を設定（オプション）
        if deadline:
            project_properties["締切"] = {
                "date": {
                    "start": deadline
                }
            }

        project = notion.pages.create(
            parent={"database_id": project_db_id},
            properties=project_properties
        )
        logger.info(f"Project created: {project['id']}")

        # タスクも一緒に作成
        created_tasks = []
        if tasks:
            for task_data in tasks:
                # 締切日のデフォルト値（5日後）
                task_deadline = task_data.get("deadline")
                if not task_deadline:
                    deadline_date = datetime.date.today() + datetime.timedelta(days=5)
                    task_deadline = deadline_date.isoformat()

                task_properties = {
                    "名前": {
                        "title": [
                            {"text": {"content": task_data["name"]}}
                        ]
                    },
                    "ステータス": {
                        "status": {
                            "name": "未着手"
                        }
                    },
                    "優先度": {
                        "select": {
                            "name": task_data.get("priority", "中")
                        }
                    },
                    "タスクタイプ": {
                        "select": {
                            "name": task_data.get("task_type", "作業")
                        }
                    },
                    "min": {
                        "number": task_data.get("min", 30)
                    },
                    "締切日": {
                        "date": {
                            "start": task_deadline
                        }
                    },
                    "プロジェクト": {
                        "relation": [{"id": project["id"]}]
                    }
                }

                task_page = notion.pages.create(
                    parent={"database_id": task_db_id},
                    properties=task_properties
                )
                created_tasks.append({
                    "id": task_page["id"],
                    "name": task_data["name"]
                })
                logger.info(f"Project task created: {task_page['id']}")

        return {
            "success": True,
            "id": project["id"],
            "url": project["url"],
            "tasks": created_tasks
        }

    except Exception as e:
        logger.error(f"Error adding project: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to add project: {str(e)}"}
        )


@app.post("/api/project/update")
async def update_project(http_request: Request):
    """プロジェクトを更新"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's Notion client
        notion = get_user_notion_client(user_id)

        # Parse request body
        request_data = await http_request.json()
        project_id = request_data.get("project_id")
        name = request_data.get("name")
        deadline = request_data.get("deadline")
        is_someday = request_data.get("is_someday", False)
        status = request_data.get("status")

        if not project_id:
            return JSONResponse(
                status_code=400,
                content={"error": "project_id is required"}
            )

        if not name:
            return JSONResponse(
                status_code=400,
                content={"error": "name is required"}
            )

        logger.info(f"Updating project: {project_id}")

        # プロジェクトプロパティを構築
        update_properties = {
            "名前": {
                "title": [
                    {"text": {"content": name}}
                ]
            }
        }

        # ステータスは明示指定を優先。未指定時は is_someday から決定。
        status_value = status if status else ("いつか" if is_someday else "未着手")
        update_properties["ステータス"] = {
            "status": {
                "name": status_value
            }
        }

        # 締切日を設定（空文字ならnullにする）
        if deadline:
            update_properties["締切"] = {
                "date": {
                    "start": deadline
                }
            }
        else:
            update_properties["締切"] = {
                "date": None
            }

        updated_page = notion.pages.update(
            page_id=project_id,
            properties=update_properties
        )

        # プロジェクト完了時は配下タスクもアーカイブ
        archived_tasks_count = 0
        if status_value == "完了":
            related_task_ids = get_project_related_task_ids(notion, task_db_id, project_id)
            for task_id in related_task_ids:
                notion.pages.update(page_id=task_id, archived=True)
            archived_tasks_count = len(related_task_ids)
            logger.info(f"Project marked complete; archived {archived_tasks_count} related tasks")

        logger.info(f"Project updated: {project_id}")

        return {
            "success": True,
            "id": updated_page["id"],
            "url": updated_page["url"],
            "archived_tasks_count": archived_tasks_count
        }

    except Exception as e:
        logger.error(f"Error updating project: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to update project: {str(e)}"}
        )


@app.post("/api/task/delete")
async def delete_task(http_request: Request):
    """タスクを削除（アーカイブ）"""
    try:
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)
        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        notion = get_user_notion_client(user_id)
        request_data = await http_request.json()
        task_id = request_data.get("task_id")

        if not task_id:
            return JSONResponse(
                status_code=400,
                content={"error": "task_id is required"}
            )

        archived_page = notion.pages.update(
            page_id=task_id,
            archived=True
        )
        logger.info(f"Task archived: {task_id}")

        return {
            "success": True,
            "id": archived_page["id"]
        }

    except Exception as e:
        logger.error(f"Error deleting task: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to delete task: {str(e)}"}
        )


@app.post("/api/project/delete")
async def delete_project(http_request: Request):
    """プロジェクトを削除（アーカイブ）"""
    try:
        # Get user ID from JWT
        auth_header = http_request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get user's Notion client
        notion = get_user_notion_client(user_id)
        task_db_id = get_user_database_id(user_id, "task")

        # Parse request body
        request_data = await http_request.json()
        project_id = request_data.get("project_id")

        if not project_id:
            return JSONResponse(
                status_code=400,
                content={"error": "project_id is required"}
            )

        logger.info(f"Deleting project: {project_id}")

        # 先に配下タスクをアーカイブ
        related_task_ids = get_project_related_task_ids(notion, task_db_id, project_id)
        for task_id in related_task_ids:
            notion.pages.update(page_id=task_id, archived=True)
        logger.info(f"Archived {len(related_task_ids)} tasks related to project: {project_id}")

        # Notionではアーカイブ（in_trash=true）で削除
        archived_page = notion.pages.update(
            page_id=project_id,
            archived=True
        )

        logger.info(f"Project archived: {project_id}")

        return {
            "success": True,
            "id": archived_page["id"],
            "archived_tasks_count": len(related_task_ids)
        }

    except Exception as e:
        logger.error(f"Error deleting project: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to delete project: {str(e)}"}
        )


# ==================== OAuth Endpoints ====================

# Store state parameters for OAuth flow (in production, use Redis or database)
oauth_states: Dict[str, Dict] = {}


@app.get("/auth/debug")
async def auth_debug(request: Request):
    """Debug endpoint to check JWT verification"""
    if os.getenv("ENABLE_AUTH_DEBUG", "false").lower() != "true":
        return JSONResponse(
            status_code=404,
            content={"error": "Not found"}
        )

    auth_header = request.headers.get("Authorization")
    logger.info(f"=== AUTH DEBUG ===")
    logger.info(f"Authorization header present: {bool(auth_header)}")

    if not auth_header:
        return {
            "error": "No Authorization header",
            "header_present": False,
            "headers": dict(request.headers)
        }

    if not auth_header.startswith("Bearer "):
        return {
            "error": "Invalid Authorization format",
            "header_present": True,
            "header_format": auth_header[:20] + "..." if len(auth_header) > 20 else auth_header
        }

    token = auth_header[7:]  # Remove "Bearer " prefix
    logger.info(f"Token prefix: {token[:30]}...")
    logger.info(f"Token length: {len(token)}")

    from auth_utils import verify_supabase_token, SUPABASE_JWT_SECRET
    logger.info(f"JWT_SECRET configured: {bool(SUPABASE_JWT_SECRET)}")

    user_info = verify_supabase_token(token)

    if user_info:
        return {
            "success": True,
            "user_info": user_info,
            "token_length": len(token),
            "token_prefix": token[:30] + "..."
        }
    else:
        return {
            "success": False,
            "error": "Token verification failed",
            "token_length": len(token),
            "token_prefix": token[:30] + "...",
            "jwt_secret_configured": bool(SUPABASE_JWT_SECRET),
            "jwt_secret_length": len(SUPABASE_JWT_SECRET) if SUPABASE_JWT_SECRET else 0
        }


@app.get("/auth/notion/authorize")
async def notion_authorize(request: Request):
    """Get Notion authorization URL"""
    try:
        # Get user ID from JWT
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        handler = NotionOAuthHandler()
        state = secrets.token_urlsafe(32)

        # Store state with user_id
        oauth_states[state] = {
            "provider": "notion",
            "user_id": user_id,
            "created_at": datetime.datetime.now()
        }

        # Encode user_id in state parameter for fallback
        # Format: state_token:user_id
        encoded_state = f"{state}:{user_id}"

        auth_url = handler.get_authorization_url(encoded_state)

        return {
            "authorization_url": auth_url,
            "state": state
        }

    except Exception as e:
        logger.error(f"Error creating Notion authorization URL: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to create authorization URL: {str(e)}"}
        )


@app.get("/auth/notion/callback")
async def notion_callback(code: str, state: Optional[str] = None, error: Optional[str] = None):
    """Notion OAuth callback"""
    try:
        # Check for OAuth errors
        if error:
            logger.error(f"Notion OAuth error: {error}")
            return RedirectResponse(url="/settings?notion=error&error=" + error)

        # Extract user_id from state
        # State format: "random_token:user_id" or just "random_token"
        user_id = None

        if state:
            # Try to extract user_id from encoded state
            if ":" in state:
                # Encoded state: token:user_id
                parts = state.rsplit(":", 1)
                state_token = parts[0]
                user_id = parts[1]

                # Also check oauth_states for cleanup
                if state_token in oauth_states:
                    del oauth_states[state_token]
            else:
                # Plain state token, try to get user_id from oauth_states
                if state in oauth_states:
                    user_id = oauth_states[state].get("user_id")
                    del oauth_states[state]

        if not user_id:
            raise Exception("User ID not found in state")

        handler = NotionOAuthHandler()

        # Exchange code for token
        token_data = handler.exchange_code_for_token(code)

        # Prepare workspace metadata
        workspace_metadata = {
            'workspace_id': token_data.get('workspace_id'),
            'workspace_name': token_data.get('workspace_name'),
            'workspace_icon': token_data.get('workspace_icon'),
            'bot_id': token_data.get('bot_id'),
            'owner': token_data.get('owner'),
            'duplicated_template_id': token_data.get('duplicated_template_id')
        }

        # Save token with workspace metadata
        handler.save_token(
            user_id=user_id,
            access_token=token_data["access_token"],
            expires_at=token_data.get("expires_at"),
            workspace_metadata=workspace_metadata
        )

        logger.info(f"Notion OAuth successful for user {user_id}, workspace: {workspace_metadata.get('workspace_name')}")

        # Create and persist user's database IDs.
        database_ids = create_and_persist_user_databases(user_id, token_data["access_token"])
        logger.info(
            f"Created databases for user {user_id}: "
            f"tasks={database_ids['tasks'][:8]}..., "
            f"projects={database_ids['projects'][:8]}..., "
            f"inbox={database_ids['inbox'][:8]}..."
        )

        # Redirect back to frontend settings page
        return RedirectResponse(url="http://localhost:3000/settings?notion=success")

    except Exception as e:
        logger.error(f"Error in Notion callback: {str(e)}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return RedirectResponse(url="http://localhost:3000/settings?notion=error&error=" + str(e))


@app.get("/auth/google/authorize")
async def google_authorize(request: Request):
    """Get Google Calendar authorization URL"""
    try:
        # Get user ID from JWT
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        handler = GoogleOAuthHandler()
        state = secrets.token_urlsafe(32)

        # Store state with user_id
        oauth_states[state] = {
            "provider": "google",
            "user_id": user_id,
            "created_at": datetime.datetime.now()
        }

        auth_url = handler.get_authorization_url(state)

        return {
            "authorization_url": auth_url,
            "state": state
        }

    except Exception as e:
        logger.error(f"Error creating Google authorization URL: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to create authorization URL: {str(e)}"}
        )


@app.get("/auth/google/callback")
async def google_callback(code: str, state: Optional[str] = None):
    """Google OAuth callback"""
    try:
        # Verify state
        if state and state not in oauth_states:
            raise Exception("Invalid state parameter")

        # Get user_id from state
        user_id = oauth_states[state].get("user_id") if state else None
        if not user_id:
            raise Exception("User ID not found in state")

        handler = GoogleOAuthHandler()

        # Exchange code for token
        token_data = handler.exchange_code_for_token(code)

        # Save token with actual user_id
        handler.save_token(
            user_id=user_id,
            access_token=token_data["access_token"],
            refresh_token=token_data.get("refresh_token"),
            expires_at=token_data.get("expires_at"),
            scope=token_data.get("scope")
        )

        # Clean up state
        if state in oauth_states:
            del oauth_states[state]

        # Redirect to frontend
        return RedirectResponse(url="/settings?google=success")

    except Exception as e:
        logger.error(f"Error in Google callback: {e}")
        import traceback
        traceback.print_exc()
        return RedirectResponse(url=f"/settings?google=error&error={str(e)}")


@app.get("/auth/status")
async def auth_status(request: Request):
    """Get OAuth connection status"""
    try:
        # Get user ID from JWT
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        notion_handler = NotionOAuthHandler()
        google_handler = GoogleOAuthHandler()

        notion_token = notion_handler.get_token(user_id)
        google_token = google_handler.get_token(user_id)

        logger.info(f"Auth status for user {user_id}: notion={notion_token is not None}, google={google_token is not None}")
        if notion_token:
            logger.info(f"Notion token workspace: {notion_token.get('workspace_name')}")

        # Backfill for existing users: create inbox DB if missing.
        if notion_token and not notion_token.get("inbox_database_id"):
            try:
                ensure_user_inbox_database_id(user_id)
                notion_token = notion_handler.get_token(user_id)
            except Exception as e:
                logger.error(f"Failed to auto-create inbox DB in auth/status for user {user_id}: {e}")

        return {
            "notion": {
                "connected": notion_token is not None,
                "workspace": notion_token.get("workspace_name") if notion_token else None,
                "inbox_database_id": notion_token.get("inbox_database_id") if notion_token else None
            },
            "google": {
                "connected": google_token is not None
            }
        }

    except Exception as e:
        logger.error(f"Error getting auth status: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to get auth status: {str(e)}"}
        )


@app.post("/auth/disconnect")
async def disconnect_provider(request: Request):
    """Disconnect OAuth provider"""
    try:
        # Get user ID from JWT
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized"}
            )

        # Get provider from request body
        request_data = await request.json()
        provider = request_data.get("provider")

        if not provider:
            return JSONResponse(
                status_code=400,
                content={"error": "provider is required"}
            )

        if provider == "notion":
            handler = NotionOAuthHandler()
        elif provider == "google":
            handler = GoogleOAuthHandler()
        else:
            raise Exception("Invalid provider")

        handler.delete_token(user_id)

        return {"success": True}

    except Exception as e:
        logger.error(f"Error disconnecting provider: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to disconnect: {str(e)}"}
        )


@app.get("/")
async def root():
    """ルートエンドポイント"""
    return {"message": "GTD API Server", "status": "running"}


@app.get("/api/debug/user-project-schema")
async def get_user_project_schema(request: Request):
    """ユーザーの実際のプロジェクトDBスキーマを取得（診断用）"""
    try:
        # JWTからユーザーID取得
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized - Please provide JWT token"}
            )

        # ユーザーのプロジェクトDB IDを取得
        try:
            project_db_id = get_user_database_id(user_id, "project")
        except Exception as e:
            return JSONResponse(
                status_code=404,
                content={"error": f"Project database not found: {str(e)}"}
            )

        # ユーザーのNotionクライアントでスキーマ取得
        notion = get_user_notion_client(user_id)
        db = notion.databases.retrieve(project_db_id)

        # 詳細なプロパティ情報を収集
        property_details = {}
        for prop_name, prop_data in db["properties"].items():
            prop_type = prop_data.get("type", "unknown")
            prop_id = prop_data.get("id", "unknown")

            details = {"type": prop_type, "id": prop_id}

            # ステータスの場合はオプションも取得
            if prop_type == "status" and "status" in prop_data:
                details["options"] = [
                    {"name": opt["name"], "color": opt.get("color", "none")}
                    for opt in prop_data["status"].get("options", [])
                ]

            property_details[prop_name] = details

        return {
            "database_id": project_db_id,
            "database_name": db.get("title", [{}])[0].get("plain_text", "Unknown"),
            "all_properties": list(db["properties"].keys()),
            "property_details": property_details
        }

    except Exception as e:
        logger.error(f"Error fetching user project schema: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to fetch schema: {str(e)}"}
        )


@app.get("/api/debug/user-task-schema")
async def get_user_task_schema(request: Request):
    """ユーザーの実際のタスクDBスキーマを取得（診断用）"""
    try:
        # JWTからユーザーID取得
        auth_header = request.headers.get("Authorization")
        user_id = get_user_id_from_request(auth_header)

        if not user_id:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized - Please provide JWT token"}
            )

        # ユーザーのタスクDB IDを取得
        try:
            task_db_id = get_user_database_id(user_id, "task")
        except Exception as e:
            return JSONResponse(
                status_code=404,
                content={"error": f"Task database not found: {str(e)}"}
            )

        # ユーザーのNotionクライアントでスキーマ取得
        notion = get_user_notion_client(user_id)
        db = notion.databases.retrieve(task_db_id)

        # 詳細なプロパティ情報を収集
        property_details = {}
        for prop_name, prop_data in db["properties"].items():
            prop_type = prop_data.get("type", "unknown")
            prop_id = prop_data.get("id", "unknown")

            details = {"type": prop_type, "id": prop_id}

            # リレーションの場合は詳細情報を取得
            if prop_type == "relation" and "relation" in prop_data:
                details["relation"] = {
                    "database_id": prop_data["relation"].get("database_id", "unknown"),
                    "dual_property": prop_data["relation"].get("dual_property", "none")
                }

            # ロールアップの場合は詳細情報を取得
            if prop_type == "rollup" and "rollup" in prop_data:
                details["rollup"] = {
                    "relation_property_name": prop_data["rollup"].get("relation_property_name", "unknown"),
                    "rollup_property_name": prop_data["rollup"].get("rollup_property_name", "unknown"),
                    "function": prop_data["rollup"].get("function", "unknown")
                }

            property_details[prop_name] = details

        return {
            "database_id": task_db_id,
            "database_name": db.get("title", [{}])[0].get("plain_text", "Unknown"),
            "all_properties": list(db["properties"].keys()),
            "property_details": property_details
        }

    except Exception as e:
        logger.error(f"Error fetching user task schema: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to fetch schema: {str(e)}"}
        )


if __name__ == "__main__":
    import uvicorn
    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host=host, port=port)
