import type {Catalogue,GenerationInput,SiteCatalogue,WorkspaceNames} from '../api/types';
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
 if(operation.pattern==='group'){
  const unique=new Set(body.materials.map(x=>x.normalize('NFKC').trim().replace(/\s+/g,' ').toLowerCase()));
  if(!operation.allow_repeated_materials&&unique.size<(operation.group_size??2))return `Enter at least ${operation.group_size??2} distinct materials.`;
 }
 return null;
}

export function roleKey(value:string):string{return value.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,'_')}
export function customInput(allocation:string,environment:string,station:string,name:string,pattern:Catalogue['operation'][number]['pattern'],roleNames:string[],template:string,text:string,roleText:Record<string,string>,groupSize:number=2,allowRepeated:boolean=false):GenerationInput{
 const roles=pattern==='roles'?roleNames.map(roleKey):[];
 const role_materials=pattern==='roles'?Object.fromEntries(roles.map((r,i)=>[r,materialLines(roleText[String(i)]??'')])):{};
 return {allocation_id:allocation,environment_id:environment,workstation_id:station||null,custom_operation:{name:name.trim(),pattern,...(pattern==='group'&&groupSize===3?{group_size:3 as const}:{}),...(pattern==='group'&&allowRepeated?{allow_repeated_materials:true}:{}),role_keys:roles,title_template:template.trim()||null},materials:pattern==='roles'?[]:materialLines(text),role_materials};
}
export function customError(body:GenerationInput):string|null{
 const op=body.custom_operation;if(!op)return 'Enter a task type.';
 if(!op.name||Array.from(op.name).length>200)return 'Enter a task type of 1–200 characters.';
 if(op.pattern==='roles'&&(op.role_keys.length<2||op.role_keys.length>30||new Set(op.role_keys).size!==op.role_keys.length||op.role_keys.some(r=>!(/^[a-z][a-z0-9_]{0,63}$/).test(r)||['operation','materials','workstation'].includes(r))))return 'Use distinct role names (letters, digits, underscores; no reserved names).';
 return inputError(body,{id:'',active:true,code:'',name:op.name,pattern:op.pattern,group_size:op.group_size??2,allow_repeated_materials:op.allow_repeated_materials,title_template:op.title_template??'{operation} {materials}'});
}

// Suggestions are convenience only; the server owns normalization and identity.
export function workspaceNames(environment:string,workstation:string):WorkspaceNames{return {environment_name:environment.trim(),workstation_name:workstation.trim()||null}}
export function workspaceNameError(names:WorkspaceNames):string|null{
 if(!names.environment_name)return 'Enter an environment.';
 if([names.environment_name,names.workstation_name??''].some(x=>Array.from(x).length>200||x.includes('\0')))return 'Workspace names must contain at most 200 characters and no null character.';
 return null;
}
export function workspaceNameKey(name:string):string{return name.normalize('NFKC').trim().replace(/\s+/g,' ').toLowerCase()}
export function workstationSuggestions(catalogue:SiteCatalogue,environmentName:string):string[]{
 const ids=new Set(catalogue.environment.filter(e=>e.active&&workspaceNameKey(e.name)===workspaceNameKey(environmentName)).map(e=>e.id));
 return [...new Set(catalogue.workstation.filter(w=>w.active&&ids.has(w.environment_id)).map(w=>w.name))].sort();
}

// Object category is title text, not a new duplicate-identity dimension.
// Escape literal braces before embedding a category into the existing template contract.
export function subjectTitleTemplate(subject:string,hasWorkstation:boolean):string {
 const name=subject.trim().replace(/\s+/g,' ').replaceAll('{','{{').replaceAll('}','}}');
 return name?`{operation} THE ${name}${hasWorkstation?' ON THE {workstation}':''} USING {materials}`:'';
}
