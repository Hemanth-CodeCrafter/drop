import {describe,it,expect,vi} from 'vitest';
import type {HistoryDetail,HistoryRow} from '../src/api/types';
import {trackerColumns,trackerRow,trackerText,trackerTsv,prepareTrackerExport,canExportTask,copiedTrackerKey,decodeCopiedTrackerIds,mergeCopiedTrackerIds} from '../src/features/tracker-export';
import {rememberedEquipmentKey,encodeRememberedEquipment,decodeRememberedEquipment} from '../src/features/dashboard-utils';
const detail={id:'t',session_id:'s',status:'completed',task_id:'B-26',task_prefix:'B',task_seq:26,first_started_at:'2026-12-01T12:01:00Z',time_slot:'5PM-6PM',title_body:'STACKING THE BISCUITS ON THE SORTING TABLE USING GOLD AND VIOLET',site_name:'Factory(Paragon)',shift_name:'4PM-11PM',environment_name:'IN-004',session:{id:'s',session_date:'2026-12-01'},effective_attempt_number:2,materials:[{name_display:'Violet',position:2},{name_display:'Gold',position:1}],attempts:[{attempt_number:1,state:'completed',invalid:false,performer_name:'Previous',captured_minutes:'2.000',cycles:3},{attempt_number:2,state:'completed',invalid:false,performer_id:'op',performer_name:'Operator',captured_minutes:'3.500',cycles:8,device:{umi_left:'27',umi_right:'28',sd_cards:['B21','H39'],trinet:'19'}}],gripper_allocation:{umi_left:'99'}} as unknown as HistoryDetail;
const row={id:'t',session_id:'s',status:'completed',task_prefix:'B',task_seq:26,effective_attempt_number:2} as HistoryRow;
describe('manual UMI tracker export',()=>{
 it('exports exactly thirteen ordered columns from the effective attempt and historical equipment',()=>{expect(trackerColumns).toHaveLength(13);expect(trackerRow(detail)).toEqual(['01/12/2026','B-26','5PM-6PM','Operator','IN-004',detail.title_body,'Gold, Violet','3.5','8','27','28','B21, H39','19'])});
 it('escapes formula-like cells and strips row and column delimiters',()=>{expect(trackerText(' \t=IMPORTXML("x")\n')).toBe("'=IMPORTXML(\"x\")");expect(trackerText('a\tb\nc\r')).toBe('a b c');for(const x of ['+1','-1','@x',"'foo"])expect(trackerText(x)).toBe("'"+x);expect(trackerText('0012',true)).toBe("'0012");expect(trackerText('1234567890123456',true)).toBe("'1234567890123456");expect(trackerText('"quoted')).toBe("'\"quoted")});
 it('rejects noncompleted, invalid or missing effective outcomes',()=>{for(const status of ['in_progress','retake_ready','voided','deleted','incomplete','pending'] as const)expect(()=>trackerRow({...detail,status})).toThrow();expect(()=>trackerRow({...detail,attempts:[]})).toThrow();expect(()=>trackerRow({...detail,attempts:detail.attempts.map(a=>({...a,invalid:true}))})).toThrow()});
 it('rejects absent historical device rather than reading current allocation',()=>expect(()=>trackerRow({...detail,attempts:detail.attempts.map(a=>({...a,device:null}))})).toThrow(/historical equipment/));
 it('rejects historical performer filter mismatches',()=>expect(()=>trackerRow(detail,'other')).toThrow(/effective performer/));
 it('writes no header, preserves numeric measures and emits exactly 13 cells per row',()=>{const text=trackerTsv([trackerRow(detail),trackerRow(detail)]);expect(text.split('\n')).toHaveLength(2);expect(text.split('\n').every(r=>r.split('\t').length===13)).toBe(true);expect(text).not.toContain('Time Captured')});
 it('checks distinct IDs, eligibility and single-session scope before fetching',async()=>{const load=vi.fn(async()=>detail);expect(canExportTask(row)).toBe(true);await expect(prepareTrackerExport([row,row],load)).rejects.toThrow();await expect(prepareTrackerExport([row,{...row,id:'other',session_id:'other'}],load)).rejects.toThrow();expect(load).not.toHaveBeenCalled()});
 it('loads fresh details and fails the entire preview if any row fails',async()=>{const load=vi.fn(async(id:string)=>{if(id==='other')throw new Error('denied');return detail});expect((await prepareTrackerExport([row],load)).rows[0]).toEqual(trackerRow(detail));await expect(prepareTrackerExport([row,{...row,id:'other'}],load)).rejects.toThrow('denied');await expect(prepareTrackerExport([{...row,id:'wrong'}],async()=>detail)).rejects.toThrow(/identity/)});
 it('preserves optional missing equipment as blanks and rejects invalid measurements',()=>{const a=detail.attempts[1];expect(trackerRow({...detail,attempts:[{...a,device:{...a.device!,sd_cards:null,trinet:null}}]}).slice(-2)).toEqual(['','']);expect(()=>trackerRow({...detail,attempts:[{...a,cycles:null}]})).toThrow(/cycles/)});
});
describe('remembered equipment',()=>{
 it('stores physical fields only, separately by operator and site',()=>{const e={umi_left:'01',umi_right:'02',trinet:'T',sd_cards:['A'],prefix:'B',next_task_seq:55};expect(JSON.parse(encodeRememberedEquipment(e))).toEqual({umi_left:'01',umi_right:'02',trinet:'T',sd_cards:['A']});expect(decodeRememberedEquipment(encodeRememberedEquipment(e))).toEqual({umi_left:'01',umi_right:'02',trinet:'T',sd_cards:['A']});expect(rememberedEquipmentKey('a','s')).not.toBe(rememberedEquipmentKey('b','s'));expect(rememberedEquipmentKey('a','s')).not.toBe(rememberedEquipmentKey('a','t'))});
 it('ignores malformed storage',()=>{for(const v of [null,'{}','oops','{"umi_left":42}','{"umi_left":"1","umi_right":"2","trinet":null,"sd_cards":[3]}'])expect(decodeRememberedEquipment(v)).toBeNull()});
});

describe('advisory copied markers',()=>{
 it('deduplicates UUID markers, ignores malformed values and scopes storage by operator',()=>{const a='00000000-0000-4000-8000-000000000001',b='00000000-0000-4000-8000-000000000002';expect(mergeCopiedTrackerIds([a,b],[a,'bad'])).toEqual([b,a]);expect(decodeCopiedTrackerIds(JSON.stringify([a,a,4,'bad']))).toEqual([a]);expect(decodeCopiedTrackerIds('oops')).toEqual([]);expect(copiedTrackerKey('one')).not.toBe(copiedTrackerKey('two'))});
 it('caps stored markers at 2000 recent UUIDs',()=>{const ids=Array.from({length:2001},(_,i)=>`00000000-0000-4000-8000-${String(i).padStart(12,'0')}`);expect(mergeCopiedTrackerIds([],ids)).toEqual(ids.slice(1))});
});

it('exports explicit material quantities without changing the 13-column layout',()=>{
 const mixed={...detail,materials:[{name_display:'Brand X',role_key:null,position:1,quantity:2},{name_display:'Brand Y',role_key:null,position:2,quantity:1}]};
 expect(trackerRow(mixed)[6]).toBe('2 × Brand X, 1 × Brand Y');
 expect(trackerRow(mixed)).toHaveLength(13);
});
