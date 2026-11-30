import type {Me,Catalogue,WorkSession,Gripper,Task,TaskDetail} from './types';
export class ApiError extends Error {constructor(public status:number,public code:string,message:string){super(message);this.name='ApiError'}}
export function createApi(base:string,getToken:()=>Promise<string|null>,transport:typeof fetch=fetch){
 const root=base.replace(/\/+$/,'');
 async function read<T>(path:string,signal?:AbortSignal):Promise<T>{
  const token=await getToken(); if(!token)throw new ApiError(401,'AUTH_REQUIRED','Sign in required.');
  const response=await transport(`${root}/api/v1${path}`,{headers:{Authorization:`Bearer ${token}`,Accept:'application/json'},signal,cache:'no-store',credentials:'omit',redirect:'error'});
  if(!response.ok){const body=await response.json().catch(()=>null);throw new ApiError(response.status,typeof body?.code==='string'?body.code:'HTTP_ERROR',typeof body?.message==='string'?body.message:typeof body?.detail==='string'?body.detail:`Request failed (${response.status})`)}
  return await response.json() as T;
 }
 const id=encodeURIComponent;
 return {me:(signal?:AbortSignal)=>read<Me>('/me',signal),catalogue:(signal?:AbortSignal)=>read<Catalogue>('/catalogue',signal),sessions:(offset=0,signal?:AbortSignal)=>read<WorkSession[]>(`/sessions?limit=50&offset=${offset}`,signal),grippers:(sid:string,signal?:AbortSignal)=>read<Gripper[]>(`/sessions/${id(sid)}/grippers`,signal),tasks:(sid:string,allocation:string,offset=0,signal?:AbortSignal)=>read<Task[]>(`/sessions/${id(sid)}/tasks?limit=50&offset=${offset}&allocation_id=${id(allocation)}`,signal),task:(tid:string,signal?:AbortSignal)=>read<TaskDetail>(`/tasks/${id(tid)}`,signal)};
}
export type Api=ReturnType<typeof createApi>;
