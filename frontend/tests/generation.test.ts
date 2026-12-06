import {describe,it,expect,vi} from 'vitest';
import {createApi} from '../src/api/client';
import {generationInput,inputError,materialLines,operationRoles} from '../src/features/generation-utils';
import type {Catalogue} from '../src/api/types';
const single={id:'op',name:'Wipe',active:true,code:'wipe',pattern:'single' as const,group_size:null,title_template:'WIPING {materials}'};
const group={...single,pattern:'group' as const,group_size:2};
const roles={...single,pattern:'roles' as const,title_template:'POURING {content} INTO {destination}'};
const body=generationInput('a','e','',single,[],'Yellow napkin\nYellow towel',{});
describe('Phase 3E generation',()=>{
 it('preserves commas and distinct names in line-based material input',()=>expect(materialLines(' Yellow napkin\r\n\nYellow towel\nred, blue cloth ')).toEqual(['Yellow napkin','Yellow towel','red, blue cloth']));
 it('uses only current batch inputs',()=>{expect(generationInput('a','e','',group,[],'D\nE',{}).materials).toEqual(['D','E']);expect(body.materials).toEqual(['Yellow napkin','Yellow towel'])});
 it('preserves role assignments without unrelated inputs',()=>expect(generationInput('a','e','',roles,['content','destination'],'unrelated',{content:'Water',destination:'Kettle',old:'Cup'})).toEqual({allocation_id:'a',environment_id:'e',workstation_id:null,operation_id:'op',materials:[],role_materials:{content:['Water'],destination:['Kettle']}}));
 it('orders roles by catalogue position',()=>{const c:Catalogue={site:[],shift:[],environment:[],workstation:[],operation:[roles],operation_roles:[{operation_id:'op',role_key:'destination',position:2},{operation_id:'op',role_key:'content',position:1},{operation_id:'other',role_key:'extra',position:1}]};expect(operationRoles(c,'op')).toEqual(['content','destination'])});
 it('requires role input for every role',()=>expect(inputError(generationInput('a','e','',roles,['content','destination'],'',{content:'Water'}),roles)).not.toBeNull());
 it('validates group minimum and workstation requirement',()=>{expect(inputError({...body,materials:['A']},group)).not.toBeNull();expect(inputError(body,{...single,title_template:'WIPING {workstation}'})).not.toBeNull()});
 it('bounds input size without client-side duplicate guesses',()=>{expect(inputError({...body,materials:Array(31).fill('A')},single)).not.toBeNull();expect(inputError({...body,materials:['A','a']},single)).toBeNull()});
 it('posts a read-only preview with authentication and no idempotency key',async()=>{const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('{"created":[],"skipped":[],"collapsed_inputs":[]}'));await createApi('https://api.example.com',async()=> 't',f).previewGeneration('s',body);expect(f).toHaveBeenCalledWith('https://api.example.com/api/v1/sessions/s/generation-previews',expect.objectContaining({method:'POST',body:JSON.stringify(body),headers:{Authorization:'Bearer t',Accept:'application/json','Content-Type':'application/json'}}))});
 it('confirms exact payload with explicit idempotency key',async()=>{const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('{"tasks":[],"skipped":[],"collapsed_inputs":[],"batch":{"id":"b","created_count":0,"skipped_count":0}}'));await createApi('https://api.example.com',async()=> 't',f).generateBatch('s',body,'stable-key');expect(f).toHaveBeenCalledWith('https://api.example.com/api/v1/sessions/s/generation-batches',expect.objectContaining({method:'POST',body:JSON.stringify(body),headers:expect.objectContaining({'Idempotency-Key':'stable-key'})}))});
 it('does not allow confirmation without a key',async()=>{const f=vi.fn<typeof fetch>();await expect(createApi('https://api.example.com',async()=> 't',f).generateBatch('s',body,'')).rejects.toMatchObject({code:'INVALID_REQUEST'});expect(f).not.toHaveBeenCalled()});
});

import {customInput,customError} from '../src/features/generation-utils';
describe('Dynamic operations',()=>{
 it('keeps task name independent from pattern',()=>{const a=customInput('a','e','','Stacking','single',[],'','Cup',{});const b=customInput('a','e','','Stacking','group',[],'','Cup\nBox',{});expect(a.custom_operation?.name).toBe(b.custom_operation?.name);expect(a.custom_operation?.pattern).not.toBe(b.custom_operation?.pattern);expect(b.operation_id).toBeUndefined();expect(customError(b)).toBeNull()});
 it('supports named roles and optional custom title',()=>{const p=customInput('a','e','','Pouring','roles',['Content','Destination'],'{operation} {content} into {destination}','old',{0:'Water',1:'Kettle'});expect(p.role_materials).toEqual({content:['Water'],destination:['Kettle']});expect(p.materials).toEqual([]);expect(customError(p)).toBeNull()});
 it('rejects duplicate role names',()=>expect(customError(customInput('a','e','','Packing','roles',['Item',' item '],'','',{0:'A',1:'B'}))).not.toBeNull());
});

import {subjectTitleTemplate} from '../src/features/generation-utils';
describe('workstation-aware titles',()=>{
 it('builds the object category format with an optional workstation',()=>{
  expect(subjectTitleTemplate(' Biscuits ',true)).toBe('{operation} THE Biscuits ON THE {workstation} USING {materials}');
  expect(subjectTitleTemplate('Biscuits',false)).toBe('{operation} THE Biscuits USING {materials}');
  expect(subjectTitleTemplate(' ',true)).toBe('');
 });
 it('escapes literal category braces',()=>expect(subjectTitleTemplate('Boxes {small}',true)).toBe('{operation} THE Boxes {{small}} ON THE {workstation} USING {materials}'));
});

describe('Three-material combinations',()=>{
 it('sends size three for custom triples but preserves legacy pair payload',()=>{
  const triple=customInput('a','e','ws','Stacking','group',[],'','Red\nBlue\nGreen',{},3);
  const pair=customInput('a','e','ws','Stacking','group',[],'','Red\nBlue',{});
  expect(triple.custom_operation?.group_size).toBe(3);
  expect(triple.custom_operation?.pattern).toBe('group');
  expect(pair.custom_operation).not.toHaveProperty('group_size');
  expect(customError(triple)).toBeNull();
 });
 it('requires three distinct normalized names',()=>{
  const triple=customInput('a','e','','Stacking','group',[],'','Red\nＲＥＤ\nBlue',{},3);
  expect(customError(triple)).toContain('3 distinct');
 });
 it('uses the stored size for an existing triple preset',()=>{
  const preset={...group,group_size:3};
  const request=generationInput('a','e','',preset,[],'A\nB\nC',{});
  expect(request.operation_id).toBe(preset.id);
  expect(request.custom_operation).toBeUndefined();
  expect(inputError(request,preset)).toBeNull();
  expect(inputError({...request,materials:['A','B']},preset)).toContain('3 distinct');
 });
});

describe('Repeated material combinations',()=>{
 it('permits a single arbitrary name only when repetition is enabled',()=>{
  for(const size of [2,3]){
   const repeated=customInput('a','e','','Stacking','group',[],'','Brand X',{},size,true);
   expect(repeated.custom_operation?.allow_repeated_materials).toBe(true);
   expect(customError(repeated)).toBeNull();
   expect(customError(customInput('a','e','','Stacking','group',[],'','Brand X',{},size))).not.toBeNull();
  }
 });
 it('preserves old payloads and does not send repetition for roles or single patterns',()=>{
  expect(customInput('a','e','','Stacking','group',[],'','A\nB',{}).custom_operation).not.toHaveProperty('allow_repeated_materials');
  expect(customInput('a','e','','Stacking','single',[],'','A',{},2,true).custom_operation).not.toHaveProperty('allow_repeated_materials');
 });
 it('validates the repetition setting of a saved preset',()=>{
  const preset={...group,group_size:3,allow_repeated_materials:true};
  expect(inputError(generationInput('a','e','',preset,[],'Oreo',{}),preset)).toBeNull();
 });
});
