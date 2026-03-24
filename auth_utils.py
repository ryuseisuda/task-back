"""
JWT validation utilities for Supabase Auth
"""

import os
import jwt
import logging
import requests
from typing import Dict, Optional
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Load .env file
DOTENV_PATH = os.path.join(os.path.dirname(__file__), '.env')
load_dotenv(DOTENV_PATH)

# Supabase configuration
SUPABASE_URL = os.getenv("SUPABASE_URL", "https://vwfqbbopeuhzqxejoaup.supabase.co")
SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_KEY")
SUPABASE_PROJECT_REF = SUPABASE_URL.replace("https://", "").replace(".supabase.co", "")

# Cache for JWKS (JSON Web Key Set)
_jwks_cache = None

def get_jwks():
    """Fetch JWKS from Supabase"""
    global _jwks_cache
    if _jwks_cache:
        return _jwks_cache

    try:
        # Try well-known JWKS endpoint first
        jwks_url = f"{SUPABASE_URL}/.well-known/jwks.json"

        response = requests.get(jwks_url, timeout=5)
        response.raise_for_status()
        _jwks_cache = response.json()
        logger.info(f"Successfully fetched JWKS with {_jwks_cache.get('keys', []).__len__()} keys")
        return _jwks_cache
    except Exception as e:
        logger.error(f"Failed to fetch JWKS: {e}")
        return None


def verify_supabase_token(token: str) -> Optional[Dict]:
    """
    Verify Supabase JWT token and return user info

    Args:
        token: JWT access token from Supabase

    Returns:
        Dictionary with user info if valid, None otherwise
    """
    try:
        # Use Supabase API to verify the token
        headers = {
            "Authorization": f"Bearer {token}",
            "apikey": SUPABASE_ANON_KEY if SUPABASE_ANON_KEY else ""
        }

        response = requests.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers=headers,
            timeout=5
        )

        if response.status_code == 200:
            user_data = response.json()
            logger.info(f"JWT verification successful for user: {user_data.get('id')}")
            return {
                "user_id": user_data.get("id"),
                "email": user_data.get("email"),
                "role": user_data.get("role", "authenticated"),
                "exp": user_data.get("expires_at")
            }
        else:
            logger.error(f"Token verification failed: {response.status_code}")
            logger.error(f"Response: {response.text}")
            return None

    except Exception as e:
        logger.error(f"Error verifying token: {type(e).__name__}: {e}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return None


def get_user_id_from_request(auth_header: Optional[str]) -> Optional[str]:
    """
    Extract user ID from Authorization header

    Args:
        auth_header: Authorization header value (e.g., "Bearer <token>")

    Returns:
        User ID if valid, None otherwise
    """
    if not auth_header:
        return None

    if not auth_header.startswith("Bearer "):
        return None

    token = auth_header[7:]  # Remove "Bearer " prefix
    user_info = verify_supabase_token(token)

    if user_info:
        return user_info["user_id"]

    return None
