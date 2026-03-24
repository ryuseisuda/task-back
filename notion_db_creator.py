"""
Notion Database Creator

Creates new Notion databases with predefined structures for tasks, projects, and inbox.
"""
import os
import requests
import logging
from datetime import datetime
from typing import Dict, Optional
from dotenv import load_dotenv

# Load .env
load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

# Configure logger
logger = logging.getLogger(__name__)


class NotionDatabaseCreator:
    """Creates Notion databases with predefined structures"""

    def __init__(self, access_token: str):
        """
        Initialize with OAuth access token

        Args:
            access_token: Notion OAuth access token
        """
        self.access_token = access_token
        self.base_url = "https://api.notion.com/v1"
        self.headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Notion-Version": "2022-06-28"
        }

    def _search_database(self, title: str) -> Optional[Dict]:
        """
        Search for existing database with given title

        Args:
            title: Database title to search

        Returns:
            Database info if found, None otherwise
        """
        url = f"{self.base_url}/search"
        payload = {
            "filter": {
                "value": "database",
                "property": "object"
            },
            "query": title
        }

        response = requests.post(url, json=payload, headers=self.headers)
        if response.status_code == 200:
            results = response.json().get("results", [])
            for db in results:
                db_title = db.get("title", [{}])[0].get("plain_text", "")
                if db_title == title:
                    return db
        return None

    def _with_timestamp_suffix(self, base_title: str) -> str:
        """Return a unique title with timestamp suffix."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{base_title} {timestamp}"

    def _single_relation(self, database_id: str) -> Dict:
        """Build a relation payload compatible with current Notion API validation."""
        return {
            "database_id": database_id,
            "single_property": {}
        }

    def create_task_database(self, title: Optional[str] = None, project_db_id: Optional[str] = None) -> Dict:
        """
        Create a task database with predefined structure

        Args:
            title: Database title (default: "GTD Tasks")

        Returns:
            Created database info
        """
        if title is None:
            title = "GTD Tasks"
        # Always create a new DB on each OAuth reconnect.
        title = self._with_timestamp_suffix(title)

        # Create new page (parent for database)
        parent_url = f"{self.base_url}/pages"
        parent_payload = {
            "parent": {
                "type": "workspace",
                "workspace": True
            },
            "properties": {
                "title": {
                    "title": [
                        {
                            "text": {
                                "content": title
                            }
                        }
                    ]
                }
            }
        }

        parent_response = requests.post(parent_url, json=parent_payload, headers=self.headers)
        if parent_response.status_code != 200:
            raise Exception(f"Failed to create parent page: {parent_response.text}")

        parent_id = parent_response.json().get("id")

        # Build properties dictionary dynamically
        properties = {
            "名前": {
                "title": {}
            },
            "ステータス": {
                "type": "status",
                "status": {
                    "options": [
                        {"name": "未着手", "color": "default"},
                        {"name": "ボール待ち", "color": "blue"},
                        {"name": "進行中", "color": "blue"},
                        {"name": "完了", "color": "green"}
                    ]
                }
            },
            "優先度": {
                "type": "select",
                "select": {
                    "options": [
                        {"name": "低", "color": "default"},
                        {"name": "中", "color": "red"},
                        {"name": "高", "color": "green"},
                        {"name": "弱", "color": "blue"}
                    ]
                }
            },
            "締切日": {
                "date": {}
            },
            "min": {
                "type": "number",
                "number": {
                    "format": "number"
                }
            },
            "タスクタイプ": {
                "type": "select",
                "select": {
                    "options": [
                        {"name": "作業", "color": "green"},
                        {"name": "集中", "color": "brown"},
                        {"name": "カエル", "color": "yellow"}
                    ]
                }
            },
            "実績時間": {
                "type": "number",
                "number": {
                    "format": "number"
                }
            },
            "実行日時": {
                "date": {}
            }
        }

        # Only add "プロジェクト" relation and "projectRollup" if project_db_id is provided
        # This prevents "relation should be an object, instead was null" error
        if project_db_id:
            properties["プロジェクト"] = {
                "type": "relation",
                "relation": self._single_relation(project_db_id)
            }
            properties["projectRollup"] = {
                "type": "rollup",
                "rollup": {
                    "relation_property_name": "プロジェクト",
                    "rollup_property_name": "名前",
                    "function": "show_original"
                }
            }

        # DEBUG: Log property construction
        logger.info(f"DEBUG create_task_database: project_db_id={project_db_id}")
        logger.info(f"DEBUG create_task_database: 'プロジェクト' in properties = {'プロジェクト' in properties}")
        if 'プロジェクト' in properties:
            logger.info(f"DEBUG create_task_database: properties['プロジェクト'] = {properties['プロジェクト']}")
        else:
            logger.info(f"DEBUG create_task_database: properties keys = {list(properties.keys())}")

        # Create database
        url = f"{self.base_url}/databases"
        payload = {
            "parent": {
                "type": "page_id",
                "page_id": parent_id
            },
            "title": [
                {
                    "type": "text",
                    "text": {
                        "content": title
                    }
                }
            ],
            "properties": properties
        }

        response = requests.post(url, json=payload, headers=self.headers)

        # DEBUG: Log what was sent
        import json
        logger.info(f"DEBUG: Sent task database payload to Notion API:")
        logger.info(json.dumps(payload, indent=2, ensure_ascii=False))

        if response.status_code != 200:
            raise Exception(f"Failed to create database: {response.text}")

        return response.json()

    def create_project_database(self, title: Optional[str] = None, task_db_id: Optional[str] = None) -> Dict:
        """
        Create a project database with predefined structure

        Args:
            title: Database title (default: "GTD Projects")
            task_db_id: Task database ID for bidirectional relation (optional)

        Returns:
            Created database info
        """
        if title is None:
            title = "GTD Projects"
        # Always create a new DB on each OAuth reconnect.
        title = self._with_timestamp_suffix(title)

        # Create new page (parent for database)
        parent_url = f"{self.base_url}/pages"
        parent_payload = {
            "parent": {
                "type": "workspace",
                "workspace": True
            },
            "properties": {
                "title": {
                    "title": [
                        {
                            "text": {
                                "content": title
                            }
                        }
                    ]
                }
            }
        }

        parent_response = requests.post(parent_url, json=parent_payload, headers=self.headers)
        if parent_response.status_code != 200:
            raise Exception(f"Failed to create parent page: {parent_response.text}")

        parent_id = parent_response.json().get("id")

        # Build properties dictionary dynamically
        properties = {
            "名前": {
                "title": {}
            },
            "締切": {
                "type": "date",
                "date": {}
            },
            "ステータス": {
                "type": "status",
                "status": {
                    "options": [
                        {"name": "いつか", "color": "gray"},
                        {"name": "未着手", "color": "default"},
                        {"name": "進行中", "color": "blue"},
                        {"name": "完了", "color": "green"}
                    ]
                }
            }
        }

        # Only add "タスク" relation property if task_db_id is provided
        # This prevents "relation should be an object, instead was null" error
        if task_db_id:
            properties["タスク"] = {
                "type": "relation",
                "relation": self._single_relation(task_db_id)
            }

        # DEBUG: Log property construction
        logger.info(f"DEBUG create_project_database: task_db_id={task_db_id}")
        logger.info(f"DEBUG create_project_database: 'タスク' in properties = {'タスク' in properties}")
        if 'タスク' in properties:
            logger.info(f"DEBUG create_project_database: properties['タスク'] = {properties['タスク']}")
        else:
            logger.info(f"DEBUG create_project_database: properties keys = {list(properties.keys())}")

        # Create database
        url = f"{self.base_url}/databases"
        payload = {
            "parent": {
                "type": "page_id",
                "page_id": parent_id
            },
            "title": [
                {
                    "type": "text",
                    "text": {
                        "content": title
                    }
                }
            ],
            "properties": properties
        }

        response = requests.post(url, json=payload, headers=self.headers)

        # DEBUG: Log what was sent
        import json
        logger.info(f"DEBUG: Sent payload to Notion API:")
        logger.info(json.dumps(payload, indent=2, ensure_ascii=False))

        if response.status_code != 200:
            raise Exception(f"Failed to create database: {response.text}")

        return response.json()

    def create_inbox_database(self, title: Optional[str] = None) -> Dict:
        """
        Create an inbox database with predefined structure

        Args:
            title: Database title (default: "GTD Inbox")

        Returns:
            Created database info
        """
        if title is None:
            title = "GTD Inbox"
        title = self._with_timestamp_suffix(title)

        parent_url = f"{self.base_url}/pages"
        parent_payload = {
            "parent": {
                "type": "workspace",
                "workspace": True
            },
            "properties": {
                "title": {
                    "title": [
                        {
                            "text": {
                                "content": title
                            }
                        }
                    ]
                }
            }
        }

        parent_response = requests.post(parent_url, json=parent_payload, headers=self.headers)
        if parent_response.status_code != 200:
            raise Exception(f"Failed to create parent page: {parent_response.text}")

        parent_id = parent_response.json().get("id")

        properties = {
            "名前": {
                "title": {}
            },
            "ステータス": {
                "type": "status",
                "status": {
                    "options": [
                        {"name": "未仕訳", "color": "default"},
                        {"name": "完了", "color": "green"}
                    ]
                }
            },
            "テキスト": {
                "rich_text": {}
            }
        }

        url = f"{self.base_url}/databases"
        payload = {
            "parent": {
                "type": "page_id",
                "page_id": parent_id
            },
            "title": [
                {
                    "type": "text",
                    "text": {
                        "content": title
                    }
                }
            ],
            "properties": properties
        }

        response = requests.post(url, json=payload, headers=self.headers)
        if response.status_code != 200:
            raise Exception(f"Failed to create inbox database: {response.text}")

        return response.json()

    def create_user_databases(self) -> Dict[str, str]:
        """
        Create task, project, and inbox databases

        Returns:
            Dictionary with database IDs: {"tasks": "...", "projects": "...", "inbox": "..."}
        """
        # DEBUG: Log method call
        logger.info("DEBUG create_user_databases: About to call create_project_database()")

        # Phase 1: Create project database first (without task relation)
        project_db = self.create_project_database()

        # Phase 2: Create task database with project relation
        task_db = self.create_task_database(project_db_id=project_db["id"])

        # Phase 3: Add task relation to project database for bidirectional sync
        self._add_task_relation_to_project(
            project_db_id=project_db["id"],
            task_db_id=task_db["id"]
        )

        # Phase 4: Create dedicated inbox database
        inbox_db = self.create_inbox_database()

        return {
            "tasks": task_db["id"],
            "projects": project_db["id"],
            "inbox": inbox_db["id"]
        }

    def _add_task_relation_to_project(self, project_db_id: str, task_db_id: str) -> bool:
        """
        Add task relation to project database using PATCH request

        Args:
            project_db_id: Project database ID
            task_db_id: Task database ID

        Returns:
            True if successful, False otherwise
        """
        url = f"{self.base_url}/databases/{project_db_id}"
        payload = {
            "properties": {
                "タスク": {
                    "type": "relation",
                    "relation": self._single_relation(task_db_id)
                }
            }
        }

        response = requests.patch(url, json=payload, headers=self.headers)
        if response.status_code == 200:
            print(f"Added task relation to project database {project_db_id}")
            return True
        else:
            print(f"Failed to add task relation: {response.text}")
            return False

    def find_or_create_user_databases(self) -> Dict[str, str]:
        """
        Find existing databases or create new ones

        This method first searches for existing "GTD Tasks" and "GTD Projects" databases.
        If both exist, returns their IDs. If only one exists or neither exist,
        creates the missing ones.

        Returns:
            Dictionary with database IDs: {"tasks": "...", "projects": "..."}
        """
        # Search for existing databases (with or without timestamp)
        task_db = self._search_database_starting_with("GTD Tasks")
        project_db = self._search_database_starting_with("GTD Projects")

        if task_db and project_db:
            logger.info(f"Found existing databases: task={task_db['id'][:8]}..., project={project_db['id'][:8]}...")
            return {
                "tasks": task_db["id"],
                "projects": project_db["id"]
            }

        # If missing any, create new set
        logger.info("Creating new database set...")
        return self.create_user_databases()

    def _search_database_starting_with(self, prefix: str) -> Optional[Dict]:
        """
        Search for database with title starting with given prefix

        This handles both "GTD Tasks" and "GTD Tasks 20260324_143100" patterns.

        Args:
            prefix: Title prefix to search

        Returns:
            Database info if found, None otherwise
        """
        url = f"{self.base_url}/search"
        payload = {
            "filter": {
                "value": "database",
                "property": "object"
            },
            "query": prefix
        }

        response = requests.post(url, json=payload, headers=self.headers)
        if response.status_code == 200:
            results = response.json().get("results", [])
            for db in results:
                db_title = db.get("title", [{}])[0].get("plain_text", "")
                if db_title.startswith(prefix):
                    logger.info(f"Found database: '{db_title}' (ID: {db.get('id')})")
                    return db
        return None

    def migrate_to_bidirectional(self, task_db_id: str, project_db_id: str) -> bool:
        """
        Migrate existing databases to support bidirectional relations and projectRollup

        Args:
            task_db_id: Existing task database ID
            project_db_id: Existing project database ID

        Returns:
            True if successful, False otherwise
        """
        success = True

        # Add projectRollup to task database if missing
        if not self._has_property(task_db_id, "projectRollup"):
            url = f"{self.base_url}/databases/{task_db_id}"
            payload = {
                "properties": {
                    "projectRollup": {
                        "type": "rollup",
                        "rollup": {
                            "relation_property_name": "プロジェクト",
                            "rollup_property_name": "名前",
                            "function": "show_original"
                        }
                    }
                }
            }
            response = requests.patch(url, json=payload, headers=self.headers)
            if response.status_code != 200:
                print(f"Failed to add projectRollup: {response.text}")
                success = False

        # Add task relation to project database if missing
        if not self._has_property(project_db_id, "タスク"):
            self._add_task_relation_to_project(project_db_id, task_db_id)

        return success

    def _has_property(self, database_id: str, property_name: str) -> bool:
        """
        Check if a database has a specific property

        Args:
            database_id: Database ID to check
            property_name: Property name to look for

        Returns:
            True if property exists, False otherwise
        """
        url = f"{self.base_url}/databases/{database_id}"
        response = requests.get(url, headers=self.headers)

        if response.status_code == 200:
            db = response.json()
            return property_name in db.get("properties", {})
        return False
