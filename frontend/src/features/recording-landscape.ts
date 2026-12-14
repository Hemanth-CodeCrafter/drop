import {useEffect,useRef,useState} from 'react';

type LockableOrientation=ScreenOrientation & {
 lock?:(orientation:'landscape')=>Promise<void>;
 unlock?:()=>void;
};

export function useRecordingLandscape(){
 const element=useRef<HTMLDivElement>(null);
 const request=useRef(0);
 const activeTarget=useRef<HTMLDivElement|null>(null);
 const [fullscreen,setFullscreen]=useState(false);
 const [manualRotation,setManualRotation]=useState(false);

 function leave(){
  ++request.current;
  setManualRotation(false);
  if(activeTarget.current&&document.fullscreenElement===activeTarget.current){
   try{(screen.orientation as LockableOrientation|undefined)?.unlock?.()}catch{/* fullscreen exit also releases the lock */}
   void document.exitFullscreen().catch(()=>{});
  }
 }

 async function enter(){
  const target=element.current;
  if(!target)return;
  activeTarget.current=target;
  const attempt=++request.current;
  const orientation=screen.orientation as LockableOrientation|undefined;
  try{
   if(document.fullscreenElement!==target)await target.requestFullscreen();
   if(attempt!==request.current){
    if(document.fullscreenElement===target)await document.exitFullscreen();
    return;
   }
   if(!orientation?.lock){
    setManualRotation(true);
    return;
   }
   await orientation.lock('landscape');
   if(attempt!==request.current&&document.fullscreenElement!==target)orientation.unlock?.();
  }catch{
   if(attempt===request.current)setManualRotation(true);
  }
 }

 useEffect(()=>{
  function sync(){
   setFullscreen(!!element.current&&document.fullscreenElement===element.current);
  }
  document.addEventListener('fullscreenchange',sync);
  return ()=>{
   ++request.current;
   document.removeEventListener('fullscreenchange',sync);
   if(activeTarget.current&&document.fullscreenElement===activeTarget.current){
    try{(screen.orientation as LockableOrientation|undefined)?.unlock?.()}catch{/* fullscreen exit also releases the lock */}
    void document.exitFullscreen().catch(()=>{});
   }
  };
 },[]);

 return {element,enter,leave,fullscreen,manualRotation};
}
