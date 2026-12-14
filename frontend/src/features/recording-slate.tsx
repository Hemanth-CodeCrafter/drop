import {useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import {clockText} from './execution-utils';

export function RecordingIconButton({label,onClick,children,pressed}:{
 label:string;onClick:()=>void;children:ReactNode;pressed?:boolean;
}){
 return <button type="button" className="recording-icon" aria-label={label} aria-pressed={pressed} title={label} onClick={onClick}>
  <span aria-hidden="true">{children}</span>
 </button>;
}

export function RecordingSlate({title,remaining,controls,feedback}:{title:string;remaining:number;controls:ReactNode;feedback:ReactNode}){
 const frame=useRef<HTMLDivElement>(null);
 const heading=useRef<HTMLHeadingElement>(null);
 const [compact,setCompact]=useState(false);
 useLayoutEffect(()=>{
  const container=frame.current;
  const text=heading.current;
  if(!container||!text)return;
  function fit(){
   if(!container||!text)return;
   let low=16;
   let high=Math.max(low,Math.min(compact?64:144,container.clientHeight));
   while(low<high){
    const trial=Math.ceil((low+high)/2);
    text.style.fontSize=`${trial}px`;
    if(text.scrollHeight<=container.clientHeight&&text.scrollWidth<=container.clientWidth)low=trial;
    else high=trial-1;
   }
   text.style.fontSize=`${low}px`;
  }
  fit();
  if(typeof ResizeObserver==='undefined')return;
  const observer=new ResizeObserver(fit);
  observer.observe(container);
  return ()=>observer.disconnect();
 },[title,compact]);

 return <div className="recording-slate">
  <div className="slate-frame" ref={frame}>
   <h1 ref={heading}>{title}</h1>
  </div>
  <div>
  <div className="slate-footer">
   <div className="slate-time">
    <span>{remaining>0?'Recording':'Time’s up · Overtime'}</span>
    <span className="tabular-nums">{clockText(remaining>0?Math.ceil(remaining):-remaining)}</span>
   </div>
   <div className="slate-actions">
    {controls}
    <RecordingIconButton label="Compact title" pressed={compact} onClick={()=>setCompact(value=>!value)}>Aa</RecordingIconButton>
   </div>
  </div>
  {feedback}
  </div>
 </div>;
}
