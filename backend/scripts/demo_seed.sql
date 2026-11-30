-- OPTIONAL local disposable database only. Supply an actual Supabase Auth UUID
-- with psql -v auth_id=... -f scripts/demo_seed.sql. No password is stored.
BEGIN;
INSERT INTO "drop".app_user(id,auth_user_id,operator_code,display_name,role)
VALUES(gen_random_uuid(), :'auth_id'::uuid, 'DEMO-ADMIN', 'Demo Administrator', 'administrator');
INSERT INTO "drop".site(id,name) VALUES(gen_random_uuid(),'Demo site');
INSERT INTO "drop".shift(id,name,start_time,end_time) VALUES(gen_random_uuid(),'Demo shift','08:00','14:00');
INSERT INTO "drop".environment(id,name,normalized_name) VALUES(gen_random_uuid(),'Demo kitchen','demo kitchen');
INSERT INTO "drop".workstation(id,environment_id,name) SELECT gen_random_uuid(),id,'Conveyor table' FROM "drop".environment WHERE normalized_name='demo kitchen';
INSERT INTO "drop".operation(id,code,name,pattern,title_template) VALUES(gen_random_uuid(),'DEMO_SINGLE','Wiping','single','{operation} the {workstation} with {materials}');
INSERT INTO "drop".operation(id,code,name,pattern,group_size,title_template) VALUES(gen_random_uuid(),'DEMO_PAIR','Sorting','group',2,'{operation} {materials} on the {workstation}');
-- A role-based activity: two materials, exactly one task for Water + Kettle.
INSERT INTO "drop".operation(id,code,name,pattern,title_template) VALUES(gen_random_uuid(),'DEMO_POUR','Pouring','roles','POURING {content} INTO THE {destination}');
INSERT INTO "drop".operation_role(operation_id,role_key,position)
SELECT id,'content',1 FROM "drop".operation WHERE code='DEMO_POUR';
INSERT INTO "drop".operation_role(operation_id,role_key,position)
SELECT id,'destination',2 FROM "drop".operation WHERE code='DEMO_POUR';
COMMIT;
