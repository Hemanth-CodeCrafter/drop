import {describe,it,expect,vi} from 'vitest';
import {createApi} from '../src/api/client';
import type {CorrectionInput} from '../src/api/types';
const base='https://api.example.com';
function setup(){const transport=vi.fn<typeof fetch>().mockResolvedValue(new Response('{}'));return {transport,api:createApi(base,async()=> 'token',transport)}}
describe('Phase 3G history',()=>{
 it('requests authenticated paginated history with escaped search filters',async()=>{const {api,transport}=setup();await api.history({status:'completed',search:'A-01 & cup',site_id:'site',date_from:'2026-12-01'},50);const [url,options]=transport.mock.calls[0];expect(url).toBe(`${base}/api/v1/history?limit=50&offset=50&status=completed&search=A-01%20%26%20cup&site_id=site&date_from=2026-12-01`);expect(options?.headers).toEqual(expect.objectContaining({Authorization:'Bearer token'}))});
 it('uses a separate scoped historical detail endpoint',async()=>{const {api,transport}=setup();await api.historyTask('task id');expect(transport.mock.calls[0][0]).toBe(`${base}/api/v1/history/tasks/task%20id`)});
 it('requests filter options from the authenticated history API',async()=>{const {api,transport}=setup();await api.historyFilters();expect(transport.mock.calls[0][0]).toBe(`${base}/api/v1/history/filters`)});
 it('sends new and expected old measurements with reason and idempotency key',async()=>{const {api,transport}=setup();const body:CorrectionInput={cycles:9,captured_minutes:3.5,reason:'Correction',expected:{cycles:8,captured_minutes:'4.000'}};await api.correctAttempt('t','a',body,'key');expect(transport).toHaveBeenCalledWith(`${base}/api/v1/history/tasks/t/attempts/a/correct`,expect.objectContaining({method:'POST',body:JSON.stringify(body),headers:expect.objectContaining({'Idempotency-Key':'key',Authorization:'Bearer token'})}))});
 it('requires idempotency keys for corrections and recovery',async()=>{const {api,transport}=setup();await expect(api.recoverTask('t','selection','')).rejects.toMatchObject({code:'INVALID_REQUEST'});expect(transport).not.toHaveBeenCalled()});
 it('recovers only the selection explicitly confirmed by the supervisor',async()=>{const {api,transport}=setup();await api.recoverTask('t','selection','key');expect(transport).toHaveBeenCalledWith(`${base}/api/v1/history/tasks/t/recover`,expect.objectContaining({method:'POST',body:'{"selection_id":"selection"}',headers:expect.objectContaining({'Idempotency-Key':'key'})}))});
 it('preserves filters for aborted tasks and historical performer',async()=>{const {api,transport}=setup();await api.history({status:'aborted',performer_id:'operator',allocation_id:'equipment'});expect(transport.mock.calls[0][0]).toContain('status=aborted&performer_id=operator&allocation_id=equipment')});
});
