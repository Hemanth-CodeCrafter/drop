-- OPTIONAL. Apply only on the dedicated local-pilot database, after runtime_grants.sql.
-- A narrow provisioning function, rather than granting runtime INSERT on app_user.
-- Fixed role and operator-code format. Owner must be a trusted migration administrator.
CREATE OR REPLACE FUNCTION "drop".register_local_profile(p_id uuid, p_auth uuid, p_name text)
RETURNS "drop".app_user
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog
AS $$
    INSERT INTO "drop".app_user (id, auth_user_id, operator_code, display_name, role)
    VALUES (p_id, p_auth, 'PILOT-' || replace(p_id::text, '-', ''), p_name, 'operator')
    RETURNING *
$$;
REVOKE ALL ON FUNCTION "drop".register_local_profile(uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION "drop".register_local_profile(uuid, uuid, text) TO drop_runtime;
