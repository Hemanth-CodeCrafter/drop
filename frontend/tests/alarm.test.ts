import {describe,it,expect,vi} from 'vitest';
import {repeatAlarm,shouldAlarm} from '../src/features/execution-utils';
describe('repeating expiry alarm',()=>{
 it('repeats beyond three beeps and stops on cleanup',()=>{
  const beep=vi.fn(),cancel=vi.fn();let callback=()=>{};
  const stop=repeatAlarm(beep,(fn,ms)=>{expect(ms).toBe(650);callback=fn;return 42},cancel);
  for(let i=0;i<8;i++)callback();expect(beep).toHaveBeenCalledTimes(9);stop();expect(cancel).toHaveBeenCalledWith(42);
 });
 it('only sounds for an expired running attempt',()=>{
  expect(shouldAlarm({},0)).toBe(true);expect(shouldAlarm({},-30)).toBe(true);
  expect(shouldAlarm({},1)).toBe(false);expect(shouldAlarm(null,-1)).toBe(false);
  expect(shouldAlarm({finished_at:'2026-12-01T00:00:00Z'},-1)).toBe(false);
 });
});
