-- Run as migration administrator after stopping all pilot servers.
-- Preserves profile/recording history. Removes only the optional provisioning function.
DROP FUNCTION IF EXISTS "drop".register_local_profile(uuid, uuid, text);
