"""
Fix script to update database IDs for existing Notion databases

This script:
1. Fetches the user's Notion access token from Supabase
2. Searches for existing "GTD Tasks" and "GTD Projects" databases
3. Updates the oauth_tokens table with the database IDs
"""

import os
import sys
import requests
import logging
from dotenv import load_dotenv
from oauth_handler import NotionOAuthHandler

# Load .env
load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Configuration
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
USER_ID = "6d9b0483-34b8-460c-9c48-72ddc42002c7"  # Your user ID


def search_notion_databases(access_token: str, title: str) -> str | None:
    """
    Search for a Notion database by title and return its ID

    Args:
        access_token: Notion OAuth access token
        title: Database title to search

    Returns:
        Database ID if found, None otherwise
    """
    url = "https://api.notion.com/v1/search"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "Notion-Version": "2022-06-28"
    }
    payload = {
        "filter": {
            "value": "database",
            "property": "object"
        },
        "query": title
    }

    response = requests.post(url, json=payload, headers=headers)

    if response.status_code == 200:
        results = response.json().get("results", [])
        for db in results:
            db_title = db.get("title", [{}])[0].get("plain_text", "")
            logger.info(f"Found database: '{db_title}' (ID: {db.get('id')})")
            if db_title == title:
                return db.get("id")
    else:
        logger.error(f"Failed to search databases: {response.text}")

    return None


def update_database_ids(user_id: str, task_db_id: str, project_db_id: str):
    """
    Update database IDs in Supabase oauth_tokens table

    Args:
        user_id: User ID
        task_db_id: Task database ID
        project_db_id: Project database ID
    """
    url = f"{SUPABASE_URL}/rest/v1/oauth_tokens"
    headers = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation"
    }

    params = {
        "user_id": f"eq.{user_id}",
        "provider": "eq.notion"
    }

    payload = {
        "task_database_id": task_db_id,
        "project_database_id": project_db_id
    }

    response = requests.patch(url, json=payload, headers=headers, params=params)

    if response.status_code == 200:
        logger.info(f"✅ Successfully updated database IDs for user {user_id}")
        logger.info(f"   Task DB ID: {task_db_id}")
        logger.info(f"   Project DB ID: {project_db_id}")
    else:
        logger.error(f"Failed to update database IDs: {response.text}")
        raise Exception(f"Update failed: {response.text}")


def main():
    """Main execution flow"""
    logger.info("=== Fixing Database IDs ===")
    logger.info(f"User ID: {USER_ID}")

    # Step 1: Get Notion access token from Supabase
    logger.info("\n[1/3] Fetching Notion access token from Supabase...")

    handler = NotionOAuthHandler()
    token_data = handler.get_token(USER_ID)

    if not token_data:
        logger.error(f"No Notion token found for user {USER_ID}")
        sys.exit(1)

    access_token = token_data.get("access_token")
    logger.info(f"✅ Found access token (workspace: {token_data.get('workspace_name', 'Unknown')})")

    # Step 2: Search for existing databases
    logger.info("\n[2/3] Searching for existing Notion databases...")

    task_db_id = search_notion_databases(access_token, "GTD Tasks")
    project_db_id = search_notion_databases(access_token, "GTD Projects")

    if not task_db_id:
        logger.error("❌ Task database 'GTD Tasks' not found!")
        logger.info("Available databases:")
        search_notion_databases(access_token, "")  # List all
        sys.exit(1)

    if not project_db_id:
        logger.error("❌ Project database 'GTD Projects' not found!")
        sys.exit(1)

    logger.info(f"✅ Found Task DB: {task_db_id}")
    logger.info(f"✅ Found Project DB: {project_db_id}")

    # Step 3: Update Supabase
    logger.info("\n[3/3] Updating database IDs in Supabase...")
    update_database_ids(USER_ID, task_db_id, project_db_id)

    logger.info("\n=== All Done! ===")
    logger.info("You can now refresh your GTD Dashboard page.")


if __name__ == "__main__":
    main()
