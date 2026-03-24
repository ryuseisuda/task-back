"""
OAuth handler for Notion and Google Calendar
"""

import os
import requests
import logging
from typing import Optional, Dict
from datetime import datetime, timedelta
from dotenv import load_dotenv

# .envファイルのパスを明示的に指定
DOTENV_PATH = os.path.join(os.path.dirname(__file__), '.env')
load_dotenv(DOTENV_PATH)

logger = logging.getLogger(__name__)

# Supabase configuration
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", SUPABASE_KEY)  # Fallback to regular key


def supabase_request(method: str, table: str, data: Optional[Dict] = None,
                    filters: Optional[Dict] = None, headers: Optional[Dict] = None):
    """Make a direct HTTP request to Supabase REST API"""
    url = f"{SUPABASE_URL}/rest/v1/{table}"

    # Use service_role key for write operations, anon key for reads
    if method in ["POST", "PATCH", "DELETE"]:
        api_key = SUPABASE_SERVICE_ROLE_KEY
    else:
        api_key = SUPABASE_KEY

    default_headers = {
        "apikey": api_key,
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Prefer": "return=representation"  # Return inserted/updated rows
    }

    if headers:
        default_headers.update(headers)

    try:
        if method == "GET":
            response = requests.get(url, headers=default_headers, params=filters)
        elif method == "POST":
            response = requests.post(url, headers=default_headers, json=data)
        elif method == "PATCH":
            response = requests.patch(url, headers=default_headers, json=data, params=filters)
        elif method == "DELETE":
            response = requests.delete(url, headers=default_headers, params=filters)
        else:
            raise ValueError(f"Unsupported method: {method}")

        response.raise_for_status()

        # Handle empty responses (DELETE, etc.)
        if response.status_code == 204 or not response.text:
            return None

        return response.json()
    except requests.exceptions.RequestException as e:
        logger.error(f"Supabase request failed: {e}")
        logger.error(f"Response status: {response.status_code if 'response' in locals() else 'Unknown'}")
        logger.error(f"Response text: {response.text if 'response' in locals() else 'Unknown'}")
        raise


class OAuthHandler:
    """Base OAuth handler"""

    def __init__(self, provider: str):
        self.provider = provider

    def save_token(self, user_id: str, access_token: str, refresh_token: Optional[str] = None,
                   expires_at: Optional[datetime] = None, scope: Optional[str] = None,
                   workspace_metadata: Optional[Dict] = None):
        """Save OAuth token to database using direct HTTP request"""
        try:
            # Try to insert new token
            token_data = {
                'user_id': user_id,
                'provider': self.provider,
                'access_token': access_token,
                'updated_at': datetime.utcnow().isoformat()
            }

            if refresh_token:
                token_data['refresh_token'] = refresh_token
            if expires_at:
                token_data['expires_at'] = expires_at.isoformat()
            if scope:
                token_data['scope'] = scope

            # Add workspace metadata if present (for Notion)
            if workspace_metadata:
                workspace_fields = [
                    'workspace_id', 'workspace_name', 'workspace_icon',
                    'bot_id', 'owner', 'duplicated_template_id'
                ]
                for field in workspace_fields:
                    if field in workspace_metadata and workspace_metadata[field] is not None:
                        token_data[field] = workspace_metadata[field]

            try:
                # Try to insert first
                supabase_request("POST", "oauth_tokens", data=token_data)
                logger.info(f"Saved {self.provider} token for user {user_id}")
            except requests.exceptions.HTTPError as e:
                # If 409 Conflict (already exists), update instead
                if e.response.status_code == 409:
                    # Remove user_id and provider from token_data (they're in the filter)
                    update_data = {k: v for k, v in token_data.items()
                                   if k not in ['user_id', 'provider']}

                    # NOTE: Don't clear database IDs on token update
                    # Database IDs should persist across token refreshes
                    # Only clear them explicitly if user disconnects and reconnects

                    filters = {
                        "user_id": f"eq.{user_id}",
                        "provider": f"eq.{self.provider}"
                    }
                    supabase_request("PATCH", "oauth_tokens", data=update_data, filters=filters)
                    logger.info(f"Updated {self.provider} token for user {user_id}")
                else:
                    raise

        except Exception as e:
            logger.error(f"Error saving token: {e}")
            raise

    def get_token(self, user_id: str) -> Optional[Dict]:
        """Get OAuth token from database using direct HTTP request"""
        try:
            # Build query parameters correctly for Supabase REST API
            params = {
                "user_id": f"eq.{user_id}",
                "provider": f"eq.{self.provider}"
            }

            url = f"{SUPABASE_URL}/rest/v1/oauth_tokens"
            api_key = SUPABASE_SERVICE_ROLE_KEY  # Use service_role to bypass RLS

            headers = {
                "apikey": api_key,
                "Authorization": f"Bearer {api_key}"
            }

            response = requests.get(url, headers=headers, params=params)
            response.raise_for_status()

            result = response.json()
            logger.info(
                f"GET token result for {self.provider}: "
                f"count={len(result) if isinstance(result, list) else 0}"
            )

            if result and len(result) > 0:
                return result[0]
            return None
        except Exception as e:
            logger.error(f"Error getting token: {e}")
            return None

    def delete_token(self, user_id: str):
        """Delete OAuth token from database using direct HTTP request"""
        try:
            filters = {
                "user_id": f"eq.{user_id}",
                "provider": f"eq.{self.provider}"
            }
            supabase_request("DELETE", "oauth_tokens", filters=filters)
            logger.info(f"Deleted {self.provider} token for user {user_id}")
        except Exception as e:
            logger.error(f"Error deleting token: {e}")
            raise

    def update_database_ids(
        self,
        user_id: str,
        task_database_id: str,
        project_database_id: str,
        inbox_database_id: Optional[str] = None
    ):
        """
        Update user's database IDs

        Args:
            user_id: User ID
            task_database_id: Task database ID
            project_database_id: Project database ID
            inbox_database_id: Inbox database ID (optional)
        """
        try:
            update_data = {
                "task_database_id": task_database_id,
                "project_database_id": project_database_id
            }
            if inbox_database_id is not None:
                update_data["inbox_database_id"] = inbox_database_id

            filters = {
                "user_id": f"eq.{user_id}",
                "provider": f"eq.{self.provider}"
            }

            result = supabase_request("PATCH", "oauth_tokens", data=update_data, filters=filters)
            if not result:
                raise Exception(
                    f"No rows updated for user_id={user_id}, provider={self.provider} "
                    f"while saving DB IDs"
                )
            inbox_log = f", inbox={inbox_database_id[:8]}..." if inbox_database_id else ""
            logger.info(
                f"Updated database IDs for user {user_id}: "
                f"task={task_database_id[:8]}..., project={project_database_id[:8]}...{inbox_log}"
            )
        except Exception as e:
            logger.error(f"Error updating database IDs: {e}")
            raise


class NotionOAuthHandler(OAuthHandler):
    """Notion OAuth handler"""

    def __init__(self):
        super().__init__('notion')
        self.client_id = os.getenv("NOTION_OAUTH_CLIENT_ID")
        self.client_secret = os.getenv("NOTION_OAUTH_CLIENT_SECRET")
        self.redirect_uri = os.getenv("NOTION_OAUTH_REDIRECT_URI")
        self.authorization_url = "https://api.notion.com/v1/oauth/authorize"
        self.token_url = "https://api.notion.com/v1/oauth/token"

    def get_authorization_url(self, state: str) -> str:
        """Get Notion authorization URL"""
        return (
            f"{self.authorization_url}?"
            f"client_id={self.client_id}&"
            f"response_type=code&"
            f"owner=user&"
            f"redirect_uri={self.redirect_uri}&"
            f"state={state}"
        )

    def exchange_code_for_token(self, code: str) -> Dict:
        """Exchange authorization code for access token"""
        try:
            response = requests.post(
                self.token_url,
                headers={
                    "Authorization": f"Basic {self._get_basic_auth()}"
                },
                json={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri
                }
            )

            if response.status_code != 200:
                logger.error(f"Token exchange failed: {response.text}")
                raise Exception(f"Token exchange failed: {response.text}")

            token_data = response.json()

            # Calculate expiration time (Notion tokens don't expire, but we'll set a far future date)
            expires_at = datetime.utcnow() + timedelta(days=365)

            return {
                "access_token": token_data.get("access_token"),
                "workspace_id": token_data.get("workspace_id"),
                "workspace_name": token_data.get("workspace_name"),
                "workspace_icon": token_data.get("workspace_icon"),
                "bot_id": token_data.get("bot_id"),
                "owner": token_data.get("owner"),
                "duplicated_template_id": token_data.get("duplicated_template_id"),
                "expires_at": expires_at
            }

        except Exception as e:
            logger.error(f"Error exchanging code: {e}")
            raise

    def _get_basic_auth(self) -> str:
        """Get basic auth string for token exchange"""
        import base64
        auth_string = f"{self.client_id}:{self.client_secret}"
        return base64.b64encode(auth_string.encode()).decode()


class GoogleOAuthHandler(OAuthHandler):
    """Google Calendar OAuth handler"""

    def __init__(self):
        super().__init__('google')
        self.client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID")
        self.client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET")
        self.redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI")
        self.authorization_url = "https://accounts.google.com/o/oauth2/v2/auth"
        self.token_url = "https://oauth2.googleapis.com/token"
        self.scope = "https://www.googleapis.com/auth/calendar"

    def get_authorization_url(self, state: str) -> str:
        """Get Google authorization URL"""
        return (
            f"{self.authorization_url}?"
            f"client_id={self.client_id}&"
            f"response_type=code&"
            f"scope={self.scope}&"
            f"redirect_uri={self.redirect_uri}&"
            f"state={state}&"
            f"access_type=offline&"
            f"prompt=consent"
        )

    def exchange_code_for_token(self, code: str) -> Dict:
        """Exchange authorization code for access token"""
        try:
            response = requests.post(
                self.token_url,
                data={
                    "code": code,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "redirect_uri": self.redirect_uri,
                    "grant_type": "authorization_code"
                }
            )

            if response.status_code != 200:
                logger.error(f"Token exchange failed: {response.text}")
                raise Exception(f"Token exchange failed: {response.text}")

            token_data = response.json()

            # Calculate expiration time
            expires_in = token_data.get("expires_in", 3600)
            expires_at = datetime.utcnow() + timedelta(seconds=expires_in)

            return {
                "access_token": token_data.get("access_token"),
                "refresh_token": token_data.get("refresh_token"),
                "expires_at": expires_at,
                "scope": token_data.get("scope")
            }

        except Exception as e:
            logger.error(f"Error exchanging code: {e}")
            raise

    def refresh_access_token(self, refresh_token: str) -> Dict:
        """Refresh access token using refresh token"""
        try:
            response = requests.post(
                self.token_url,
                data={
                    "refresh_token": refresh_token,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "grant_type": "refresh_token"
                }
            )

            if response.status_code != 200:
                logger.error(f"Token refresh failed: {response.text}")
                raise Exception(f"Token refresh failed: {response.text}")

            token_data = response.json()

            # Calculate new expiration time
            expires_in = token_data.get("expires_in", 3600)
            expires_at = datetime.utcnow() + timedelta(seconds=expires_in)

            return {
                "access_token": token_data.get("access_token"),
                "refresh_token": token_data.get("refresh_token", refresh_token),
                "expires_at": expires_at
            }

        except Exception as e:
            logger.error(f"Error refreshing token: {e}")
            raise
