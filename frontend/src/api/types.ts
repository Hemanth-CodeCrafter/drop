// Handwritten subset of Phase 2.3 response contracts; not generated OpenAPI types.
export type UUID=string;
export type Role='operator'|'supervisor'|'administrator';
export type TaskStatus='pending'|'in_progress'|'completed'|'incomplete'|'retake_ready'|'voided'|'deleted';
export interface User {id:UUID; operator_code:string; display_name:string; role:Role; is_active:boolean}
export interface Attempt {id:UUID; task_id:UUID; performer_id:UUID|null; attempt_number:number; state:'not_started'|'in_progress'|'completed'|'aborted'; allocated_seconds:number; started_at:string|null; ended_at:string|null; finished_at?:string|null; cycles:number|null; captured_minutes:number|string|null; invalid:boolean}
export interface ActiveSelection {id:UUID;actor_id:UUID;task_id:UUID;allocation_id:UUID;picked_at:string}
export interface Me {user:User; active_selection:ActiveSelection|null; running_attempt:Attempt|null; server_time:string}
export interface Named {id:UUID; name:string; active:boolean}
export interface Catalogue {site:Named[]; shift:(Named & {start_time:string;end_time:string})[]; environment:Named[]; workstation:(Named & {environment_id:UUID})[]; operation:(Named & {code:string;pattern:'single'|'group'|'roles';group_size:number|null;allow_repeated_materials?:boolean;title_template:string})[]; operation_roles:{operation_id:UUID;role_key:string;position:number}[]}
export interface WorkSession {id:UUID; session_date:string; site_id:UUID;shift_id:UUID;status:'open'|'closed';timezone:string;shift_start:string;shift_end:string}
export interface Gripper {id:UUID;session_id:UUID;prefix:string;umi_left:string|null;umi_right:string|null;trinet:string|null;sd_cards:string[]|null;next_task_seq:number}
export interface Task {id:UUID;generated_by?:UUID;generator_name?:string;can_delete?:boolean;session_id:UUID;allocation_id:UUID;environment_id:UUID;workstation_id:UUID|null;operation_id:UUID;status:TaskStatus;title_body:string;task_prefix:string|null;task_seq:number|null;first_started_at:string|null}
export interface SelectionNotice {code:'PREVIOUS_TASK_ABORTED'|'PREVIOUS_SELECTION_RELEASED'|'TASK_ABORTED'|'SELECTION_RELEASED';task_uuid:UUID;title?:string;returned_to_available:boolean;message:string}
export interface TaskDetail extends Task {can_switch_gripper?:boolean;replacement_task_id?:UUID|null;session_open?:boolean;title:string;task_id:string|null;time_slot?:string|null;selection_id:UUID|null;selected_by_me:boolean;provisional_task_id:string|null;provisional_title:string|null;available_to_pick:boolean;notice?:SelectionNotice|null;gripper_allocation:Gripper;attempts:(Attempt & {elapsed_seconds:number|null;device:(EquipmentConfiguration & {attempt_id:UUID})|null})[];effective_attempt_number:number|null;server_time:string;materials:{name_display:string;role_key:string|null;position:number;quantity?:number}[]}
export interface SiteCatalogue {environment:Named[];workstation:(Named & {environment_id:UUID})[];shift:Catalogue['shift']}
export interface SessionFilters {site_id?:UUID;session_date?:string;shift_id?:UUID}
export interface TaskFilters {status?:TaskStatus;search?:string;environment_id?:UUID;workstation_id?:UUID}
export interface SessionSummary {counts:Record<TaskStatus,number>;total:number}
export interface EquipmentInput {prefix:string;starting_task_number?:number;umi_left:string;umi_right:string;trinet:string|null;sd_cards:string[]}
export interface CustomOperation {name:string;pattern:'single'|'group'|'roles';group_size?:2|3;allow_repeated_materials?:boolean;role_keys:string[];title_template:string|null}
export interface GenerationInput {allocation_id:UUID;environment_id:UUID;workstation_id:UUID|null;operation_id?:UUID;custom_operation?:CustomOperation;materials:string[];role_materials:Record<string,string[]>}
export interface PlannedTask {operation_code:string;pattern:string;materials:[string|null,string][];signature:string;title_body:string;environment_id:UUID;workstation_id:UUID|null}
export interface SkippedTask {task:PlannedTask;reason:string}
export interface GenerationPreview {created:PlannedTask[];skipped:SkippedTask[];collapsed_inputs:string[]}
export interface GenerationBatch {batch:{id:UUID;created_count:number;skipped_count:number};tasks:Task[];skipped:SkippedTask[];collapsed_inputs:string[]}

// Phase 3E.1: configuration snapshots never include the previous session's prefix.
export type EquipmentConfiguration=Pick<Gripper,'umi_left'|'umi_right'|'trinet'|'sd_cards'>;
export type EquipmentSnapshot=EquipmentConfiguration & Pick<Gripper,'prefix'>;
export interface EquipmentEditInput extends EquipmentInput {reason:string;expected:EquipmentSnapshot}
export interface WorkspaceNames {environment_name:string;workstation_name:string|null}
export interface ResolvedWorkspace {environment:Named;workstation:(Named & {environment_id:UUID})|null}

export type HistoryStatus=TaskStatus|'all'|'aborted'|'selected';
export interface HistoryFilters {date_from?:string;date_to?:string;site_id?:UUID;shift_id?:UUID;performer_id?:UUID;environment_id?:UUID;workstation_id?:UUID;operation_id?:UUID;allocation_id?:UUID;status?:HistoryStatus;search?:string}
export interface HistoryRow extends Task {session_date:string;site_id:UUID;shift_id:UUID;site_name:string;shift_name:string;environment_name:string;workstation_name:string|null;operation_name:string;allocation_prefix:string;effective_attempt_number:number|null;effective_captured_minutes:number|string|null;effective_cycles:number|null;effective_performer_name:string|null}
export interface HistoryPageResult {items:HistoryRow[];has_more:boolean}
export type HistoryOptions=Record<'site'|'shift'|'environment'|'workstation'|'operation'|'performer'|'allocation',{id:UUID;name:string;operator_code?:string}[]>;
export interface MeasurementCorrection {id:UUID;field:string;old_value:string|number|null;new_value:string|number|null;reason:string;author_name:string;created_at:string}
export type HistoryAttempt=TaskDetail['attempts'][number]&{performer_name:string|null;can_correct:boolean;corrections:MeasurementCorrection[];abort_reason?:string|null;invalid_reason?:string|null};
export interface HistoryDetail extends Omit<TaskDetail,'attempts'|'gripper_allocation'> {attempts:HistoryAttempt[];gripper_allocation:Gripper|null;session:WorkSession;recovery_selection_id:UUID|null;recovery_selected_by:string|null;recovery_picked_at:string|null;site_name:string;shift_name:string;environment_name:string;workstation_name:string|null;operation_name:string}
export interface CorrectionInput {cycles:number;captured_minutes:number;reason:string;expected:{cycles:number|null;captured_minutes:number|string|null}}
