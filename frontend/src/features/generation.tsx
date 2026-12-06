import {clearStoredConfirmation,readWorkspaceStorage,saveWorkspaceStorage,storedId,storedText} from './workspace-storage';
import {useEffect,useRef,useState} from 'react';
import type {Api} from '../api/client';
import type {Catalogue,SiteCatalogue,GenerationInput,GenerationPreview,GenerationBatch} from '../api/types';
import {Panel,Notice,Failure} from '../components/ui';
import {generationInput,inputError,operationRoles,customInput,customError,roleKey,workspaceNames,workspaceNameError,workstationSuggestions,subjectTitleTemplate} from './generation-utils';
export function GenerationPanel({api,sid,allocation,draftKey,catalogue,siteCatalogue,onGenerated,onWorkspaceSaved}:{api:Api;sid:string;allocation:string;draftKey:string;catalogue:Catalogue;siteCatalogue:SiteCatalogue;onGenerated:()=>void;onWorkspaceSaved:()=>void}){
 const [saved]=useState(()=>readWorkspaceStorage(draftKey));
 const [env,setEnv]=useState(()=>storedText(saved.env)),[station,setStation]=useState(()=>storedText(saved.station));
 const [opId,setOpId]=useState(()=>storedId(saved.opId)),[text,setText]=useState(()=>storedText(saved.text));
 const [roleText,setRoleText]=useState<Record<string,string>>(()=>Object.fromEntries(
  Array.from({length:30},(_,i)=>[String(i),storedText((saved.roleText as Record<string,unknown>|null)?.[i])])
 ));
 const confirmationKey=draftKey+'.confirmation';
 type Confirmation={body:GenerationInput;key:string};
 function readConfirmation():Confirmation|null {
  const saved=readWorkspaceStorage(confirmationKey);
  const body=saved.body as GenerationInput|undefined;
  const key=storedId(saved.key);
  return key&&body?.allocation_id===allocation&&storedId(body.environment_id)&&Array.isArray(body.materials)&&body.role_materials
   ?{key,body}:null;
 }
 const [pending,setPending]=useState(readConfirmation);
 const [preview,setPreview]=useState<(Confirmation&{result:GenerationPreview})|null>(null),[result,setResult]=useState<GenerationBatch|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState<unknown>(null);
 const lock=useRef(false);
 const [name,setName]=useState(()=>storedText(saved.name));
 const [pattern,setPattern]=useState<'single'|'group'|'roles'>(()=>saved.pattern==='group'||saved.pattern==='roles'?saved.pattern:'single');
 const [groupSize,setGroupSize]=useState(()=>typeof saved.groupSize==='number'&&Number.isInteger(saved.groupSize)&&saved.groupSize>=2&&saved.groupSize<=30?saved.groupSize:2);
 const [allowRepeated,setAllowRepeated]=useState(saved.allowRepeated===true);
 const [roleNames,setRoleNames]=useState(()=>Array.isArray(saved.roleNames)&&saved.roleNames.length>=2?saved.roleNames.slice(0,30).map(storedText):['content','destination']);
 const [template,setTemplate]=useState(()=>storedText(saved.template)),[subject,setSubject]=useState(()=>storedText(saved.subject));
 useEffect(()=>{
  saveWorkspaceStorage(draftKey,{env,station,opId,text,roleText,name,pattern,groupSize,allowRepeated,roleNames,template,subject});
 },[draftKey,env,station,opId,text,roleText,name,pattern,groupSize,allowRepeated,roleNames,template,subject]);
 const op=catalogue.operation.find(o=>o.id===opId&&o.active),roles=operationRoles(catalogue,opId);
 const defaultFormat=!template.trim()||template.trim()==='{operation} {materials}';
 const effectiveTemplate=pattern!=='roles'&&defaultFormat&&subject.trim()?subjectTitleTemplate(subject,!!station.trim()):template;
 const usePreset=!!op&&name===op.name&&pattern===op.pattern&&(pattern!=='group'||(groupSize===(op.group_size??2)&&allowRepeated===!!op.allow_repeated_materials))&&effectiveTemplate===op.title_template&&(pattern!=='roles'||JSON.stringify(roleNames.map(roleKey))===JSON.stringify(roles));
 const makeBody=(environmentId:string,stationId:string)=>usePreset&&op?generationInput(allocation,environmentId,stationId,op,roles,text,Object.fromEntries(roles.map((r,i)=>[r,roleText[String(i)]??'']))):customInput(allocation,environmentId,stationId,name,pattern,roleNames,effectiveTemplate,text,roleText,groupSize,allowRepeated);
 const workspace=workspaceNames(env,station);
 // Only local validation uses name strings; the generation API receives resolved UUIDs.
 const draft=makeBody(workspace.environment_name,workspace.workstation_name??'');
 const validation=workspaceNameError(workspace)??(usePreset&&op?inputError(draft,op):pattern==='group'&&groupSize!==2&&groupSize!==3?'Select two or three materials to create a new preset.':customError(draft));
 function loadPreset(id:string){const selected=catalogue.operation.find(o=>o.id===id);setOpId(id);setSubject('');setName(selected?.name??'');setPattern(selected?.pattern??'single');setGroupSize(selected?.group_size??2);setAllowRepeated(!!selected?.allow_repeated_materials);setTemplate(selected?.title_template??'');setRoleNames(selected?.pattern==='roles'?operationRoles(catalogue,id):['content','destination']);setText('');setRoleText({});changed()}
 function changed(){setPreview(null);setResult(null);setError(null)}
 async function run(fn:()=>Promise<void>){if(lock.current)return;lock.current=true;setBusy(true);setError(null);try{await fn()}catch(e){setError(e)}finally{lock.current=false;setBusy(false)}}
 async function plan(){if(validation)return;setPreview(null);setResult(null);await run(async()=>{const resolved=await api.resolveWorkspace(sid,workspace,crypto.randomUUID());onWorkspaceSaved();const body=makeBody(resolved.environment.id,resolved.workstation?.id??'');const r=await api.previewGeneration(sid,body);setPreview({body,result:r,key:crypto.randomUUID()})})}
 async function commit(){
  const stored=readConfirmation();
  if(stored&&stored.key!==pending?.key){
   setPending(stored);
   return;
  }
  const request=pending??preview;
  if(!request)return;
  await run(async()=>{
   const {body,key}=request;
   saveWorkspaceStorage(confirmationKey,{body,key});
   setPending({body,key});
   const response=await api.generateBatch(sid,body,key);
   clearStoredConfirmation(confirmationKey,key);
   setPending(null);setPreview(null);setResult(response);onGenerated();
  });
 }
 const frozen=busy||!!pending;
 return <Panel><h2>Generate tasks</h2><p className="muted">Enter only materials for this batch. Existing tasks are checked for duplicates, not reused as inputs. IDs are assigned only on completion.</p>
 <fieldset disabled={frozen} className="space-y-3 mt-3"><div><label htmlFor="gen-env">Environment</label><input id="gen-env" list="gen-env-names" maxLength={200} value={env} onChange={e=>{setEnv(e.target.value);setStation('');changed()}} placeholder="Enter or select an environment"/><datalist id="gen-env-names">{siteCatalogue.environment.filter(x=>x.active).map(x=><option key={x.id} value={x.name}/>)}</datalist></div>
 <div><label htmlFor="gen-station">Workstation / recording surface (optional)</label><input id="gen-station" list="gen-station-names" maxLength={200} value={station} onChange={e=>{setStation(e.target.value);changed()}} placeholder="e.g. Sorting Table"/><datalist id="gen-station-names">{workstationSuggestions(siteCatalogue,env).map(x=><option key={x} value={x}/>)}</datalist><p className="muted">The default task title includes this workstation when supplied. New workspace names are saved when you preview. No tasks are created until confirmation.</p></div>
 <div><label htmlFor="gen-op">Reuse saved operation preset (optional)</label><select id="gen-op" value={opId} onChange={e=>loadPreset(e.target.value)}><option value="">New operation / custom settings</option>{catalogue.operation.filter(x=>x.active).sort((a,b)=>a.name.localeCompare(b.name)).map(x=><option key={x.id} value={x.id}>{x.name} · {x.pattern==='group'?`${x.group_size??2}-item combinations${x.allow_repeated_materials?" (repetition allowed)":""}`:x.pattern} · {x.title_template}</option>)}</select></div>
 <div><label htmlFor="gen-name">Task type / operation</label><input id="gen-name" list="gen-names" maxLength={200} value={name} onChange={e=>{setName(e.target.value);if(opId){setOpId('');setTemplate('')}changed()}} placeholder="e.g. Stacking, folding, packing"/><datalist id="gen-names">{[...new Set(catalogue.operation.filter(x=>x.active).map(x=>x.name))].sort().map(n=><option key={n} value={n}/>)}</datalist></div>
 <div><label htmlFor="gen-pattern">Material generation pattern</label><select id="gen-pattern" value={pattern==='group'?(groupSize===2?'group':groupSize===3?'group3':'group-other'):pattern} onChange={e=>{const value=e.target.value;setPattern(value==='group3'||value==='group-other'?'group':value as typeof pattern);setGroupSize(value==='group3'?3:value==='group-other'?(op?.group_size??2):2);setAllowRepeated(false);setTemplate('');setSubject('');setText('');setRoleText({});changed()}}><option value="single">Individual materials</option><option value="group">Two-item combinations</option><option value="group3">Three-item combinations</option>{op?.pattern==='group'&&op.group_size&&op.group_size>3&&<option value="group-other">Existing {op.group_size}-item combination preset</option>}<option value="roles">Role-based materials</option></select>{pattern==='group'&&(groupSize===2||groupSize===3)&&<><label className="flex items-center gap-2"><input type="checkbox" className="w-4 h-4 min-h-0 p-0" checked={allowRepeated} onChange={e=>{setAllowRepeated(e.target.checked);changed()}}/>Allow repeated materials</label><p className="muted">{allowRepeated?'A material can appear more than once in a task. Ensure enough physical items are available.':'Each task uses distinct materials.'} Order does not matter. Maximum 500 combinations per batch.</p></>}</div>
 {pattern!=='roles'&&defaultFormat&&<div><label htmlFor="gen-subject">Object category (optional title text)</label><input id="gen-subject" maxLength={200} value={subject} onChange={e=>{setSubject(e.target.value);changed()}} placeholder="e.g. Biscuits"/><p className="muted">Use this to describe a single object category with colour or variant materials. This changes the title only; use distinct full material names when different objects share a colour in the same workspace.</p></div>}
 {pattern==='roles'?<><p className="muted">Name each role and enter its materials, one per line. Each valid assignment creates one task.</p>{roleNames.map((r,i)=><div key={i} className="space-y-2"><label htmlFor={`gen-role-name-${i}`}>Role {i+1} name</label><input id={`gen-role-name-${i}`} value={r} onChange={e=>{setRoleNames(old=>old.map((v,j)=>i===j?e.target.value:v));changed()}}/><label htmlFor={`gen-role-${i}`}>Materials for {r||`role ${i+1}`}</label><textarea className="w-full border rounded p-2" id={`gen-role-${i}`} rows={3} value={roleText[String(i)]??''} onChange={e=>{setRoleText(old=>({...old,[String(i)]:e.target.value}));changed()}}/><button type="button" className="secondary" disabled={roleNames.length<=2} onClick={()=>{setRoleNames(old=>old.filter((_,j)=>i!==j));setRoleText(old=>Object.fromEntries(roleNames.filter((_,j)=>i!==j).map((_,j)=>[String(j),old[String(j<i?j:j+1)]??''])));changed()}}>Remove role</button></div>)}<button type="button" className="secondary" disabled={roleNames.length>=30} onClick={()=>{setRoleNames(old=>[...old,'']);changed()}}>Add role</button></>:<div><label htmlFor="gen-materials">Materials (one per line)</label><textarea className="w-full border rounded p-2" id="gen-materials" rows={5} value={text} onChange={e=>{setText(e.target.value);changed()}}/></div>}
 <details><summary>Optional task title format</summary><label htmlFor="gen-template">Title template</label><input id="gen-template" maxLength={1000} value={template} placeholder="{operation} {materials}" onChange={e=>{setTemplate(e.target.value);changed()}}/><p className="muted">Use {'{operation}'}, {'{materials}'}, {'{workstation}'}{pattern==='roles'?`, or named roles: ${roleNames.map(r=>`{${roleKey(r)}}`).join(', ')}`:''}. Example: {'{operation} {content} INTO THE {destination}'}. Leave blank to use the default or object-category format. A custom format overrides the object category.</p></details>
 <button className="primary" type="button" disabled={!!validation||frozen} onClick={()=>void plan()}>Save workspace &amp; preview tasks</button>{validation&&<p className="muted">{validation}</p>}</fieldset>
 {error!==null&&<Failure error={error}/>}
 {preview&&<div className="space-y-3 mt-4"><h3>Preview: {preview.result.created.length} new · {preview.result.skipped.length} duplicates</h3>{preview.result.collapsed_inputs.length>0&&<Notice>Repeated input names: {preview.result.collapsed_inputs.join(', ')}</Notice>}<ul className="max-h-64 overflow-auto divide-y">{preview.result.created.map(t=><li key={t.signature} className="py-2">{t.title_body}</li>)}{preview.result.skipped.map(t=><li key={t.task.signature} className="py-2 muted">Skipped: {t.task.title_body}</li>)}</ul><p className="muted">The server checks duplicates again at confirmation; final totals may differ.</p><button className="primary" disabled={frozen||!preview.result.created.length} onClick={()=>void commit()}>Confirm generation</button></div>}
 {pending&&<div className="space-y-2 mt-3"><Notice>Generation confirmation is unverified. Retry to recover the original batch result.</Notice><button className="primary" disabled={busy} onClick={()=>void commit()}>Retry confirmation</button><button className="secondary ml-2" disabled={busy} onClick={()=>{
  clearStoredConfirmation(confirmationKey,pending.key);setPending(null);changed();onGenerated();
 }}>Dismiss and refresh</button></div>}
 <button type="button" className="secondary mt-3" disabled={frozen||(!text&&!Object.values(roleText).some(Boolean))} onClick={()=>{setText('');setRoleText({});changed()}}>Clear materials</button>
 {result&&<Notice>Created {result.tasks.length} tasks; skipped {result.skipped.length} duplicates.</Notice>}
 </Panel>
}
