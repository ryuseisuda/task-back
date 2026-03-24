-- Create user_databases table
CREATE TABLE IF NOT EXISTS user_databases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('notion', 'google')),
    database_id TEXT NOT NULL,
    database_type TEXT NOT NULL CHECK (database_type IN ('tasks', 'projects', 'calendar')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    -- Foreign key to auth.users (if using Supabase Auth)
    CONSTRAINT fk_user FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE,

    -- Unique constraint: one database per user, provider, and type
    CONSTRAINT user_provider_database UNIQUE (user_id, provider, database_type)
);

-- Create index for faster lookups
CREATE INDEX IF NOT EXISTS idx_user_databases_user_id ON user_databases(user_id);
CREATE INDEX IF NOT EXISTS idx_user_databases_provider ON user_databases(provider);
CREATE INDEX IF NOT EXISTS idx_user_databases_type ON user_databases(database_type);

-- Create trigger for updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

CREATE TRIGGER update_user_databases_updated_at
    BEFORE UPDATE ON user_databases
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- Add RLS (Row Level Security)
ALTER TABLE user_databases ENABLE ROW LEVEL SECURITY;

-- Users can only see their own databases
CREATE POLICY "Users can view their own databases"
    ON user_databases FOR SELECT
    USING (auth.uid() = user_id);

CREATE POLICY "Users can insert their own databases"
    ON user_databases FOR INSERT
    WITH CHECK (auth.uid() = user_id);

CREATE POLICY "Users can update their own databases"
    ON user_databases FOR UPDATE
    USING (auth.uid() = user_id);

CREATE POLICY "Users can delete their own databases"
    ON user_databases FOR DELETE
    USING (auth.uid() = user_id);

-- Service role can do anything (for backend operations)
CREATE POLICY "Service role has full access"
    ON user_databases FOR ALL
    USING (jwt_authentication_role() = 'service_role');
