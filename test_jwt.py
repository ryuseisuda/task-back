"""
Test JWT verification with current token
"""
import os
import sys
from dotenv import load_dotenv

# Add current directory to path
sys.path.insert(0, os.path.dirname(__file__))

from auth_utils import SUPABASE_JWT_SECRET, verify_supabase_token

print("=" * 60)
print("JWT Debugging Test")
print("=" * 60)
print(f"JWT_SECRET found: {bool(SUPABASE_JWT_SECRET)}")
print(f"JWT_SECRET length: {len(SUPABASE_JWT_SECRET) if SUPABASE_JWT_SECRET else 0}")
print(f"JWT_SECRET first 30 chars: {SUPABASE_JWT_SECRET[:30] if SUPABASE_JWT_SECRET else 'None'}...")
print("=" * 60)

# Test with a sample token from browser console
# Run in browser: await supabase.auth.getSession()
print("\nPaste your JWT token (from browser console: await supabase.auth.getSession()):")
print("Press Enter with empty line to skip")

token = input().strip()

if token:
    print("\n" + "=" * 60)
    print("Testing JWT verification...")
    print("=" * 60)

    result = verify_supabase_token(token)

    if result:
        print("✅ JWT verification SUCCESS!")
        print(f"User ID: {result.get('user_id')}")
        print(f"Email: {result.get('email')}")
        print(f"Role: {result.get('role')}")
    else:
        print("❌ JWT verification FAILED!")
        print("Check the logs above for detailed error information")
else:
    print("No token provided. To get your token:")
    print("1. Open browser console (F12)")
    print("2. Run: await supabase.auth.getSession()")
    print("3. Copy the access_token")
    print("4. Run this script again and paste the token")
