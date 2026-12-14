import {ApiError} from '../api/client';
import {clearStoredConfirmation,readWorkspaceStorage,saveWorkspaceStorage,storedId,workspaceStorageKey} from './workspace-storage';
import {useEffect,useRef,useState} from 'react';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useParams,useSearchParams} from 'react-router-dom';
import {useAuth} from '../auth/Auth';
import {Failure,Notice,Panel} from '../components/ui';
import type {TaskDetail,Gripper} from '../api/types';
import {clockText,completionValues,elapsedAt,suggestedCycles,suggestedMinutes,timerSeconds,repeatAlarm,shouldAlarm} from './execution-utils';
import {RecordingIconButton,RecordingSlate} from './recording-slate';
import {useRecordingLandscape} from './recording-landscape';
// Commands share one in-flight guard; retry same payload with same key after lost response.
function useExecutionCommand(){
 const [busy,setBusy]=useState(false),[error,setError]=useState<unknown>(null);
 const lock=useRef(false),retry=useRef<{signature:string;key:string}|null>(null);
 async function run(signature:string,fn:(key:string)=>Promise<void>,requestId?:string){if(lock.current)return;lock.current=true;setBusy(true);setError(null);if(retry.current?.signature!==signature)retry.current={signature,key:crypto.randomUUID()};try{await fn(requestId??retry.current.key);retry.current=null}catch(e){setError(e)}finally{lock.current=false;setBusy(false)}}
 return {busy,error,run,clearError:setError};
}
function readTimer(key:string){try{const n=Number(localStorage.getItem(key));return Number.isInteger(n)&&n>0&&n<=86400?n:240}catch{return 240}}
function saveTimer(key:string,n:number){try{localStorage.setItem(key,String(n))}catch{/* preferences optional */}}
export function TaskPage(){const {tid}=useParams();return tid?<Execution key={tid} tid={tid}/>:<Notice>Task not found.</Notice>}
function Execution({tid}:{tid:string}){
 const {api,actorId,pilot}=useAuth(),cache=useQueryClient(),scope=actorId!;
 const [params,setParams]=useSearchParams();const [notice,setNotice]=useState('');const cmd=useExecutionCommand();
 const landscape=useRecordingLandscape();
 const [autoLandscape,setAutoLandscape]=useState(()=>window.matchMedia('(pointer: coarse)').matches);
 const confirmationKey=workspaceStorageKey(scope,pilot)+'.completion.'+tid;
 function readCompletion(){
  const saved=readWorkspaceStorage(confirmationKey);
  const key=storedId(saved.key),attempt=storedId(saved.attempt),selection=storedId(saved.selection);
  const values=completionValues(String(saved.cycles),String(saved.minutes));
  return key&&attempt&&selection&&values?{key,attempt,selection,...values}:null;
 }
 const [pendingCompletion,setPendingCompletion]=useState(readCompletion);
 const timerKey=`drop.timer.${scope}`;const [initial]=useState(()=>readTimer(timerKey));
 const [minutes,setMinutes]=useState(String(Math.floor(initial/60))),[seconds,setSeconds]=useState(String(initial%60).padStart(2,'0'));
 const [cycles,setCycles]=useState(''),[recorded,setRecorded]=useState('4');const [dest,setDest]=useState('');
 const q=useQuery({queryKey:[scope,'task',tid],queryFn:async({signal})=>({task:await api!.task(tid,signal),received:performance.now()}),refetchInterval:2000,refetchIntervalInBackground:true});
 const t=q.data?.task;const last=t?.attempts.at(-1);
 const pinned=useRef<string|null>(null);const [stale,setStale]=useState(false);
 const currentSelection=t?.selected_by_me?t.selection_id:null;
 const selection=!stale&&(!pinned.current||pinned.current===currentSelection)?currentSelection:null;
 const active=selection&&last?.state==='in_progress'?last:null;
 useEffect(()=>{if(currentSelection){if(pinned.current&&pinned.current!==currentSelection)setStale(true);else if(!pinned.current)pinned.current=currentSelection}},[currentSelection]);
 const recording=!!active&&!active.finished_at;
 const wasRecording=useRef(false);
 useEffect(()=>{
  if(!recording&&wasRecording.current)landscape.leave();
  wasRecording.current=recording;
 },[recording]);
 const recoverableCompletion=pendingCompletion?.attempt===last?.id&&pendingCompletion?.selection===selection?pendingCompletion:null;
 useEffect(()=>{
  if(!pendingCompletion||!q.isSuccess||q.isFetching||!t)return;
  const attempt=t.attempts.find(item=>item.id===pendingCompletion.attempt);
  if(attempt?.state==='completed'){
   clearStoredConfirmation(confirmationKey,pendingCompletion.key);
   setPendingCompletion(null);
   cmd.clearError(null);
   setNotice('Recording completion verified.');
  }
 },[confirmationKey,pendingCompletion,q.isFetching,q.isSuccess,t,cmd.clearError]);
 const grippers=useQuery({queryKey:[scope,'grippers',t?.session_id],queryFn:({signal})=>api!.grippers(t!.session_id,signal),enabled:!!t&&(t.status==='completed'||!!t.can_switch_gripper)});
 const [tick,setTick]=useState(()=>performance.now());useEffect(()=>{const id=window.setInterval(()=>setTick(performance.now()),200);return()=>clearInterval(id)},[]);
 const elapsed=active?.started_at&&q.data?elapsedAt(active.started_at,q.data.task.server_time,tick-q.data.received,active.finished_at):0;
 const remaining=active?active.allocated_seconds-elapsed:0;
 const audio=useRef<AudioContext|null>(null);const [audioReady,setAudioReady]=useState(false);
 function armAudio(){try{audio.current??=new AudioContext();const ctx=audio.current;void ctx.resume().then(()=>setAudioReady(ctx.state==='running')).catch(()=>{})}catch{/* visual alert always available */}}
 const alarming=shouldAlarm(active||null,remaining);
 useEffect(()=>{const ctx=audio.current;if(!alarming||!audioReady||!ctx)return;
  let current:OscillatorNode|null=null;
  const stop=()=>{if(current){try{current.stop()}catch{}current.disconnect();current=null}};
  const beep=()=>{if(ctx.state!=='running')return;stop();try{const o=ctx.createOscillator(),g=ctx.createGain();current=o;o.frequency.value=880;g.gain.value=.12;o.connect(g);g.connect(ctx.destination);o.onended=()=>{o.disconnect();g.disconnect();if(current===o)current=null};o.start();o.stop(ctx.currentTime+.2)}catch{/* visual alert remains */}};
  const cancel=repeatAlarm(beep,(fn,ms)=>window.setInterval(fn,ms),id=>window.clearInterval(id));
  return()=>{cancel();stop()};
 },[alarming,audioReady,active?.id]);
 useEffect(()=>()=>{const ctx=audio.current;audio.current=null;void ctx?.close().catch(()=>{})},[]);
 const seeded=useRef<string|null>(null);useEffect(()=>{if(last?.state==='not_started'&&seeded.current!==last.id){seeded.current=last.id;setMinutes(String(Math.floor(last.allocated_seconds/60)));setSeconds(String(last.allocated_seconds%60).padStart(2,'0'))}if(active?.finished_at&&seeded.current!==`finish:${active.id}`){seeded.current=`finish:${active.id}`;setCycles(String(suggestedCycles(active.allocated_seconds)));setRecorded(String(suggestedMinutes(active.allocated_seconds)))}},[last,active]);
 const previousSelection=useRef<string|null>(null);useEffect(()=>{if(selection)previousSelection.current=selection;else if(t&&previousSelection.current){setNotice(old=>old||'This selection is no longer active. It may have been aborted or completed in another tab.');previousSelection.current=null}},[selection,t]);
 async function refresh(result:TaskDetail){await cache.cancelQueries({queryKey:[scope,'task',tid]});if(result.selected_by_me&&result.selection_id){pinned.current=result.selection_id;setStale(false)}cache.setQueryData([scope,'task',tid],{task:result,received:performance.now()});if(result.notice)setNotice(result.notice.message);else if(result.status==='completed'&&!result.selected_by_me)setNotice('Completed result saved.');try{localStorage.setItem(`drop.execution.${scope}`,crypto.randomUUID())}catch{}void cache.invalidateQueries({queryKey:[scope],predicate:q=>!(q.queryKey[1]==='task'&&q.queryKey[2]===tid)})}
 useEffect(()=>{const onStorage=(e:StorageEvent)=>{if(e.key===`drop.execution.${scope}`)void cache.invalidateQueries({queryKey:[scope]})};window.addEventListener('storage',onStorage);return()=>window.removeEventListener('storage',onStorage)},[scope,cache]);
 const auto=useRef(false);useEffect(()=>{if(!t||auto.current||params.get('pick')!=='1')return;auto.current=true;setParams({}, {replace:true});if(t.available_to_pick)void cmd.run(`pick:${tid}`,async key=>refresh(await api!.pickTask(tid,key)))},[t,params]);
 const duration=timerSeconds(minutes,seconds),values=completionValues(cycles,recorded);
 if(q.isPending)return <Notice>Loading task…</Notice>;if(!t)return <Failure error={q.error} retry={()=>void q.refetch()}/>;
 const run=(sig:string,fn:(key:string)=>Promise<TaskDetail>)=>void cmd.run(sig,async key=>refresh(await fn(key)));
 const select=()=>{setNotice('');run(`pick:${tid}`,key=>api!.pickTask(tid,key))};
 function abort(){if(selection&&window.confirm(active?'Abort this attempt? No productivity will be recorded for this attempt.':'Release this selection?'))run(`leave:${selection}`,key=>api!.leaveTask(tid,selection!,key))}
 function start(){
  if(!duration||!selection||cmd.busy)return;
  armAudio();
  // Fullscreen must be requested during the Start gesture, before awaiting the API.
  if(autoLandscape)void landscape.enter();
  run(`start:${selection}:${duration}`,async key=>{
   try{
    const result=await api!.startTask(tid,t!.allocation_id,selection,duration,key);
    saveTimer(timerKey,duration);
    return result;
   }catch(error){
    landscape.leave();
    throw error;
   }
  });
 }

 function confirmCompletion(){
  if(!active?.finished_at||!selection)return;
  const stored=readCompletion();
  const prior=stored?.attempt===active.id&&stored.selection===selection?stored:recoverableCompletion;
  const request=prior??(values?{key:crypto.randomUUID(),attempt:active.id,selection,...values}:null);
  if(!request)return;
  void cmd.run(`complete:${request.attempt}`,async key=>{
   saveWorkspaceStorage(confirmationKey,request);
   setPendingCompletion(request);
   let result:TaskDetail;
   try {
    result=await api!.completeAttempt(request.attempt,request.selection,request.cycles,request.minutes,key);
   } catch(error) {
    if(error instanceof ApiError&&error.status>=400&&error.status<500&&![408,429].includes(error.status)){
     clearStoredConfirmation(confirmationKey,key);
     setPendingCompletion(null);
    }
    throw error;
   }
   clearStoredConfirmation(confirmationKey,key);
   setPendingCompletion(null);
   await refresh(result);
  },request.key);
 }
 function retake(allocation:Gripper['id']){if(!last)return;void cmd.run(`retake:${allocation}:${last.attempt_number}`,async key=>{const result=await api!.retakeTask(tid,allocation,last.attempt_number,key);if(result.id!==tid){window.location.assign(`/tasks/${result.id}?pick=1`);return}await refresh(result);setNotice('Retake prepared. Pick it to start a new attempt with the same Task ID.')})}
 const destination=grippers.data?.find(x=>x.id===dest&&x.id!==t.allocation_id);
 function switchGripper(){
  if(!destination)return;
  const nextId=destination.prefix+'-'+String(destination.next_task_seq).padStart(2,'0');
  if(!window.confirm(`Move unfinished work to gripper ${destination.prefix}? Its current next Task ID is ${nextId}.`))return;
  void cmd.run(`switch-gripper:${destination.id}`,async key=>{
   const next=await api!.switchGripper(tid,destination.id,key);
   await cache.invalidateQueries({queryKey:[scope]});
   window.location.assign(`/tasks/${next.id}`);
  });
 }
 const stage=stale?'Selection changed':active?(active.finished_at?'Awaiting confirmation':'Recording'):
  selection?'Ready to start':t.available_to_pick?'Ready to pick':t.status.replaceAll('_',' ');
 const stageTone=active?(active.finished_at?'awaiting':'in_progress'):t.status;
 return <div className="operator-page recording-page space-y-4" ref={landscape.element}>
 {recording&&active?<div className="slate-screen">
  <RecordingSlate title={t.provisional_title??t.title} remaining={remaining} controls={<>
   <fieldset className="slate-actions" disabled={cmd.busy||q.isError||q.fetchStatus==='paused'}>
    <RecordingIconButton label="Finish" onClick={()=>run(`finish:${active.id}`,key=>api!.finishAttempt(active.id,selection!,key))}>■</RecordingIconButton>
    <RecordingIconButton label="Abort" onClick={abort}>×</RecordingIconButton>
    <RecordingIconButton label="Enable alarm sound" pressed={audioReady} onClick={armAudio}>♪</RecordingIconButton>
   </fieldset>
   <RecordingIconButton label={landscape.fullscreen?'Exit fullscreen':'Fullscreen landscape'} onClick={()=>landscape.fullscreen?landscape.leave():void landscape.enter()}>⛶</RecordingIconButton>
  </>} feedback={<>
   {landscape.manualRotation&&<p className="slate-rotate-hint" role="status">Rotate your phone for landscape.</p>}
   {(q.isError||q.fetchStatus==='paused')&&<Notice>Connection unavailable. Showing the last known execution state; reconnect before submitting changes. The server clock continues.</Notice>}
   {cmd.error!=null&&<Failure error={cmd.error}/>}
  </>}/>

 </div>:<>
 <Link to="/" className="text-action recording-back">← Workspace</Link>
 {notice&&<Notice>{notice}</Notice>}
 {(q.isError||q.fetchStatus==='paused')&&<Notice>Connection unavailable. Showing the last known execution state; reconnect before submitting changes. The server clock continues.</Notice>}
 {cmd.error!=null&&<Failure error={cmd.error}/>}
 <div className="recording-layout">
 <Panel>
 <div className="recording-heading">
  <span className="status capitalize" data-status={stageTone}>{stage}</span>
  <h1>{t.provisional_title??t.title}</h1>
  {t.provisional_task_id&&<p className="muted">The Task ID is provisional until completion.</p>}
 </div>
 {t.replacement_task_id&&<Notice>This work moved to another gripper. <Link className="text-action underline" to={`/tasks/${t.replacement_task_id}`}>Open replacement task</Link></Notice>}
 <p className="recording-equipment">Gripper {t.gripper_allocation.prefix} · UMI {t.gripper_allocation.umi_left??'unknown'} / {t.gripper_allocation.umi_right??'unknown'} · Trinet {t.gripper_allocation.trinet??'—'}</p>
 <fieldset disabled={cmd.busy||q.isError||q.fetchStatus==='paused'} className="recording-controls space-y-4">
 {stale&&currentSelection&&<><Notice>A newer selection exists. This tab cannot control it until you explicitly recover it.</Notice><button className="secondary" onClick={()=>{pinned.current=currentSelection;setStale(false);setNotice('Recovered current selection.');armAudio()}}>Recover current selection</button></>}
 {!selection&&!t.available_to_pick&&['pending','incomplete','retake_ready','in_progress'].includes(t.status)&&!currentSelection&&<Notice>This task is not currently available to pick. It may be selected by another operator or the session may be closed.</Notice>}
 {!selection&&t.available_to_pick&&<button className="primary" onClick={select}>{t.status==='incomplete'?'Start Again / Pick':t.status==='retake_ready'?'Pick retake':'Pick task'}</button>}
 {selection&&!active&&<><h2>Set countdown</h2><div className="grid grid-cols-2 gap-3"><div><label htmlFor="timer-min">Minutes</label><input id="timer-min" type="number" min="0" max="1440" value={minutes} onChange={e=>setMinutes(e.target.value)}/></div><div><label htmlFor="timer-sec">Seconds</label><input id="timer-sec" type="number" min="0" max="59" value={seconds} onChange={e=>setSeconds(e.target.value)}/></div></div><label className="flex items-center gap-2"><input type="checkbox" className="!w-5 !min-h-5" checked={autoLandscape} onChange={e=>setAutoLandscape(e.target.checked)}/> Try landscape when starting</label><button className="primary" disabled={!duration} onClick={start}>Start</button><button className="secondary ml-2" onClick={abort}>Release selection</button></>}

 {active?.finished_at&&<><h2>Confirm completion</h2><p className="muted">Allocated {clockText(active.allocated_seconds)} · Actual {clockText(active.elapsed_seconds??elapsed)}</p><div className="grid gap-3 sm:grid-cols-2"><div><label htmlFor="cycles">Completed cycles</label><input id="cycles" type="number" min="0" step="1" value={recoverableCompletion?.cycles??cycles} disabled={!!recoverableCompletion} onChange={e=>setCycles(e.target.value)}/></div><div><label htmlFor="captured">Recorded duration (minutes)</label><input id="captured" type="number" min="0" step="0.5" value={recoverableCompletion?.minutes??recorded} disabled={!!recoverableCompletion} onChange={e=>setRecorded(e.target.value)}/></div></div>{recoverableCompletion&&<Notice>Completion is unverified. Retry with the original recording details.</Notice>}<button className="primary" disabled={!values&&!recoverableCompletion} onClick={confirmCompletion}>{recoverableCompletion?'Retry completion':'Confirm completion'}</button><button className="secondary ml-2" onClick={abort}>Abort</button></>}
 {t.session_open!==false&&t.status==='completed'&&last&&<><button className="primary" onClick={()=>retake(t.allocation_id)}>Retake</button><div><label htmlFor="repeat-equipment">Repeat with different equipment</label><select id="repeat-equipment" value={dest} onChange={e=>setDest(e.target.value)}><option value="">Select equipment</option>{grippers.data?.filter(x=>x.id!==t.allocation_id).map(x=><option key={x.id} value={x.id}>{x.prefix} · UMI {x.umi_left}/{x.umi_right}</option>)}</select><button className="secondary mt-2" disabled={!dest} onClick={()=>retake(dest)}>Create repeat task</button></div></>}
 {t.can_switch_gripper&&<div><label htmlFor="switch-gripper">Move unfinished work to another gripper</label><select id="switch-gripper" value={dest} onChange={e=>setDest(e.target.value)}><option value="">Select equipment</option>{grippers.data?.filter(x=>x.id!==t.allocation_id).map(x=><option key={x.id} value={x.id}>{x.prefix} · UMI {x.umi_left}/{x.umi_right} · Next ID {x.prefix}-{String(x.next_task_seq).padStart(2,'0')}</option>)}</select><button className="secondary mt-2" disabled={!destination} onClick={switchGripper}>Switch gripper</button></div>}
 {t.can_delete===true&&!active&&<button className="secondary" onClick={()=>{if(window.confirm('Delete this uncompleted task? Attempt history is retained.'))run(`delete:${tid}`,key=>api!.deleteTask(tid,key))}}>Delete uncompleted task</button>}
 </fieldset></Panel><aside className="recording-history" aria-label="Attempt history"><Panel><h2>Attempt history</h2><Link className="text-action" to={`/history/tasks/${tid}`}>View full history and corrections →</Link>{!t.attempts.length?<p>No attempts yet.</p>:<ul className="divide-y">{t.attempts.map(a=><li className="py-3" key={a.id}>Attempt {a.attempt_number} · {a.state.replaceAll('_',' ')}{a.attempt_number===t.effective_attempt_number?' · Effective result':''}<p className="muted">Elapsed: {a.elapsed_seconds??'—'} seconds · Captured: {a.captured_minutes??'—'} min · Cycles: {a.cycles??'—'}</p>{a.device?<p className="muted">Recorded equipment: UMI {a.device.umi_left??'unknown'} / {a.device.umi_right??'unknown'} · Trinet {a.device.trinet??'—'} · SD {a.device.sd_cards?.join(', ')||'—'}</p>:<p className="muted">No historical equipment snapshot recorded for this attempt.</p>}</li>)}</ul>}</Panel></aside></div></>}</div>
}
