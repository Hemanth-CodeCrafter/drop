import type {HistoryDetail,HistoryRow} from '../api/types';

// The recording tabs use these 13 columns, without a header row on paste.
export const trackerColumns=['Date','Task id','Time Slot','Name','Environment ID','Task type','Items used','Total Time Captured','No.of cycles per task','UMI Left No','UMI Right No','SD Card No','Trinet No'] as const;
export type TrackerRow=readonly [string,string,string,string,string,string,string,string,string,string,string,string,string];
export function canExportTask(t:HistoryRow){return t.status==='completed'&&t.task_seq!==null&&!!t.task_prefix&&t.effective_attempt_number!==null;}

// Plain-text TSV cells must not be able to inject additional cells, rows or formulas.
export function trackerText(value:string,identifier=false):string {
 const cleaned=value.replace(/[\u0000-\u001f\u007f\u2028\u2029]/g,' ').trim();
 // Apostrophe is the spreadsheet literal-text escape. Also protect leading zeros
 // and identifiers that resemble dates, scientific notation or other numbers.
 return /^[=+\-@'"]/.test(cleaned)||(identifier&&(/^0\d/.test(cleaned)||/^\d{16,}$/.test(cleaned)||/^\d+[.,/\-]\d+/.test(cleaned)||/^\d+[eE][+-]?\d+$/.test(cleaned)))?`'${cleaned}`:cleaned;
}
function required(value:string|null|undefined,label:string):string{if(!value?.trim())throw new Error(`Missing ${label}. Check the recording in History.`);return value;}
function dateCell(value:string):string{const m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(value);if(!m)throw new Error('Invalid working date.');return `${m[3]}/${m[2]}/${m[1]}`;}
function numberCell(value:number|string|null,label:string,integer=false):string{
 if(value===null||typeof value==='string'&&!/^\d+(?:\.\d+)?$/.test(value))throw new Error(`Missing or invalid ${label}.`);
 const n=Number(value);if(!Number.isFinite(n)||n<0||integer&&!Number.isSafeInteger(n))throw new Error(`Invalid ${label}.`);return String(n);
}
export function trackerRow(t:HistoryDetail,performerId?:string):TrackerRow {
 if(t.status!=='completed'||!t.task_id||!t.task_prefix||t.task_seq===null||t.effective_attempt_number===null)throw new Error('Task no longer has an exportable completed result.');
 const a=t.attempts.find(x=>x.attempt_number===t.effective_attempt_number);
 if(!a||a.state!=='completed'||a.invalid)throw new Error(`No visible valid effective attempt for ${t.task_id}.`);
 if(performerId&&a.performer_id!==performerId)throw new Error(`${t.task_id}: the effective performer differs from the selected performer filter.`);
 if(!a.device)throw new Error(`${t.task_id}: historical equipment snapshot is missing. Do not substitute current equipment.`);
 const ordered=[...t.materials].sort((x,y)=>x.position-y.position);
 const repeated=ordered.some(x=>(x.quantity??1)>1);
 const materials=ordered.map(x=>repeated?`${x.quantity??1} × ${x.name_display}`:x.name_display).join(', ');
 return [dateCell(t.session.session_date),trackerText(t.task_id,true),trackerText(required(t.time_slot,'first-start time slot')),trackerText(required(a.performer_name,'performing operator')),trackerText(required(t.environment_name,'environment'),true),trackerText(required(t.title_body,'task title')),trackerText(required(materials,'materials')),numberCell(a.captured_minutes,'captured minutes'),numberCell(a.cycles,'cycles',true),trackerText(required(a.device.umi_left,'historical UMI left'),true),trackerText(required(a.device.umi_right,'historical UMI right'),true),trackerText(a.device.sd_cards?.join(', ')??'',true),trackerText(a.device.trinet??'',true)];
}
export function trackerTsv(rows:readonly TrackerRow[]):string{return rows.map(row=>row.join('\t')).join('\n');}
export interface TrackerPreview {rows:TrackerRow[];destination:string;ids:string[]}
// Refresh selected details using the same scoped History API. Limit the number of
// concurrent requests; do not export an incomplete subset if any selected read fails.
export async function prepareTrackerExport(selected:readonly HistoryRow[],load:(id:string)=>Promise<HistoryDetail>,performerId?:string):Promise<TrackerPreview>{
 if(!selected.length||selected.length>50||selected.some(t=>!canExportTask(t))||new Set(selected.map(t=>t.id)).size!==selected.length)throw new Error('Select 1–50 distinct completed tasks.');
 const session=selected[0].session_id;
 if(selected.some(t=>t.session_id!==session))throw new Error('Select only one working session (site, date and shift) per copy.');
 const details:HistoryDetail[]=[];
 for(let i=0;i<selected.length;i+=4){const batch=selected.slice(i,i+4);const loaded=await Promise.all(batch.map(t=>load(t.id)));if(loaded.some((t,j)=>t.id!==batch[j].id||t.session_id!==session||t.session.id!==session))throw new Error('Task identity or working session changed. Refresh History.');details.push(...loaded);}
 details.sort((a,b)=>(a.first_started_at??'').localeCompare(b.first_started_at??'')||a.id.localeCompare(b.id));
 const rows=details.map(t=>trackerRow(t,performerId));
 return {rows,ids:details.map(t=>t.id),destination:`${details[0].site_name} · ${details[0].session.session_date} · ${details[0].shift_name}`};
}

// Advisory browser-local record of successful clipboard writes, not sheet writes.
// Keep only bounded task UUID markers; no operator names, measurements or TSV.
export const copiedTrackerKey=(actor:string)=>`drop.tracker.copied.v1.${actor}`;
const validTaskMarker=(v:unknown):v is string=>typeof v==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v);
export function mergeCopiedTrackerIds(old:readonly string[],next:readonly string[]):string[]{
 const result=new Set(old.filter(validTaskMarker));for(const id of next.filter(validTaskMarker)){result.delete(id);result.add(id)}return [...result].slice(-2000);
}
export function decodeCopiedTrackerIds(raw:string|null):string[]{try{const parsed=JSON.parse(raw??'[]');return Array.isArray(parsed)?mergeCopiedTrackerIds([],parsed):[]}catch{return []}}
