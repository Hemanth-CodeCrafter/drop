import type {Catalogue,GenerationInput} from '../api/types';
export function materialLines(text:string):string[]{return text.split(/\r?\n/).map(x=>x.trim()).filter(Boolean)}
export function operationRoles(catalogue:Catalogue,operationId:string){return catalogue.operation_roles.filter(r=>r.operation_id===operationId).sort((a,b)=>a.position-b.position).map(r=>r.role_key)}
export function generationInput(allocation:string,environment:string,station:string,operation:Catalogue['operation'][number],roles:string[],text:string,roleText:Record<string,string>):GenerationInput{
 const materials=operation.pattern==='roles'?[]:materialLines(text);
 const role_materials=operation.pattern==='roles'?Object.fromEntries(roles.map(r=>[r,materialLines(roleText[r]??'')])):{};
 return {allocation_id:allocation,environment_id:environment,workstation_id:station||null,operation_id:operation.id,materials,role_materials};
}
export function inputError(body:GenerationInput,operation:Catalogue['operation'][number]):string|null{
 const lists=operation.pattern==='roles'?Object.values(body.role_materials):[body.materials];
 if(!body.environment_id)return 'Select an environment.';
 if(operation.title_template.includes('{workstation}')&&!body.workstation_id)return 'Select a workstation for this operation.';
 if(!lists.length||lists.some(x=>!x.length))return 'Enter materials for every required field.';
 const all=lists.flat();if(all.length>30)return 'Enter at most 30 material lines per batch.';
 if(all.some(x=>Array.from(x).length>200||x.includes('\0')))return 'Each material must contain at most 200 characters and no null character.';
 if(operation.pattern==='group'&&body.materials.length<(operation.group_size??2))return `Enter at least ${operation.group_size??2} materials.`;
 return null;
}

export function roleKey(value:string):string{return value.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,'_')}
export function customInput(allocation:string,environment:string,station:string,name:string,pattern:Catalogue['operation'][number]['pattern'],roleNames:string[],template:string,text:string,roleText:Record<string,string>):GenerationInput{
 const roles=pattern==='roles'?roleNames.map(roleKey):[];
 const role_materials=pattern==='roles'?Object.fromEntries(roles.map((r,i)=>[r,materialLines(roleText[String(i)]??'')])):{};
 return {allocation_id:allocation,environment_id:environment,workstation_id:station||null,custom_operation:{name:name.trim(),pattern,role_keys:roles,title_template:template.trim()||null},materials:pattern==='roles'?[]:materialLines(text),role_materials};
}
export function customError(body:GenerationInput):string|null{
 const op=body.custom_operation;if(!op)return 'Enter a task type.';
 if(!op.name||Array.from(op.name).length>200)return 'Enter a task type of 1–200 characters.';
 if(op.pattern==='roles'&&(op.role_keys.length<2||op.role_keys.length>30||new Set(op.role_keys).size!==op.role_keys.length||op.role_keys.some(r=>!(/^[a-z][a-z0-9_]{0,63}$/).test(r)||['operation','materials','workstation'].includes(r))))return 'Use distinct role names (letters, digits, underscores; no reserved names).';
 return inputError(body,{id:'',active:true,code:'',name:op.name,pattern:op.pattern,group_size:2,title_template:op.title_template??'{operation} {materials}'});
}
