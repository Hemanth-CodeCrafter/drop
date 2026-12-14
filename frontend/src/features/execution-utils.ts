export function timerSeconds(minutes:string,seconds:string):number|null {
 if(!/^\d+$/.test(minutes)||!/^\d+$/.test(seconds))return null;
 const m=Number(minutes),s=Number(seconds),total=m*60+s;
 return Number.isSafeInteger(total)&&s<60&&total>0&&total<=86400?total:null;
}
export function suggestedCycles(allocated:number):number{return Math.floor(allocated/30)}
export function suggestedMinutes(allocated:number):number{return suggestedCycles(allocated)/2}
export function elapsedAt(start:string,server:string,deltaMs:number,finished?:string|null):number{
 return Math.max(0,(Date.parse(finished||server)-Date.parse(start)+(finished?0:Math.max(0,deltaMs)))/1000);
}
export function clockText(seconds:number):string{const n=Math.max(0,Math.floor(seconds));return `${String(Math.floor(n/60)).padStart(2,'0')}:${String(n%60).padStart(2,'0')}`}
export function completionValues(cycles:string,minutes:string){
 if(!/^\d+$/.test(cycles)||!/^\d+(?:\.\d{1,3})?$/.test(minutes))return null;
 const c=Number(cycles),m=Number(minutes);return Number.isSafeInteger(c)&&c<=2147483647&&m<=1000000?{cycles:c,minutes:m}:null;
}

// Keep at most one repeating alarm per mounted execution view.
export function repeatAlarm(beep:()=>void, schedule:(fn:()=>void,ms:number)=>number, cancel:(id:number)=>void):()=>void {
 beep();
 const id=schedule(beep,650);
 return ()=>cancel(id);
}
export function shouldAlarm(active:{finished_at?:string|null}|null,remaining:number):boolean {
 return !!active&&!active.finished_at&&remaining<=0;
}
