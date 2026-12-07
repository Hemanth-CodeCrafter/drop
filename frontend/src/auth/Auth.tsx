import {createContext,useContext,useEffect,useMemo,useState,type ReactNode} from 'react';
import {createClient,type Session} from '@supabase/supabase-js';
import {useQueryClient} from '@tanstack/react-query';
import {createApi,type Api} from '../api/client';
import type {User} from '../api/types';
import {validateConfig,validatePilotConfig} from './config';
import {listProfiles,registerProfile,pilotSelection,pilotStorageKey,validProfileId} from './pilot';
const pilotRequested=import.meta.env.VITE_DROP_LOCAL_PILOT==='1';
const pilotConfig=validatePilotConfig(import.meta.env,window.location.origin);
const config=pilotRequested?null:validateConfig(import.meta.env);
const supabase=config?createClient(config.supabase,config.key):null;
interface AuthValue {configured:boolean;loading:boolean;actorId:string|null;pilot:boolean;api:Api|null;signIn:(email:string,password:string)=>Promise<void>;signOut:()=>Promise<void>;listOperators:()=>Promise<User[]>;registerOperator:(name:string)=>Promise<User>;selectOperator:(id:string)=>void}
const Context=createContext<AuthValue|null>(null);
export function AuthProvider({children}:{children:ReactNode}){
 const [session,setSession]=useState<Session|null>(null);const [loading,setLoading]=useState(!!supabase);const [pilotId,setPilotId]=useState<string|null>(()=>pilotConfig?pilotSelection():null);const cache=useQueryClient();
 useEffect(()=>{if(!supabase)return;let previous:string|null=null;const {data:{subscription}}=supabase.auth.onAuthStateChange((_event,next)=>{const current=next?.user.id??null;if(previous!==current){cache.clear();previous=current}setSession(next);setLoading(false)});return()=>subscription.unsubscribe()},[cache]);
 useEffect(()=>{if(!pilotConfig)return;const listener=(e:StorageEvent)=>{if(e.key===pilotStorageKey||e.key===null){cache.clear();window.location.replace('/')}};window.addEventListener('storage',listener);return()=>window.removeEventListener('storage',listener)},[cache]);
 const actorId=pilotConfig?pilotId:session?.user.id??null;
 // The request must use the identity that owns the mounted workspace.
 const api=useMemo(()=>{
  if(!actorId)return null;
  if(pilotConfig)return createApi(pilotConfig.api,async()=>pilotSelection()===actorId?`pilot:${actorId}`:null);
  if(!config||!supabase)return null;
  const client=supabase;
  return createApi(config.api,async()=>{
   const {data,error}=await client.auth.getSession();
   return !error&&data.session?.user.id===actorId?data.session.access_token:null;
  });
 },[actorId]);
 const value:AuthValue={configured:!!supabase||!!pilotConfig,loading,actorId,pilot:!!pilotConfig,api,
 signIn:async(email,password)=>{if(!supabase)throw new Error('Authentication not configured');const {error}=await supabase.auth.signInWithPassword({email,password});if(error)throw new Error('Sign-in failed. Check your credentials or contact your supervisor.')},
 signOut:async()=>{if(pilotConfig){localStorage.removeItem(pilotStorageKey);setPilotId(null);cache.clear();window.location.replace('/');return}if(!supabase)return;const {error}=await supabase.auth.signOut({scope:'local'});if(error)throw new Error('Sign-out failed. Retry.');cache.clear()},
 listOperators:async()=>{if(!pilotConfig)throw new Error('Local pilot not configured');return listProfiles(pilotConfig.api)},
 registerOperator:async name=>{if(!pilotConfig)throw new Error('Local pilot not configured');return registerProfile(pilotConfig.api,name)},
 selectOperator:id=>{if(!pilotConfig||!validProfileId(id))throw new Error('Invalid local operator');localStorage.setItem(pilotStorageKey,id);cache.clear();setPilotId(id);if(window.location.pathname!=='/')window.location.replace('/')}
 };
 return <Context.Provider value={value}>{children}</Context.Provider>
}
export function useAuth(){const value=useContext(Context);if(!value)throw new Error('AuthProvider missing');return value}
