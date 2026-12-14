import {useRef,useState} from 'react';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useParams} from 'react-router-dom';
import {useAuth} from '../auth/Auth';
import {Panel,Failure,Notice} from '../components/ui';
import type {HistoryFilters,HistoryStatus,HistoryOptions,HistoryAttempt,CorrectionInput} from '../api/types';
import {completionValues,clockText} from './execution-utils';
import {TrackerCopy} from './tracker-copy';

const filterFields=[['site_id','site','Site'],['shift_id','shift','Shift'],['performer_id','performer','Performing operator'],['environment_id','environment','Environment'],['workstation_id','workstation','Workstation'],['operation_id','operation','Operation'],['allocation_id','allocation','Equipment assignment']] as const;
const statuses:HistoryStatus[]=['completed','all','incomplete','aborted','selected','pending','in_progress','retake_ready','voided','deleted'];
const time=(value:string|null|undefined)=>value?new Date(value).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'—';
export function HistoryPage(){
 const {api,actorId}=useAuth(),scope=actorId!;
 const [filters,setFilters]=useState<HistoryFilters>({status:'completed'}),[offset,setOffset]=useState(0);
 const opts=useQuery({queryKey:[scope,'history-filters'],queryFn:({signal})=>api!.historyFilters(signal)});
 const q=useQuery({queryKey:[scope,'history',filters,offset],queryFn:({signal})=>api!.history(filters,offset,signal)});
 function change<K extends keyof HistoryFilters>(key:K,value:HistoryFilters[K]){setFilters(old=>({...old,[key]:value||undefined}));setOffset(0)}
 const advancedCount=filterFields.filter(([key])=>filters[key]).length;
 return <div className="operator-page space-y-4">
  <header className="operator-heading">
   <div><h1>Task history</h1><p className="muted">Working dates and timestamps use IST.</p></div>
   <Link to="/" className="secondary inline-flex items-center">← Workspace</Link>
  </header>
  <Panel>
   <div className="history-search">
    <label>Search<input maxLength={200} placeholder="Task ID, operation or material" value={filters.search||''} onChange={e=>change('search',e.target.value)}/></label>
    <div><label htmlFor="history-status">Status</label><select id="history-status" value={filters.status} onChange={e=>change('status',e.target.value as HistoryStatus)}>{statuses.map(x=><option key={x} value={x}>{x==='selected'?'Active selections':x==='aborted'?'Has aborted attempt':x.replaceAll('_',' ')}</option>)}</select></div>
    <label>From date<input type="date" value={filters.date_from||''} onChange={e=>change('date_from',e.target.value)}/></label>
    <label>To date<input type="date" value={filters.date_to||''} onChange={e=>change('date_to',e.target.value)}/></label>
   </div>
   <div className="history-filter-actions">
    <details>
     <summary>More filters{advancedCount>0?` (${advancedCount} active)`:''}</summary>
     <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 mt-3">
      {filterFields.map(([key,kind,label])=><div key={key}><label htmlFor={`history-${key}`}>{label}</label><select id={`history-${key}`} value={filters[key]||''} onChange={e=>change(key,e.target.value)}><option value="">All</option>{opts.data?.[kind as keyof HistoryOptions].map(x=><option key={x.id} value={x.id}>{x.name}{x.operator_code?` (${x.operator_code})`:''}</option>)}</select></div>)}
     </div>
     <p className="muted mt-2">The operator filter matches any visible attempt.</p>
    </details>
    <button className="secondary" onClick={()=>{setFilters({status:'completed'});setOffset(0)}}>Reset filters</button>
   </div>
   {opts.isError&&<Failure error={opts.error} retry={()=>void opts.refetch()}/>}
  </Panel>
  {q.isPending?<Notice>Loading history…</Notice>:q.isError?<Failure error={q.error} retry={()=>void q.refetch()}/>:<Panel>
   <h2>Results</h2>
   {!q.data.items.length?<Notice>No matching tasks.</Notice>:<TrackerCopy actor={scope} key={JSON.stringify([scope,filters,offset])} items={q.data.items} load={id=>api!.historyTask(id)} performerId={filters.performer_id} renderTask={t=><>
    <div className="history-row-heading">
     <Link className="text-action font-semibold break-words" to={`/history/tasks/${t.id}`}>{t.task_seq!==null?`${t.task_prefix}-${String(t.task_seq).padStart(2,'0')} `:''}{t.title_body}</Link>
     <span className="status capitalize" data-status={t.status}>{t.status.replaceAll('_',' ')}</span>
    </div>
    <p className="muted">{t.session_date} · {t.site_name} · {t.shift_name} · Equipment {t.allocation_prefix}</p>
    <p className="muted">{t.environment_name} / {t.workstation_name??'—'} · {t.operation_name}</p>
    {t.effective_attempt_number!==null&&<p className="history-measurements">Effective attempt {t.effective_attempt_number} · {t.effective_performer_name??'—'} · {t.effective_captured_minutes??'—'} min · {t.effective_cycles??'—'} cycles</p>}
   </>}/>}
   <nav className="flex flex-wrap gap-3 items-center mt-4" aria-label="History pages">
    <button className="secondary" disabled={!offset} onClick={()=>setOffset(o=>Math.max(0,o-50))}>Previous</button>
    <span className="muted">Page {offset/50+1} · {q.data.items.length} shown</span>
    <button className="secondary" disabled={!q.data.has_more} onClick={()=>setOffset(o=>o+50)}>Next</button>
   </nav>
  </Panel>}
 </div>
}

function useHistoryCommand(){const [busy,setBusy]=useState(false),[error,setError]=useState<unknown>(null);const lock=useRef(false),retry=useRef<{signature:string;key:string}|null>(null);async function run(signature:string,fn:(key:string)=>Promise<void>){if(lock.current)return;lock.current=true;setBusy(true);setError(null);if(retry.current?.signature!==signature)retry.current={signature,key:crypto.randomUUID()};try{await fn(retry.current.key);retry.current=null}catch(e){setError(e)}finally{lock.current=false;setBusy(false)}}return {busy,error,run}}
function CorrectionForm({attempt,submit,busy}:{attempt:HistoryAttempt;submit:(body:CorrectionInput)=>void;busy:boolean}){
 const [cycles,setCycles]=useState(String(attempt.cycles??'')),[minutes,setMinutes]=useState(String(attempt.captured_minutes??'')),[reason,setReason]=useState('');
 const values=completionValues(cycles,minutes);const changed=values&&(attempt.cycles===null||attempt.captured_minutes===null||values.cycles!==attempt.cycles||values.minutes!==Number(attempt.captured_minutes));
 return <form className="space-y-2 mt-3" onSubmit={e=>{e.preventDefault();if(values&&changed&&reason.trim())submit({cycles:values.cycles,captured_minutes:values.minutes,reason:reason.trim(),expected:{cycles:attempt.cycles,captured_minutes:attempt.captured_minutes}})}}><h3>Correct completion details</h3><label>Cycles<input type="number" min="0" step="1" value={cycles} onChange={e=>setCycles(e.target.value)}/></label><label>Recorded minutes<input type="number" min="0" step="0.001" value={minutes} onChange={e=>setMinutes(e.target.value)}/></label><label>Reason<textarea className="block w-full rounded-lg border border-slate-400 p-2" required maxLength={2000} value={reason} onChange={e=>setReason(e.target.value)}/></label><button className="primary" disabled={busy||!changed||!reason.trim()}>Save correction</button></form>
}
export function HistoryTaskPage(){const {tid}=useParams();return tid?<HistoryDetailPage key={tid} tid={tid}/>:<Notice>Task not found.</Notice>}
function HistoryDetailPage({tid}:{tid:string}){
 const {api,actorId}=useAuth(),scope=actorId!,cache=useQueryClient(),cmd=useHistoryCommand();
 const [editing,setEditing]=useState<string|null>(null),[notice,setNotice]=useState('');
 const q=useQuery({queryKey:[scope,'history-task',tid],queryFn:({signal})=>api!.historyTask(tid,signal)});
 async function refresh(){await cache.invalidateQueries({queryKey:[scope]})}
 if(q.isPending)return <Notice>Loading attempts…</Notice>;if(q.isError)return <Failure error={q.error} retry={()=>void q.refetch()}/>;
 const t=q.data;
 return <div className="operator-page space-y-4"><Link to="/history" className="text-action recording-back">← Task history</Link><Panel><div className="history-row-heading"><h1>{t.title}</h1><span className="status capitalize" data-status={t.status}>{t.status.replaceAll('_',' ')}</span></div><p className="muted">{t.session.session_date} · {t.site_name} · {t.shift_name} · Session {t.session.status}</p><p>{t.environment_name} / {t.workstation_name??'—'} · {t.operation_name}</p><p>Effective attempt: {t.effective_attempt_number??'—'}{t.status==='voided'?' (voided task; excluded from productivity)':''}</p>{t.recovery_selection_id&&<p className="muted">Selected by {t.recovery_selected_by} · {time(t.recovery_picked_at)}</p>}{t.recovery_selection_id&&<button className="secondary mt-3" disabled={cmd.busy} onClick={()=>{if(window.confirm('Recover this abandoned selection? Any running or unconfirmed attempt will be aborted.'))void cmd.run(`recover:${t.recovery_selection_id}`,async key=>{await api!.recoverTask(tid,t.recovery_selection_id!,key);setNotice('Selection recovered.');await refresh()})}}>Recover abandoned selection</button>}{notice&&<Notice>{notice}</Notice>}{cmd.error!==null&&<Failure error={cmd.error} retry={()=>void q.refetch()}/>}</Panel>
 <Panel><h2>Attempt history</h2>{!t.attempts.length&&<Notice>No visible attempts.</Notice>}{[...t.attempts].reverse().map(a=><article key={a.id} className="history-attempt space-y-2"><h3>Attempt {a.attempt_number} · {a.state.replaceAll('_',' ')}{a.attempt_number===t.effective_attempt_number&&t.status!=='voided'?' · Effective result':''}{a.invalid?' · Invalid':''}</h3><p>Performed by {a.performer_name??'—'}</p><p className="muted">Start: {time(a.started_at)} · Finish: {time(a.finished_at||a.ended_at)}</p><dl className="history-attempt-metrics">
  <div><dt>Allocated</dt><dd>{clockText(a.allocated_seconds)}</dd></div>
  <div><dt>Actual</dt><dd>{a.elapsed_seconds===null?'—':clockText(a.elapsed_seconds)}</dd></div>
  <div><dt>Recorded minutes</dt><dd>{a.captured_minutes??'—'}</dd></div>
  <div><dt>Cycles</dt><dd>{a.cycles??'—'}</dd></div>
 </dl>{a.abort_reason&&<p>Abort: {a.abort_reason}</p>}{a.device?<p>UMI {a.device.umi_left??'unknown'} / {a.device.umi_right??'unknown'} · Trinet {a.device.trinet??'unknown'} · SD {a.device.sd_cards?.join(', ')||'unknown'}</p>:<p className="muted">No historical equipment snapshot.</p>}
 {a.can_correct&&<button className="secondary" disabled={cmd.busy} onClick={()=>setEditing(editing===a.id?null:a.id)}>{editing===a.id?'Cancel correction':'Correct measurements'}</button>}{editing===a.id&&a.can_correct&&<CorrectionForm key={`${a.id}:${a.cycles}:${a.captured_minutes}`} attempt={a} busy={cmd.busy} submit={body=>{void cmd.run(`correct:${a.id}:${JSON.stringify(body)}`,async key=>{await api!.correctAttempt(tid,a.id,body,key);setEditing(null);setNotice('Correction saved. Original values retained in history.');await refresh()})}}/>}
 {a.corrections.length>0&&<details><summary>Correction history ({a.corrections.length})</summary>{a.corrections.map(c=><div key={c.id} className="border-l pl-3 mt-2"><p>{c.field}: {c.old_value??'—'} → {c.new_value??'—'}</p><p className="muted">{c.author_name} · {time(c.created_at)} · {c.reason}</p></div>)}</details>}</article>)}</Panel></div>
}
