import type {EquipmentInput,TaskStatus} from '../api/types';
export const statusLabels:Record<TaskStatus,string>={pending:'Pending',in_progress:'Running',completed:'Completed',incomplete:'Incomplete / available',retake_ready:'Retake ready',voided:'Voided',deleted:'Deleted'};
export function workingDate(now=new Date()):string {return dateParts(now);}
function dateParts(now:Date){const p=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(now);const get=(type:string)=>p.find(x=>x.type===type)!.value;return `${get('year')}-${get('month')}-${get('day')}`;}
export function equipmentInput(prefix:string,left:string,right:string,trinet:string,cards:string):EquipmentInput {return {prefix:prefix.trim().toUpperCase(),umi_left:left.trim(),umi_right:right.trim(),trinet:trinet.trim()||null,sd_cards:[...new Set(cards.split(',').map(s=>s.trim()).filter(Boolean))]};}
