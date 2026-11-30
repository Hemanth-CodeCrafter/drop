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

COMMIT;

