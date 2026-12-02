export function validateConfig(env:Record<string,string|undefined>){
 const api=env.VITE_API_URL, supabase=env.VITE_SUPABASE_URL, key=env.VITE_SUPABASE_ANON_KEY;
 if(!api||!supabase||!key||key.startsWith('YOUR-')||supabase.includes('YOUR-PROJECT'))return null;
 try {const a=new URL(api),s=new URL(supabase);const local=['localhost','127.0.0.1'].includes(a.hostname);if((a.protocol!=='https:'&&!(local&&a.protocol==='http:'))||s.protocol!=='https:'||[a,s].some(u=>u.username||u.password||u.search||u.hash||u.pathname!=='/'))return null;
 if(key.startsWith('sb_secret_'))return null;
 if(key.split('.').length===3){try {const payload=key.split('.')[1].replace(/-/g,'+').replace(/_/g,'/');if(JSON.parse(atob(payload)).role!=='anon')return null;}catch{return null;}}
 else if(!key.startsWith('sb_publishable_'))return null;
 return {api:a.origin,supabase:s.origin,key};}catch{return null}
}

// Explicit local mode; refuse remote origins and never fall back to an unauthenticated remote API.
export function validatePilotConfig(env:Record<string,string|undefined>,origin:string){
 if(env.VITE_DROP_LOCAL_PILOT!=='1'||origin!=='http://127.0.0.1:5173'||env.VITE_API_URL!=='http://127.0.0.1:8000')return null;
 return {api:env.VITE_API_URL};
}
