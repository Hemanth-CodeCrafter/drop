import type {Me,Catalogue,WorkSession,Gripper,Task,TaskDetail} from './types';
export class ApiError extends Error {constructor(public status:number,public code:string,message:string){super(message);this.name='ApiError'}}
export function createApi(base:string,getToken:()=>Promise<string|null>,transport:typeof fetch=fetch){
 const root=base.replace(/\/+$/,'');
 async function request<T>(path:string,signal?:AbortSignal,method?:'POST',key?:string,body?:unknown):Promise<T>{
  const token=await getToken(); if(!token)throw new ApiError(401,'AUTH_REQUIRED','Sign in required.');
  if(method&&(!key||!key.trim()))throw new ApiError(400,'INVALID_REQUEST','Idempotency key required.');
  const headers:Record<string,string>={Authorization:`Bearer ${token}`,Accept:'application/json'};
  if(method&&key)headers['Idempotency-Key']=key;
  if(body!==undefined)headers['Content-Type']='application/json';
  const response=await transport(`${root}/api/v1${path}`,{headers,signal,cache:'no-store',credentials:'omit',redirect:'error',...(method?{method}:{}),...(body!==undefined?{body:JSON.stringify(body)}:{})});
  if(!response.ok){const body=await response.json().catch(()=>null);throw new ApiError(response.status,typeof body?.code==='string'?body.code:'HTTP_ERROR',typeof body?.message==='string'?body.message:typeof body?.detail==='string'?body.detail:`Request failed (${response.status})`)}
  return await response.json() as T;
 }
 const read=<T>(path:string,signal?:AbortSignal)=>request<T>(path,signal);
 const id=encodeURIComponent;
 return {me:(signal?:AbortSignal)=>read<Me>('/me',signal),catalogue:(signal?:AbortSignal)=>read<Catalogue>('/catalogue',signal),sessions:(offset=0,signal?:AbortSignal)=>read<WorkSession[]>(`/sessions?limit=50&offset=${offset}`,signal),grippers:(sid:string,signal?:AbortSignal)=>read<Gripper[]>(`/sessions/${id(sid)}/grippers`,signal),tasks:(sid:string,allocation:string,offset=0,signal?:AbortSignal)=>read<Task[]>(`/sessions/${id(sid)}/tasks?limit=50&offset=${offset}&allocation_id=${id(allocation)}`,signal),task:(tid:string,signal?:AbortSignal)=>read<TaskDetail>(`/tasks/${id(tid)}`,signal),
  pickTask:(tid:string,key:string,signal?:AbortSignal)=>request<TaskDetail>(`/tasks/${id(tid)}/pick`,signal,'POST',key),
  leaveTask:(tid:string,selectionId:string,key:string,signal?:AbortSignal)=>request<TaskDetail>(`/tasks/${id(tid)}/leave`,signal,'POST',key,{selection_id:selectionId}),
  startTask:(tid:string,allocationId:string,selectionId:string,allocatedSeconds:number|null,key:string,signal?:AbortSignal)=>request<TaskDetail>(`/tasks/${id(tid)}/start`,signal,'POST',key,{allocation_id:allocationId,selection_id:selectionId,allocated_seconds:allocatedSeconds})};
}
export type Api=ReturnType<typeof createApi>;
