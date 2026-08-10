-- Create the user if it doesn't exist
DO $$
BEGIN
  CREATE USER "user" WITH PASSWORD 'pass';
EXCEPTION WHEN duplicate_object THEN
  ALTER USER "user" WITH PASSWORD 'pass';
END $$;

-- Grant all privileges on the orchestrator database
GRANT ALL PRIVILEGES ON DATABASE orchestrator TO "user";
