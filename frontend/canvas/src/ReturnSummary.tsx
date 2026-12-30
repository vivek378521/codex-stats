import {useEffect,useState} from "react";
import type {CanvasSession} from "./types";
import {canResume,requestLaunch} from "./Terminals";

function visit(){
  let since=0;
  try {since=Number(localStorage.getItem("workspace.visit")) || 0;} catch { /* private window */ }
  return {since,until:Date.now()};
}

export function ReturnSummary({sessions,inspect}:{sessions:CanvasSession[];inspect:(id:string)=>void}){
  const [period,update]=useState(visit);
  const [hidden,hide]=useState(false);
  useEffect(()=>{
    function leave(){
      try {window.savePreference("workspace.visit",String(Date.now()));} catch { /* private window */ }
    }
    function visibility(){
      if(document.hidden) leave();
      else {update(visit());hide(false);}
    }
    document.addEventListener("visibilitychange",visibility);
    window.addEventListener("pagehide",leave);
    return ()=>{
      document.removeEventListener("visibilitychange",visibility);
      window.removeEventListener("pagehide",leave);
      if(!document.hidden)leave();
    };
  },[]);
  if(hidden || !period.since || period.until-period.since<30000) return null;
  const changes=sessions.filter(s=>{
    const stamp=Date.parse(s.status.at || s.updated_at || "");
    return !s.is_subagent && stamp>period.since && stamp<=period.until;
  });
  if (!changes.length) return null;
  const interrupted=changes.filter(s=>s.status.reason==="turn_aborted" || s.status.state==="failed");
  const replies=changes.filter(s=>s.status.state==="done" && !s.ended_at);
  return <details className="return-summary">
    <summary>Since your last visit · {changes.length} updated · {replies.length} finished responding · {interrupted.length} interrupted or failed</summary>
    {changes.map(s=><div key={s.id}>
      <button onClick={()=>s.openTerminal ? s.openTerminal() : inspect(s.id)}>{s.source_label} · {s.title}</button>
      {canResume(s) && <button onClick={()=>requestLaunch(s.id,true)}>Resume</button>}
    </div>)}
    <button onClick={()=>hide(true)}>Dismiss</button>
  </details>;
}
