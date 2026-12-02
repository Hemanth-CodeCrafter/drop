import type {EquipmentInput,TaskStatus,EquipmentSnapshot,Gripper,EquipmentConfiguration} from '../api/types';
export const statusLabels:Record<TaskStatus,string>={pending:'Pending',in_progress:'Running',completed:'Completed',incomplete:'Incomplete / available',retake_ready:'Retake ready',voided:'Voided',deleted:'Deleted'};
export function workingDate(now=new Date()):string {return dateParts(now);}
function dateParts(now:Date){const p=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(now);const get=(type:string)=>p.find(x=>x.type===type)!.value;return `${get('year')}-${get('month')}-${get('day')}`;}
export function equipmentInput(prefix:string,left:string,right:string,trinet:string,cards:string):EquipmentInput {return {prefix:prefix.trim().toUpperCase(),umi_left:left.trim(),umi_right:right.trim(),trinet:trinet.trim()||null,sd_cards:[...new Set(cards.split(',').map(s=>s.trim()).filter(Boolean))]};}

export function equipmentSnapshot(e:Gripper):EquipmentSnapshot{return {prefix:e.prefix,umi_left:e.umi_left,umi_right:e.umi_right,trinet:e.trinet,sd_cards:e.sd_cards}}
export function configurationFields(e:EquipmentConfiguration){return {left:e.umi_left??'',right:e.umi_right??'',trinet:e.trinet??'',cards:(e.sd_cards??[]).join(', ')}}

// Browser-local convenience, scoped to the selected operator and site. Never store a
// prefix, allocation ID or counter: the next session requires explicit confirmation.
export function rememberedEquipmentKey(actor:string,site:string){return `drop.equipment.v1.${actor}.${site}`}
export function encodeRememberedEquipment(e:EquipmentConfiguration):string{return JSON.stringify({umi_left:e.umi_left,umi_right:e.umi_right,trinet:e.trinet,sd_cards:e.sd_cards})}
export function decodeRememberedEquipment(raw:string|null):EquipmentConfiguration|null{
 try{const e=JSON.parse(raw??'null');if(!e||typeof e.umi_left!=='string'||!e.umi_left.trim()||e.umi_left.length>200||typeof e.umi_right!=='string'||!e.umi_right.trim()||e.umi_right.length>200||!(e.trinet===null||typeof e.trinet==='string'&&e.trinet.length<=200)||!(e.sd_cards===null||Array.isArray(e.sd_cards)&&e.sd_cards.every((x:unknown)=>typeof x==='string'&&x.length<=200)))return null;return {umi_left:e.umi_left,umi_right:e.umi_right,trinet:e.trinet,sd_cards:e.sd_cards};}catch{return null}
}

// Empty is the server default. Do not coerce fractions, negative numbers or scientific notation.
export function startingTaskNumber(raw:string):number|undefined {
 const v=raw.trim();if(!v)return undefined;
 if(!/^\d+$/.test(v)||!Number.isSafeInteger(Number(v))||Number(v)<1||Number(v)>999999)throw new Error('Starting task number must be a whole number from 1 to 999999');
 return Number(v);
}
