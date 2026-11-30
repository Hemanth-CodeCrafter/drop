BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001_foundation

CREATE SCHEMA "drop";

CREATE TABLE "drop".app_user (
    id UUID NOT NULL, 
    auth_user_id UUID NOT NULL, 
    operator_code TEXT NOT NULL, 
    display_name TEXT NOT NULL, 
    role TEXT NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    CONSTRAINT pk_app_user PRIMARY KEY (id), 
    CONSTRAINT ck_app_user_role CHECK (role IN ('operator','supervisor','administrator')), 
    CONSTRAINT uq_app_user_auth_user_id UNIQUE (auth_user_id), 
    CONSTRAINT uq_app_user_operator_code UNIQUE (operator_code)
);

CREATE TABLE "drop".environment (
    id UUID NOT NULL, 
    name TEXT NOT NULL, 
    normalized_name TEXT NOT NULL, 
    active BOOLEAN DEFAULT true NOT NULL, 
    CONSTRAINT pk_environment PRIMARY KEY (id), 
    CONSTRAINT uq_environment_normalized_name UNIQUE (normalized_name)
);

CREATE TABLE "drop".operation (
    id UUID NOT NULL, 
    code TEXT NOT NULL, 
    name TEXT NOT NULL, 
    pattern TEXT NOT NULL, 
    group_size INTEGER, 
    title_template TEXT NOT NULL, 
    active BOOLEAN DEFAULT true NOT NULL, 
    CONSTRAINT pk_operation PRIMARY KEY (id), 
    CONSTRAINT ck_operation_pattern CHECK (pattern IN ('single','group','roles')), 
    CONSTRAINT ck_operation_group_size CHECK (pattern <> 'group' OR (group_size IS NOT NULL AND group_size >= 2)), 
    CONSTRAINT uq_operation_code UNIQUE (code)
);

CREATE TABLE "drop".shift (
    id UUID NOT NULL, 
    name TEXT NOT NULL, 
    start_time TIME WITHOUT TIME ZONE NOT NULL, 
    end_time TIME WITHOUT TIME ZONE NOT NULL, 
    active BOOLEAN DEFAULT true NOT NULL, 
    CONSTRAINT pk_shift PRIMARY KEY (id), 
    CONSTRAINT ck_shift_window CHECK (start_time <> end_time), 
    CONSTRAINT uq_shift_name UNIQUE (name)
);

CREATE TABLE "drop".site (
    id UUID NOT NULL, 
    name TEXT NOT NULL, 
    active BOOLEAN DEFAULT true NOT NULL, 
    CONSTRAINT pk_site PRIMARY KEY (id), 
    CONSTRAINT uq_site_name UNIQUE (name)
);

CREATE TABLE "drop".audit_event (
    id UUID NOT NULL, 
    actor_id UUID NOT NULL, 
    action TEXT NOT NULL, 
    entity_type TEXT NOT NULL, 
    entity_id UUID NOT NULL, 
    old_state JSONB, 
    new_state JSONB, 
    reason TEXT, 
    request_id TEXT NOT NULL, 
    idempotency_key TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL, 
    CONSTRAINT pk_audit_event PRIMARY KEY (id), 
    CONSTRAINT fk_audit_event_actor_id FOREIGN KEY(actor_id) REFERENCES "drop".app_user (id)
);

CREATE INDEX ix_audit_entity ON "drop".audit_event (entity_type, entity_id, created_at);

CREATE TABLE "drop".idempotency_record (
    user_id UUID NOT NULL, 
    key TEXT NOT NULL, 
    request_hash VARCHAR(64) NOT NULL, 
    status_code INTEGER NOT NULL, 
    response_json JSONB NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL, 
    CONSTRAINT pk_idempotency_record PRIMARY KEY (user_id, key), 
    CONSTRAINT fk_idempotency_record_user_id FOREIGN KEY(user_id) REFERENCES "drop".app_user (id)
);

CREATE TABLE "drop".operation_role (
    operation_id UUID NOT NULL, 
    role_key TEXT NOT NULL, 
    position INTEGER NOT NULL, 
    CONSTRAINT pk_operation_role PRIMARY KEY (operation_id, role_key), 
    CONSTRAINT uq_operation_role_operation_id UNIQUE (operation_id, position), 
    CONSTRAINT ck_operation_role_position CHECK (position>=1), 
    CONSTRAINT fk_operation_role_operation_id FOREIGN KEY(operation_id) REFERENCES "drop".operation (id)
);

CREATE TABLE "drop".work_session (
    id UUID NOT NULL, 
    session_date DATE NOT NULL, 
    shift_id UUID NOT NULL, 
    site_id UUID NOT NULL, 
    status TEXT DEFAULT 'open' NOT NULL, 
    timezone TEXT DEFAULT 'Asia/Kolkata' NOT NULL, 
    shift_start TIME WITHOUT TIME ZONE NOT NULL, 
    shift_end TIME WITHOUT TIME ZONE NOT NULL, 
    prefix TEXT DEFAULT 'A' NOT NULL, 
    next_task_seq INTEGER DEFAULT '1' NOT NULL, 
    closed_at TIMESTAMP WITH TIME ZONE, 
    closed_by UUID, 
    CONSTRAINT pk_work_session PRIMARY KEY (id), 
    CONSTRAINT uq_work_session_session_date UNIQUE (session_date, shift_id, site_id), 
    CONSTRAINT ck_work_session_state CHECK (status IN ('open','closed')), 
    CONSTRAINT ck_work_session_counter CHECK (next_task_seq >= 1), 
    CONSTRAINT ck_work_session_closure CHECK ((status='open' AND closed_at IS NULL AND closed_by IS NULL) OR (status='closed' AND closed_at IS NOT NULL AND closed_by IS NOT NULL)), 
    CONSTRAINT fk_work_session_shift_id FOREIGN KEY(shift_id) REFERENCES "drop".shift (id), 
    CONSTRAINT fk_work_session_site_id FOREIGN KEY(site_id) REFERENCES "drop".site (id), 
    CONSTRAINT fk_work_session_closed_by FOREIGN KEY(closed_by) REFERENCES "drop".app_user (id)
);

CREATE TABLE "drop".workstation (
    id UUID NOT NULL, 
    environment_id UUID NOT NULL, 
    name TEXT NOT NULL, 
    active BOOLEAN DEFAULT true NOT NULL, 
    CONSTRAINT pk_workstation PRIMARY KEY (id), 
    CONSTRAINT uq_workstation_environment_id UNIQUE (environment_id, name), 
    CONSTRAINT uq_workstation_id UNIQUE (id, environment_id), 
    CONSTRAINT fk_workstation_environment_id FOREIGN KEY(environment_id) REFERENCES "drop".environment (id)
);

CREATE TABLE "drop".generation_batch (
    id UUID NOT NULL, 
    session_id UUID NOT NULL, 
    environment_id UUID NOT NULL, 
    workstation_id UUID, 
    operation_id UUID NOT NULL, 
    requested_by UUID NOT NULL, 
    request_key TEXT NOT NULL, 
    created_count INTEGER NOT NULL, 
    skipped_count INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL, 
    CONSTRAINT pk_generation_batch PRIMARY KEY (id), 
    CONSTRAINT uq_generation_batch_requested_by UNIQUE (requested_by, request_key), 
    CONSTRAINT fk_batch_station_environment FOREIGN KEY(workstation_id, environment_id) REFERENCES "drop".workstation (id, environment_id), 
    CONSTRAINT ck_generation_batch_counts CHECK (created_count>=0 AND skipped_count>=0), 
    CONSTRAINT fk_generation_batch_session_id FOREIGN KEY(session_id) REFERENCES "drop".work_session (id), 
    CONSTRAINT fk_generation_batch_environment_id FOREIGN KEY(environment_id) REFERENCES "drop".environment (id), 
    CONSTRAINT fk_generation_batch_workstation_id FOREIGN KEY(workstation_id) REFERENCES "drop".workstation (id), 
    CONSTRAINT fk_generation_batch_operation_id FOREIGN KEY(operation_id) REFERENCES "drop".operation (id), 
    CONSTRAINT fk_generation_batch_requested_by FOREIGN KEY(requested_by) REFERENCES "drop".app_user (id)
);

CREATE TABLE "drop".session_assignment (
    session_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    assigned_by UUID NOT NULL, 
    assigned_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL, 
    CONSTRAINT pk_session_assignment PRIMARY KEY (session_id, user_id), 
    CONSTRAINT fk_session_assignment_session_id FOREIGN KEY(session_id) REFERENCES "drop".work_session (id), 
    CONSTRAINT fk_session_assignment_user_id FOREIGN KEY(user_id) REFERENCES "drop".app_user (id), 
    CONSTRAINT fk_session_assignment_assigned_by FOREIGN KEY(assigned_by) REFERENCES "drop".app_user (id)
);

CREATE TABLE "drop".generation_batch_input (
    batch_id UUID NOT NULL, 
    position INTEGER NOT NULL, 
    role_key TEXT, 
    name_display TEXT NOT NULL, 
    name_normalized TEXT NOT NULL, 
    CONSTRAINT pk_generation_batch_input PRIMARY KEY (batch_id, position), 
    CONSTRAINT fk_generation_batch_input_batch_id FOREIGN KEY(batch_id) REFERENCES "drop".generation_batch (id)
);

CREATE TABLE "drop".task (
    id UUID NOT NULL, 
    session_id UUID NOT NULL, 
    batch_id UUID NOT NULL, 
    environment_id UUID NOT NULL, 
    workstation_id UUID, 
    operation_id UUID NOT NULL, 
    status TEXT DEFAULT 'pending' NOT NULL, 
    title_body TEXT NOT NULL, 
    signature TEXT NOT NULL, 
    signature_hash VARCHAR(64) NOT NULL, 
    task_prefix TEXT, 
    task_seq INTEGER, 
    first_started_at TIMESTAMP WITH TIME ZONE, 
    deleted_at TIMESTAMP WITH TIME ZONE, 
    void_reason TEXT, 
    CONSTRAINT pk_task PRIMARY KEY (id), 
    CONSTRAINT fk_task_station_environment FOREIGN KEY(workstation_id, environment_id) REFERENCES "drop".workstation (id, environment_id), 
    CONSTRAINT ck_task_state CHECK (status IN ('pending','in_progress','completed','incomplete','retake_ready','voided','deleted')), 
    CONSTRAINT ck_task_identity CHECK ((status IN ('pending','deleted') AND task_seq IS NULL AND task_prefix IS NULL AND first_started_at IS NULL) OR (status NOT IN ('pending','deleted') AND task_seq IS NOT NULL AND task_seq>=1 AND task_prefix IS NOT NULL AND first_started_at IS NOT NULL)), 
    CONSTRAINT ck_task_deletion CHECK ((status='deleted') = (deleted_at IS NOT NULL)), 
    CONSTRAINT ck_task_void_reason CHECK (status <> 'voided' OR (void_reason IS NOT NULL AND length(trim(void_reason))>0)), 
    CONSTRAINT fk_task_session_id FOREIGN KEY(session_id) REFERENCES "drop".work_session (id), 
    CONSTRAINT fk_task_batch_id FOREIGN KEY(batch_id) REFERENCES "drop".generation_batch (id), 
    CONSTRAINT fk_task_environment_id FOREIGN KEY(environment_id) REFERENCES "drop".environment (id), 
    CONSTRAINT fk_task_workstation_id FOREIGN KEY(workstation_id) REFERENCES "drop".workstation (id), 
    CONSTRAINT fk_task_operation_id FOREIGN KEY(operation_id) REFERENCES "drop".operation (id)
);

CREATE INDEX ix_task_session_status ON "drop".task (session_id, status);

CREATE UNIQUE INDEX uq_task_duplicate ON "drop".task (session_id, environment_id, workstation_id, operation_id, signature_hash) NULLS NOT DISTINCT WHERE status != 'deleted';

CREATE UNIQUE INDEX uq_task_session_sequence ON "drop".task (session_id, task_seq) WHERE task_seq IS NOT NULL;

CREATE TABLE "drop".task_attempt (
    id UUID NOT NULL, 
    task_id UUID NOT NULL, 
    attempt_number INTEGER NOT NULL, 
    performer_id UUID, 
    requested_by UUID NOT NULL, 
    state TEXT NOT NULL, 
    allocated_seconds INTEGER NOT NULL, 
    started_at TIMESTAMP WITH TIME ZONE, 
    ended_at TIMESTAMP WITH TIME ZONE, 
    cycles INTEGER, 
    captured_minutes NUMERIC(12, 3), 
    abort_reason TEXT, 
    invalid BOOLEAN DEFAULT false NOT NULL, 
    invalid_reason TEXT, 
    CONSTRAINT pk_task_attempt PRIMARY KEY (id), 
    CONSTRAINT uq_task_attempt_task_id UNIQUE (task_id, attempt_number), 
    CONSTRAINT ck_task_attempt_measures CHECK (attempt_number>=1 AND allocated_seconds>0 AND (cycles IS NULL OR cycles>=0) AND (captured_minutes IS NULL OR captured_minutes>=0)), 
    CONSTRAINT ck_task_attempt_timing CHECK ((state='not_started' AND performer_id IS NULL AND started_at IS NULL AND ended_at IS NULL) OR (state='in_progress' AND performer_id IS NOT NULL AND started_at IS NOT NULL AND ended_at IS NULL) OR (state IN ('completed','aborted') AND performer_id IS NOT NULL AND started_at IS NOT NULL AND ended_at IS NOT NULL AND ended_at>=started_at)), 
    CONSTRAINT ck_task_attempt_abort_reason CHECK (state <> 'aborted' OR (abort_reason IS NOT NULL AND length(trim(abort_reason))>0)), 
    CONSTRAINT ck_task_attempt_invalid_reason CHECK (NOT invalid OR (state IN ('completed','aborted') AND invalid_reason IS NOT NULL AND length(trim(invalid_reason))>0)), 
    CONSTRAINT fk_task_attempt_task_id FOREIGN KEY(task_id) REFERENCES "drop".task (id), 
    CONSTRAINT fk_task_attempt_performer_id FOREIGN KEY(performer_id) REFERENCES "drop".app_user (id), 
    CONSTRAINT fk_task_attempt_requested_by FOREIGN KEY(requested_by) REFERENCES "drop".app_user (id)
);

CREATE UNIQUE INDEX uq_attempt_open_task ON "drop".task_attempt (task_id) WHERE state IN ('not_started', 'in_progress');

CREATE UNIQUE INDEX uq_attempt_running_performer ON "drop".task_attempt (performer_id) WHERE state = 'in_progress';

CREATE TABLE "drop".task_material (
    task_id UUID NOT NULL, 
    position INTEGER NOT NULL, 
    role_key TEXT, 
    name_display TEXT NOT NULL, 
    name_normalized TEXT NOT NULL, 
    CONSTRAINT pk_task_material PRIMARY KEY (task_id, position), 
    CONSTRAINT uq_task_material_task_id UNIQUE (task_id, name_normalized), 
    CONSTRAINT fk_task_material_task_id FOREIGN KEY(task_id) REFERENCES "drop".task (id)
);

CREATE TABLE "drop".attempt_correction (
    id UUID NOT NULL, 
    attempt_id UUID NOT NULL, 
    field TEXT NOT NULL, 
    old_value JSONB, 
    new_value JSONB, 
    reason TEXT NOT NULL, 
    author_id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL, 
    CONSTRAINT pk_attempt_correction PRIMARY KEY (id), 
    CONSTRAINT ck_attempt_correction_reason CHECK (length(trim(reason))>0), 
    CONSTRAINT fk_attempt_correction_attempt_id FOREIGN KEY(attempt_id) REFERENCES "drop".task_attempt (id), 
    CONSTRAINT fk_attempt_correction_author_id FOREIGN KEY(author_id) REFERENCES "drop".app_user (id)
);

CREATE TABLE "drop".attempt_device (
    attempt_id UUID NOT NULL, 
    umi_left TEXT, 
    umi_right TEXT, 
    sd_cards JSONB, 
    trinet TEXT, 
    CONSTRAINT pk_attempt_device PRIMARY KEY (attempt_id), 
    CONSTRAINT fk_attempt_device_attempt_id FOREIGN KEY(attempt_id) REFERENCES "drop".task_attempt (id)
);

REVOKE ALL ON SCHEMA "drop" FROM PUBLIC;

REVOKE ALL ON ALL TABLES IN SCHEMA "drop" FROM PUBLIC;

INSERT INTO alembic_version (version_num) VALUES ('0001_foundation') RETURNING alembic_version.version_num;

-- Running upgrade 0001_foundation -> 0002_batch_integrity

LOCK TABLE "drop".generation_batch, "drop".task IN SHARE ROW EXCLUSIVE MODE;

DO $$ BEGIN
      IF EXISTS (
        SELECT 1 FROM "drop".task t JOIN "drop".generation_batch b ON b.id=t.batch_id
        WHERE (t.session_id,t.environment_id,t.workstation_id,t.operation_id)
          IS DISTINCT FROM (b.session_id,b.environment_id,b.workstation_id,b.operation_id)
      ) THEN
        RAISE EXCEPTION 'Existing DROP task/batch context mismatch. Review records before migration.';
      END IF;
    END; $$;

CREATE FUNCTION "drop".check_task_batch_context() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
    BEGIN
      IF NOT EXISTS (
        SELECT 1 FROM "drop".generation_batch b WHERE b.id=NEW.batch_id
          AND (b.session_id,b.environment_id,b.workstation_id,b.operation_id)
          IS NOT DISTINCT FROM (NEW.session_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id)
      ) THEN
        RAISE EXCEPTION 'Task context differs from generation batch'
          USING ERRCODE='23514', CONSTRAINT='ck_task_batch_context';
      END IF;
      RETURN NEW;
    END; $$;

CREATE TRIGGER check_task_batch_context
      BEFORE INSERT OR UPDATE OF batch_id,session_id,environment_id,workstation_id,operation_id
      ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".check_task_batch_context();

CREATE FUNCTION "drop".prevent_batch_context_change() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
    BEGIN
      IF (OLD.session_id,OLD.environment_id,OLD.workstation_id,OLD.operation_id)
        IS DISTINCT FROM (NEW.session_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id) THEN
        RAISE EXCEPTION 'Generation batch context is immutable'
          USING ERRCODE='23514', CONSTRAINT='ck_batch_context_immutable';
      END IF;
      RETURN NEW;
    END; $$;

CREATE TRIGGER prevent_batch_context_change
      BEFORE UPDATE OF session_id,environment_id,workstation_id,operation_id
      ON "drop".generation_batch FOR EACH ROW EXECUTE FUNCTION "drop".prevent_batch_context_change();

UPDATE alembic_version SET version_num='0002_batch_integrity' WHERE alembic_version.version_num = '0001_foundation';

-- Running upgrade 0002_batch_integrity -> 0003_gripper_identity

LOCK TABLE "drop".work_session, "drop".generation_batch, "drop".task IN SHARE ROW EXCLUSIVE MODE;

CREATE TABLE "drop".gripper_allocation (
      id uuid CONSTRAINT pk_gripper_allocation PRIMARY KEY, session_id uuid NOT NULL CONSTRAINT fk_gripper_allocation_session_id REFERENCES "drop".work_session(id),
      prefix text NOT NULL CONSTRAINT ck_gripper_allocation_prefix CHECK (prefix ~ '^[A-Z]{1,8}$'), umi_left text, umi_right text,
      next_task_seq integer NOT NULL DEFAULT 1 CONSTRAINT ck_gripper_allocation_counter CHECK(next_task_seq>=1),
      CONSTRAINT uq_gripper_allocation_session_id UNIQUE(session_id,prefix), CONSTRAINT uq_gripper_allocation_id_session UNIQUE(id,session_id), CONSTRAINT uq_gripper_allocation_id_prefix UNIQUE(id,prefix),
      CONSTRAINT ck_gripper_allocation_equipment CHECK ((umi_left IS NULL AND umi_right IS NULL) OR (umi_left IS NOT NULL AND umi_right IS NOT NULL AND length(trim(umi_left))>0 AND length(trim(umi_right))>0 AND umi_left<>umi_right)));

DO $$ BEGIN IF EXISTS (SELECT 1 FROM "drop".task t JOIN "drop".work_session s ON s.id=t.session_id WHERE t.task_seq IS NOT NULL AND (t.task_prefix<>s.prefix OR t.task_seq>=s.next_task_seq)) THEN RAISE EXCEPTION 'Legacy identity inconsistent; review before migration'; END IF; END; $$;

INSERT INTO "drop".gripper_allocation(id,session_id,prefix,next_task_seq) SELECT id,id,prefix,next_task_seq FROM "drop".work_session s WHERE s.next_task_seq>1 OR EXISTS (SELECT 1 FROM "drop".generation_batch b WHERE b.session_id=s.id);

ALTER TABLE "drop".generation_batch ADD COLUMN allocation_id uuid;

ALTER TABLE "drop".task ADD COLUMN allocation_id uuid;

UPDATE "drop".generation_batch SET allocation_id=session_id;

UPDATE "drop".task SET allocation_id=session_id;

ALTER TABLE "drop".generation_batch ALTER COLUMN allocation_id SET NOT NULL, ADD CONSTRAINT fk_batch_allocation_session FOREIGN KEY(allocation_id,session_id) REFERENCES "drop".gripper_allocation(id,session_id);

ALTER TABLE "drop".task ALTER COLUMN allocation_id SET NOT NULL, ADD CONSTRAINT fk_task_allocation_session FOREIGN KEY(allocation_id,session_id) REFERENCES "drop".gripper_allocation(id,session_id), ADD CONSTRAINT fk_task_allocation_prefix FOREIGN KEY(allocation_id,task_prefix) REFERENCES "drop".gripper_allocation(id,prefix);

DROP INDEX "drop".uq_task_session_sequence;

DROP INDEX "drop".uq_task_duplicate;

CREATE UNIQUE INDEX uq_task_session_sequence ON "drop".task(allocation_id,task_seq) WHERE task_seq IS NOT NULL;

CREATE UNIQUE INDEX uq_task_duplicate ON "drop".task(session_id,allocation_id,environment_id,workstation_id,operation_id,signature_hash) NULLS NOT DISTINCT WHERE status<>'deleted';

DROP TRIGGER check_task_batch_context ON "drop".task;

DROP TRIGGER prevent_batch_context_change ON "drop".generation_batch;

CREATE OR REPLACE FUNCTION "drop".check_task_batch_context() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
    IF NOT EXISTS(SELECT 1 FROM "drop".generation_batch b WHERE b.id=NEW.batch_id AND (b.session_id,b.allocation_id,b.environment_id,b.workstation_id,b.operation_id) IS NOT DISTINCT FROM (NEW.session_id,NEW.allocation_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id)) THEN RAISE EXCEPTION 'Task context differs from generation batch' USING ERRCODE='23514', CONSTRAINT='ck_task_batch_context'; END IF; RETURN NEW; END; $$;

CREATE TRIGGER check_task_batch_context BEFORE INSERT OR UPDATE OF batch_id,session_id,allocation_id,environment_id,workstation_id,operation_id ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".check_task_batch_context();

CREATE OR REPLACE FUNCTION "drop".prevent_batch_context_change() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
    IF (OLD.session_id,OLD.allocation_id,OLD.environment_id,OLD.workstation_id,OLD.operation_id) IS DISTINCT FROM (NEW.session_id,NEW.allocation_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id) THEN RAISE EXCEPTION 'Generation batch context is immutable' USING ERRCODE='23514', CONSTRAINT='ck_batch_context_immutable'; END IF; RETURN NEW; END; $$;

CREATE TRIGGER prevent_batch_context_change BEFORE UPDATE OF session_id,allocation_id,environment_id,workstation_id,operation_id ON "drop".generation_batch FOR EACH ROW EXECUTE FUNCTION "drop".prevent_batch_context_change();

REVOKE ALL ON "drop".gripper_allocation FROM PUBLIC;

UPDATE alembic_version SET version_num='0003_gripper_identity' WHERE alembic_version.version_num = '0002_batch_integrity';

-- Running upgrade 0003_gripper_identity -> 0004_completion_identity

LOCK TABLE "drop".work_session, "drop".gripper_allocation, "drop".task, "drop".task_attempt IN SHARE ROW EXCLUSIVE MODE;

DO $$ BEGIN IF EXISTS (SELECT 1 FROM "drop".task_attempt WHERE state='in_progress') THEN RAISE EXCEPTION 'Finish or abort running attempts before Phase 2.3 migration'; END IF; END; $$;

ALTER TABLE "drop".task DROP CONSTRAINT ck_task_identity, ADD CONSTRAINT uq_task_id_allocation UNIQUE(id,allocation_id), ADD CONSTRAINT ck_task_identity CHECK (((task_seq IS NULL AND task_prefix IS NULL) OR (task_seq IS NOT NULL AND task_seq>=1 AND task_prefix IS NOT NULL AND first_started_at IS NOT NULL)) AND ((status IN ('pending','deleted') AND task_seq IS NULL AND first_started_at IS NULL) OR (status IN ('in_progress','incomplete','voided') AND first_started_at IS NOT NULL) OR (status IN ('completed','retake_ready') AND task_seq IS NOT NULL)));

ALTER TABLE "drop".gripper_allocation ADD COLUMN trinet text, ADD COLUMN sd_cards jsonb;

CREATE FUNCTION "drop".protect_completed_identity() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
    BEGIN
      IF TG_OP='INSERT' THEN
        IF NEW.task_seq IS NOT NULL THEN
          RAISE EXCEPTION 'New tasks cannot have a permanent Task ID' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
        END IF;
        RETURN NEW;
      END IF;
      IF OLD.task_seq IS NOT NULL AND (OLD.task_seq,OLD.task_prefix) IS DISTINCT FROM (NEW.task_seq,NEW.task_prefix) THEN
        RAISE EXCEPTION 'Permanent Task ID is immutable' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
      END IF;
      IF OLD.first_started_at IS NOT NULL AND OLD.first_started_at IS DISTINCT FROM NEW.first_started_at THEN
        RAISE EXCEPTION 'First Start timestamp is immutable' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
      END IF;
      IF OLD.task_seq IS NULL AND NEW.task_seq IS NOT NULL AND (NEW.status<>'completed' OR NOT EXISTS (
        SELECT 1 FROM "drop".task_attempt a WHERE a.task_id=NEW.id AND a.state='completed'
      )) THEN
        RAISE EXCEPTION 'Permanent Task ID requires a completed attempt' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
      END IF;
      RETURN NEW;
    END; $$;

CREATE TRIGGER protect_completed_identity BEFORE INSERT OR UPDATE OF task_seq,task_prefix,first_started_at ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".protect_completed_identity();

CREATE TABLE "drop".task_selection (
      id uuid CONSTRAINT pk_task_selection PRIMARY KEY,
      actor_id uuid NOT NULL CONSTRAINT uq_task_selection_actor_id UNIQUE CONSTRAINT fk_task_selection_actor_id REFERENCES "drop".app_user(id),
      task_id uuid NOT NULL CONSTRAINT uq_task_selection_task_id UNIQUE,
      allocation_id uuid NOT NULL CONSTRAINT uq_task_selection_allocation_id UNIQUE CONSTRAINT fk_task_selection_allocation_id REFERENCES "drop".gripper_allocation(id),
      picked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT fk_selection_task_allocation FOREIGN KEY(task_id,allocation_id) REFERENCES "drop".task(id,allocation_id));

REVOKE ALL ON "drop".task_selection FROM PUBLIC;

UPDATE alembic_version SET version_num='0004_completion_identity' WHERE alembic_version.version_num = '0003_gripper_identity';

-- Running upgrade 0004_completion_identity -> 0005_dashboard_catalogue

CREATE TABLE "drop".site_environment (environment_id uuid PRIMARY KEY REFERENCES "drop".environment(id), site_id uuid NOT NULL REFERENCES "drop".site(id));

CREATE TABLE "drop".site_shift (shift_id uuid PRIMARY KEY REFERENCES "drop".shift(id), site_id uuid NOT NULL REFERENCES "drop".site(id));

CREATE INDEX ix_site_environment_site ON "drop".site_environment(site_id);

CREATE INDEX ix_site_shift_site ON "drop".site_shift(site_id);

CREATE UNIQUE INDEX uq_site_normalized_name ON "drop".site(lower(btrim(name)));

INSERT INTO "drop".site(id,name) SELECT gen_random_uuid(),name FROM (VALUES ('Site-1(BNB)'),('Site-2(Cafe/Restraunt)'),('Factory(Paragon)')) AS v(name) ON CONFLICT DO NOTHING;

REVOKE ALL ON "drop".site_environment, "drop".site_shift FROM PUBLIC;

UPDATE alembic_version SET version_num='0005_dashboard_catalogue' WHERE alembic_version.version_num = '0004_completion_identity';

COMMIT;

