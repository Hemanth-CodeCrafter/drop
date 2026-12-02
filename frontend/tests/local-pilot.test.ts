import {describe,it,expect,vi} from 'vitest';
import {validatePilotConfig} from '../src/auth/config';
import {pilotRequest,validProfileId} from '../src/auth/pilot';
const config={VITE_DROP_LOCAL_PILOT:'1',VITE_API_URL:'http://127.0.0.1:8000'};
describe('trusted local pilot',()=>{
 it('requires explicit opt-in and exact loopback endpoints',()=>{
  expect(validatePilotConfig(config,'http://127.0.0.1:5173')?.api).toBe(config.VITE_API_URL);
  expect(validatePilotConfig({...config,VITE_DROP_LOCAL_PILOT:'0'},'http://127.0.0.1:5173')).toBeNull();
  expect(validatePilotConfig(config,'https://example.com')).toBeNull();
  expect(validatePilotConfig({...config,VITE_API_URL:'http://192.168.1.2:8000'},'http://127.0.0.1:5173')).toBeNull();
 });
 it('accepts only UUID-shaped remembered profiles',()=>{expect(validProfileId('8b3c2899-5aeb-4ea6-a162-7b725e83a83f')).toBe(true);expect(validProfileId('administrator')).toBe(false);expect(validProfileId(null)).toBe(false)});
 it('roster sends custom local header and no cookies',async()=>{
  const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('[]'));
  expect(await pilotRequest(config.VITE_API_URL,undefined,f)).toEqual([]);
  expect(f).toHaveBeenCalledWith(config.VITE_API_URL+'/api/v1/pilot/operators',expect.objectContaining({headers:expect.objectContaining({'X-DROP-Pilot':'1'}),credentials:'omit',redirect:'error'}));
 });
 it('registers a name only, with no role selection or credentials',async()=>{
  const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('{}'));
  await pilotRequest(config.VITE_API_URL,'Test operator',f);
  expect(f).toHaveBeenCalledWith(config.VITE_API_URL+'/api/v1/pilot/operators',expect.objectContaining({method:'POST',body:JSON.stringify({name:'Test operator'})}));
 });
 it('surfaces disabled pilot and other server errors',async()=>{
  const f=vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({detail:'Local pilot disabled'}),{status:404}));
  await expect(pilotRequest(config.VITE_API_URL,undefined,f)).rejects.toMatchObject({status:404,message:'Local pilot disabled'});
 });
});
