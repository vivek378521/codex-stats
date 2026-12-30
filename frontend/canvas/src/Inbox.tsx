import {activity} from "./activity";
import {useEffect, useRef, useState} from "react";
import {createPortal} from "react-dom";
import type {CanvasSession as Session} from "./types";
import {canResume, requestLaunch} from "./Terminals";

const labels = {waiting:"Needs input",failed:"Turn failed",repeating:"Repeated tool calls"};
function reason(s:Session) {
  if (s.ended_at) return "";
  if (s.status.reason==="turn_aborted") return "Interrupted";
  return labels[s.status.state as keyof typeof labels] || "";
}
function stamp(s:Session) {
  return [s.status.at || s.updated_at,s.status.reason,s.requests].join("/");
}

export function Inbox({rows, inspect}:{rows:Session[];inspect:(id:string)=>void}) {
  const [notice,notify]=useState("");
  const [live, merge]=useState<Session[]>();
  const [read, mark]=useState<Record<string,string>>(()=>{
    try {return JSON.parse(localStorage.getItem("workspace.read")||"{}") || {};} catch {return {};}
  });
  const [unreadOnly, filter]=useState(false);
  const dialog=useRef<HTMLDialogElement>(null);
  const host=document.getElementById("desk-inbox");
  const queue=(live || rows).filter(s=>reason(s) && (s.status.state==="waiting" ||
    Date.now()-Date.parse(s.status.at || s.updated_at || "")<86400000))
    .sort((a,b)=>Number(b.status.state==="waiting")-Number(a.status.state==="waiting") ||
      (a.status.at || "").localeCompare(b.status.at || ""));
  const unread=queue.filter(s=>read[s.id]!==stamp(s));
  function update(s:Session,value:boolean) {
    const next={...read};
    delete next[s.id];
    if (value) next[s.id]=stamp(s);
    const saved=Object.fromEntries(Object.entries(next).slice(-500));
    mark(saved);
    try {window.savePreference("workspace.read",JSON.stringify(saved));} catch { /* window only */ }
  }
  function jump(s:Session){
    update(s,true);
    dialog.current?.close();
    if (s.openTerminal) s.openTerminal();
    else inspect(s.id);
  }
  useEffect(()=>{
    const receive=(e:Event)=>merge((e as CustomEvent<Session[]>).detail);
    window.addEventListener("desk-rows",receive);
    return ()=>window.removeEventListener("desk-rows",receive);
  },[]);
  useEffect(()=>{
    function key(e:KeyboardEvent){
      if (!(e.metaKey||e.ctrlKey) || !e.shiftKey || e.key.toLowerCase()!=="u" ||
          document.querySelector("dialog[open]") || document.body.classList.contains("presenting")) return;
      e.preventDefault();
      if (unread.length) jump(unread[0]);
      else dialog.current?.showModal();
    }
    document.addEventListener("keydown",key);
    return ()=>document.removeEventListener("keydown",key);
  });
  if (!host) return null;
  const shown=unreadOnly ? unread : queue;
  return <>
    {createPortal(<button className="action-button" title="Inbox · ⌘/Ctrl Shift U for next unread"
      aria-label={"Inbox · "+unread.length+" unread"} onClick={()=>dialog.current?.showModal()}>
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
        <path d="M3 13l4-9h10l4 9v7H3zM3 13h6l1 3h4l1-3h6"/>
      </svg>{!!unread.length && <b>{unread.length}</b>}
    </button>,host)}
    <dialog className="ws-search desk-inbox" aria-label="Inbox" ref={dialog}>
      <div className="ws-head"><strong>Inbox</strong>
        <button aria-pressed={unreadOnly} onClick={()=>filter(!unreadOnly)}>Unread · {unread.length}</button>
        <button onClick={()=>dialog.current?.close()}>Close</button></div>
      {"Notification" in window && <button onClick={async()=>{
        try {
          activity.enabled=!activity.enabled && await Notification.requestPermission()==="granted";
          notify(activity.enabled ? "Notifications enabled for this window." : "Notifications off. Check system permissions to enable.");
        } catch {notify("Notifications unavailable.");}
      }}>Toggle notifications</button>}
      {notice && <p role="status">{notice}</p>}
      <small>Pending requests and recent issues · Opening a request never approves it.</small>
      <div className="ws-results">
        {!shown.length && <p>{unreadOnly ? "No unread requests." : "Nothing needs your attention."}</p>}
        {shown.map(s=><div key={s.id} className="inbox-row">
          <button onClick={()=>jump(s)}>
            <b>{reason(s)} · {s.source_label} · {s.project_name}</b>
            <span>{s.title}</span><small>{s.openTerminal ? "Open terminal" : "View session"} →</small>
          </button>
          {canResume(s) && <button onClick={()=>{dialog.current?.close();requestLaunch(s.id,true);}}>Resume</button>}
          <button onClick={()=>update(s,read[s.id]!==stamp(s))}>{read[s.id]===stamp(s)?"Mark unread":"Mark read"}</button>
        </div>)}
      </div>
    </dialog>
  </>;
}
