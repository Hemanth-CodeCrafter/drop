import type {Me,Catalogue,WorkSession,Gripper,Task,TaskDetail,Named,SiteCatalogue,SessionFilters,TaskFilters,SessionSummary,EquipmentInput,GenerationInput,GenerationPreview,GenerationBatch,EquipmentConfiguration,EquipmentEditInput,WorkspaceNames,ResolvedWorkspace,HistoryFilters,HistoryPageResult,HistoryOptions,HistoryDetail,CorrectionInput} from './types';
export class ApiError extends Error {constructor(public status:number,public code:string,message:string){super(message);this.name='ApiError'}}
export function createApi(base:string,getToken:()=>Promise<string|null>,transport:typeof fetch=fetch){
 const root=base.replace(/\/+$/,'');
 async function request<T>(path:string,signal?:AbortSignal,method?:'POST'|'DELETE',key?:string,body?:unknown,readOnlyPost=false):Promise<T>{
  const token=await getToken(); if(!token)throw new ApiError(401,'AUTH_REQUIRED','Sign in required.');
  if(method&&!readOnlyPost&&(!key||!key.trim()))throw new ApiError(400,'INVALID_REQUEST','Idempotency key required.');
  const headers:Record<string,string>={Authorization:`Bearer ${token}`,Accept:'application/json'};
  if(method&&key)headers['Idempotency-Key']=key;
  if(body!==undefined)headers['Content-Type']='application/json';
  const response=await transport(`${root}/api/v1${path}`,{headers,signal,cache:'no-store',credentials:'omit',redirect:'error',...(method?{method}:{}),...(body!==undefined?{body:JSON.stringify(body)}:{})});
  if(!response.ok){const body=await response.json().catch(()=>null);throw new ApiError(response.status,typeof body?.code==='string'?body.code:'HTTP_ERROR',typeof body?.message==='string'?body.message:typeof body?.detail==='string'?body.detail:`Request failed (${response.status})`)}
  return await response.json() as T;
 }
 const read=<T>(path:string,signal?:AbortSignal)=>request<T>(path,signal);
 const id=encodeURIComponent;
 const params=(filters:SessionFilters|TaskFilters|HistoryFilters)=>Object.entries(filters).filter(([,v])=>v!==undefined&&v!=='').map(([k,v])=>`&${id(k)}=${id(String(v))}`).join('');
 const post=<T>(path:string,key:string,body:unknown)=>request<T>(path,undefined,'POST',key,body);
 return {me:(signal?:AbortSignal)=>read<Me>('/me',signal),catalogue:(signal?:AbortSignal)=>read<Catalogue>('/catalogue',signal),sessions:(offset=0,signal?:AbortSignal,filters:SessionFilters={})=>read<WorkSession[]>(`/sessions?limit=50&offset=${offset}${params(filters)}`,signal),grippers:(sid:string,signal?:AbortSignal)=>read<Gripper[]>(`/sessions/${id(sid)}/grippers`,signal),tasks:(sid:string,allocation:string,offset=0,signal?:AbortSignal,filters:TaskFilters={})=>read<Task[]>(`/sessions/${id(sid)}/tasks?limit=50&offset=${offset}&allocation_id=${id(allocation)}${params(filters)}`,signal),task:(tid:string,signal?:AbortSignal)=>read<TaskDetail>(`/tasks/${id(tid)}`,signal),
  session:(sid:string,signal?:AbortSignal)=>read<WorkSession>(`/sessions/${id(sid)}`,signal),
  siteCatalogue:(site:string,signal?:AbortSignal)=>read<SiteCatalogue>(`/sites/${id(site)}/catalogue`,signal),
  summary:(sid:string,allocation:string,signal?:AbortSignal)=>read<SessionSummary>(`/sessions/${id(sid)}/summary?allocation_id=${id(allocation)}`,signal),
  createSite:(name:string,key:string)=>post<Named>('/sites',key,{name}),
  createEnvironment:(site_id:string,name:string,key:string)=>post<Named>('/environments',key,{site_id,name}),
  createWorkstation:(environment_id:string,name:string,key:string)=>post<Named>('/workstations',key,{environment_id,name}),
  createShift:(site_id:string,name:string,start_time:string,end_time:string,key:string)=>post<Named>('/shifts',key,{site_id,name,start_time,end_time}),
  openSession:(site_id:string,shift_id:string,session_date:string,key:string)=>post<WorkSession>('/sessions',key,{site_id,shift_id,session_date}),
  createEquipment:(sid:string,body:EquipmentInput,key:string)=>post<Gripper>(`/sessions/${id(sid)}/grippers`,key,body),
  equipmentSuggestions:(sid:string,signal?:AbortSignal)=>read<EquipmentConfiguration[]>(`/sessions/${id(sid)}/equipment-suggestions`,signal),
  editEquipment:(sid:string,gid:string,body:EquipmentEditInput,key:string)=>post<Gripper>(`/sessions/${id(sid)}/grippers/${id(gid)}/edit`,key,body),
  resolveWorkspace:(sid:string,body:WorkspaceNames,key:string)=>post<ResolvedWorkspace>(`/sessions/${id(sid)}/workspace`,key,body),
  previewGeneration:(sid:string,body:GenerationInput,signal?:AbortSignal)=>request<GenerationPreview>(`/sessions/${id(sid)}/generation-previews`,signal,'POST',undefined,body,true),
  generateBatch:(sid:string,body:GenerationInput,key:string)=>post<GenerationBatch>(`/sessions/${id(sid)}/generation-batches`,key,body),
  history:(filters:HistoryFilters,offset=0,signal?:AbortSignal)=>read<HistoryPageResult>(`/history?limit=50&offset=${offset}${params(filters)}`,signal),
  historyFilters:(signal?:AbortSignal)=>read<HistoryOptions>('/history/filters',signal),
  historyTask:(tid:string,signal?:AbortSignal)=>read<HistoryDetail>(`/history/tasks/${id(tid)}`,signal),
  correctAttempt:(tid:string,aid:string,body:CorrectionInput,key:string)=>post<{attempt_id:string;cycles:number;captured_minutes:number|string}>(`/history/tasks/${id(tid)}/attempts/${id(aid)}/correct`,key,body),
  recoverTask:(tid:string,selectionId:string,key:string)=>post<{task_uuid:string;recovered:boolean}>(`/history/tasks/${id(tid)}/recover`,key,{selection_id:selectionId}),
  finishAttempt:(aid:string,selectionId:string,key:string)=>post<TaskDetail>(`/attempts/${id(aid)}/finish`,key,{selection_id:selectionId}),
  completeAttempt:(aid:string,selectionId:string,cycles:number,capturedMinutes:number,key:string)=>post<TaskDetail>(`/attempts/${id(aid)}/complete`,key,{selection_id:selectionId,cycles,captured_minutes:capturedMinutes}),
  retakeTask:(tid:string,allocationId:string,expectedLast:number,key:string)=>post<TaskDetail>(`/tasks/${id(tid)}/retake`,key,{allocation_id:allocationId,expected_last:expectedLast}),
  deleteTasks:(sid:string,task_ids:string[],key:string)=>post<{deleted_ids:string[];deleted_count:number}>(`/sessions/${id(sid)}/tasks/delete`,key,{task_ids}),
  deleteTask:(tid:string,key:string)=>request<TaskDetail>(`/tasks/${id(tid)}`,undefined,'DELETE',key),
  switchGripper:(tid:string,allocationId:string,key:string)=>post<TaskDetail>(`/tasks/${id(tid)}/switch-gripper`,key,{allocation_id:allocationId}),
  pickTask:(tid:string,key:string,signal?:AbortSignal)=>request<TaskDetail>(`/tasks/${id(tid)}/pick`,signal,'POST',key),
  leaveTask:(tid:string,selectionId:string,key:string,signal?:AbortSignal)=>request<TaskDetail>(`/tasks/${id(tid)}/leave`,signal,'POST',key,{selection_id:selectionId}),
  startTask:(tid:string,allocationId:string,selectionId:string,allocatedSeconds:number|null,key:string,signal?:AbortSignal)=>request<TaskDetail>(`/tasks/${id(tid)}/start`,signal,'POST',key,{allocation_id:allocationId,selection_id:selectionId,allocated_seconds:allocatedSeconds})};
}
export type Api=ReturnType<typeof createApi>;
