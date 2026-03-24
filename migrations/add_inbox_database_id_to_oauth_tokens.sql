-- Add dedicated Inbox DB ID for Notion OAuth users.
ALTER TABLE IF EXISTS public.oauth_tokens
ADD COLUMN IF NOT EXISTS inbox_database_id TEXT;

