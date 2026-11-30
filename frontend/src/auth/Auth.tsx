import {createContext,useContext,useEffect,useMemo,useState,type ReactNode} from 'react';
import {createClient,type Session} from '@supabase/supabase-js';
import {useQueryClient} from '@tanstack/react-query';
import {createApi,type Api} from '../api/client';
import {validateConfig} from './config';
const config=validateConfig(import.meta.env);
const supabase=config?createClient(config.supabase,config.key):null;
interface AuthValue {configured:boolean;loading:boolean;session:Session|null;api:Api|null;signIn:(email:string,password:string)=>Promise<void>;signOut:()=>Promise<void>}
const Context=createContext<AuthValue|null>(null);
export function AuthProvider({children}:{children:ReactNode}){
 const [session,setSession]=useState<Session|null>(null);const [loading,setLoading]=useState(!!supabase);const cache=useQueryClient();
 useEffect(()=>{if(!supabase)return;let previous:string|null=null;const {data:{subscription}}=supabase.auth.onAuthStateChange((_event,next)=>{const current=next?.user.id??null;if(previous!==current){cache.clear();previous=current}setSession(next);setLoading(false)});return()=>subscription.unsubscribe()},[cache]);
 const api=useMemo(()=>config&&supabase?createApi(config.api,async()=>{const {data,error}=await supabase!.auth.getSession();return error?null:data.session?.access_token??null}):null,[]);
 const value:AuthValue={configured:!!supabase,loading,session,api,signIn:async(email,password)=>{if(!supabase)throw new Error('Authentication not configured');const {error}=await supabase.auth.signInWithPassword({email,password});if(error)throw new Error('Sign-in failed. Check your credentials or contact your supervisor.')},signOut:async()=>{if(!supabase)return;const {error}=await supabase.auth.signOut({scope:'local'});if(error)throw new Error('Sign-out failed. Retry.');cache.clear()}};
 return <Context.Provider value={value}>{children}</Context.Provider>
}
export function useAuth(){const value=useContext(Context);if(!value)throw new Error('AuthProvider missing');return value}
