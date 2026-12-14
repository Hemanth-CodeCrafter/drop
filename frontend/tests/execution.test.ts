import {describe,it,expect,vi} from 'vitest';
import {clockText,completionValues,elapsedAt,suggestedCycles,suggestedMinutes,timerSeconds} from '../src/features/execution-utils';
import {createApi} from '../src/api/client';
describe('Phase 3F execution',()=>{
 it('uses operator timer minutes and seconds',()=>expect(timerSeconds('4','20')).toBe(260));
 it('rejects invalid or empty timer',()=>{for(const args of [['0','0'],['3','60'],['-1','20'],['','25'],['1440','01']])expect(timerSeconds(args[0],args[1])).toBeNull()});
 it('suggests one cycle per full thirty seconds',()=>expect([29,30,240,269,270,290,300].map(suggestedCycles)).toEqual([0,1,8,8,9,9,10]));
 it('rounds down allocated duration to half minutes',()=>expect([205,225,260,270,299].map(suggestedMinutes)).toEqual([3,3.5,4,4.5,4.5]));
 it('allows operator captured duration and cycle overrides',()=>{expect(completionValues('8','4')).toEqual({cycles:8,minutes:4});expect(completionValues('6','3.5')).toEqual({cycles:6,minutes:3.5});expect(completionValues('1.5','4')).toBeNull()});
 it('uses server elapsed time and monotonic browser delta',()=>expect(elapsedAt('2026-12-01T00:00:00Z','2026-12-01T00:03:00Z',1500)).toBe(181.5));
 it('freezes elapsed at Finish rather than confirmation',()=>expect(elapsedAt('2026-12-01T00:00:00Z','2026-12-01T00:04:50Z',2000,'2026-12-01T00:04:30Z')).toBe(270));
 it('formats countdown and overtime',()=>expect([clockText(260),clockText(10),clockText(0)]).toEqual(['04:20','00:10','00:00']));
 it('sends authenticated finish with selection token',async()=>{const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('{}'));await createApi('https://api.example.com',async()=> 't',f).finishAttempt('a','s','key');expect(f).toHaveBeenCalledWith('https://api.example.com/api/v1/attempts/a/finish',expect.objectContaining({method:'POST',body:'{"selection_id":"s"}',headers:expect.objectContaining({'Idempotency-Key':'key'})}))});
 it('submits exact operator-entered duration and cycles',async()=>{const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('{}'));await createApi('https://api.example.com',async()=> 't',f).completeAttempt('a','s',8,4,'key');expect(f).toHaveBeenCalledWith('https://api.example.com/api/v1/attempts/a/complete',expect.objectContaining({body:'{"selection_id":"s","cycles":8,"captured_minutes":4}'}))});
 it('prepares a retake without starting it',async()=>{const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('{}'));await createApi('https://api.example.com',async()=> 't',f).retakeTask('t','g',1,'key');expect(f).toHaveBeenCalledWith('https://api.example.com/api/v1/tasks/t/retake',expect.objectContaining({body:'{"allocation_id":"g","expected_last":1}'}))});
 it('deletes only through the authenticated existing endpoint',async()=>{const f=vi.fn<typeof fetch>().mockResolvedValue(new Response('{}'));await createApi('https://api.example.com',async()=> 't',f).deleteTask('t','key');expect(f).toHaveBeenCalledWith('https://api.example.com/api/v1/tasks/t',expect.objectContaining({method:'DELETE',headers:expect.objectContaining({'Idempotency-Key':'key'})}))});
});
