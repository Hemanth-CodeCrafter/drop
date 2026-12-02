import type {User} from '../api/types';
import {ApiError} from '../api/client';
export const pilotStorageKey='drop.local-pilot.operator';
export function validProfileId(id:string|null):id is string{return !!id&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)}
export function pilotSelection(){try{const id=localStorage.getItem(pilotStorageKey);return validProfileId(id)?id:null}catch{return null}}
export async function pilotRequest<T>(base:string,name?:string,transport:typeof fetch=fetch):Promise<T>{
 const headers:Record<string,string>={'X-DROP-Pilot':'1',Accept:'application/json'};
 if(name!==undefined)headers['Content-Type']='application/json';
 const response=await transport(`${base}/api/v1/pilot/operators`,{headers,cache:'no-store',credentials:'omit',redirect:'error',...(name===undefined?{}:{method:'POST',body:JSON.stringify({name})})});
 if(!response.ok){const body=await response.json().catch(()=>null);throw new ApiError(response.status,body?.code??'PILOT_ERROR',body?.message??body?.detail??'Local pilot request failed')}
 return await response.json() as T;
}
export const listProfiles=(base:string)=>pilotRequest<User[]>(base);
export const registerProfile=(base:string,name:string)=>pilotRequest<User>(base,name);
