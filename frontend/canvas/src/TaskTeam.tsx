import { useState } from "react";
import { api } from "./Terminals";
import type { useComms } from "./Comms";
import type { CanvasSession } from "./types";

export type Member = {
  role:string; agent:string; state:string; terminal:string; session:string;
  summary:string; assignment:string; kind:string; error?:string;
};
export type Team = {room:string; slots:Member[]; branch:string; base:string; start_commit?:string};
export type Comms = ReturnType<typeof useComms>;

export function TaskTeam({id,team,comms,lookup,closed,close,inspect}:{
  id:string; team?:Team; comms:Comms; lookup:(m:Member)=>CanvasSession|undefined;
  closed:boolean; close:()=>void; inspect:(id:string)=>void;
}) {
  const [adding,add]=useState(false);
  const [pending,setPending]=useState(false);
  const [error,fail]=useState("");
  const [text,write]=useState("");
  const [to,address]=useState("");
  const [manual,choose]=useState(-1);
  const slots=team?.slots || [];
  const room=comms.rooms.find(r=>r.id===team?.room);
  async function update(action:string, args:object={}) {
    if(pending)return;
    setPending(true);
    fail("");
    try {
      await api<{room:string}>(action,{id,...args});
      await comms.update();
      window.dispatchEvent(new Event("tasks-updated"));
      add(false);
      choose(-1);
    }catch(e){fail((e as Error).message);}
    finally{setPending(false);}
  }
  function label(mid:string) {
    return slots.find(s=>"terminal:"+s.terminal===mid)?.role || room?.members.find(m=>m.id===mid)?.title || mid;
  }
  return <div className="task-team">
    <header><strong>Team · {slots.length || 1}</strong>
      {!closed && <button onClick={()=>add(!adding)}>{adding?"Cancel":"＋ Add agent"}</button>}
      {room ? <button onClick={()=>{close();comms.show(room.id);}}>Comms ↗</button> :
        !closed && <button disabled={pending} onClick={()=>update("task-room")}>Connect task room</button>}
    </header>
    {team?.branch && <small>Isolated branch · {team.branch} · {team.base.slice(0,8)}</small>}
    {adding && <form onSubmit={e=>{
      e.preventDefault();
      void update("task-add",Object.fromEntries(new FormData(e.currentTarget)));
    }}>
      <small>Shares this checkout, task instructions and previous reports. Creates a saved room if needed.</small>
      <footer>
        <input aria-label="Agent responsibility" name="role" placeholder="Responsibility" required maxLength={100}/>
        <select aria-label="Additional harness" name="agent"><option value="codex">Codex</option><option value="claude">Claude Code</option><option value="opencode">OpenCode</option></select>
        <button className="task-primary" disabled={pending}>Launch teammate</button>
      </footer>
    </form>}
    {slots.map((m,i)=>{
      const session=lookup(m);
      const state=m.state==="running" ? session?.status.state || "unavailable" : m.state;
      const live=room?.members.find(x=>x.id==="terminal:"+m.terminal);
      return <section key={i}>
        <footer>
          <strong>{m.role}</strong><small>{m.agent} · {state}{live ? " · "+live.state : ""}</small>
          {session?.openTerminal && <button onClick={()=>{close();session.openTerminal?.();}}>Terminal</button>}
          {session && !session.id.startsWith("terminal:") && <button onClick={()=>{close();inspect(session.id);}}>Activity</button>}
          {!closed && m.state==="running" && (m.kind!=="solo" || slots.length>1) &&
            <button onClick={()=>choose(manual===i?-1:i)}>Manual handoff</button>}
        </footer>
        {m.assignment && <p>{m.assignment}</p>}
        {live?.files && <small>{live.files}</small>}
        {m.summary && <p>{m.summary}</p>}
        {m.error && <p role="alert">{m.error} <button disabled={pending} onClick={()=>update("task-retry")}>Retry queued roles</button></p>}
        {manual===i && <form onSubmit={e=>{
          e.preventDefault();
          const form=new FormData(e.currentTarget);
          void update("task-handoff",{index:i,summary:form.get("summary"),assignments:JSON.stringify(form.getAll("assignment"))});
        }}>
          <small>This completes the role and launches eligible teammates. Confirm the agent has stopped editing first.</small>
          <input name="summary" aria-label="Handoff summary" required maxLength={1400} placeholder="Handoff summary"/>
          {m.kind==="lead" && slots.filter(x=>x.kind==="worker").map((w,j)=>
            <input key={j} aria-label={w.role+" assignment"} name="assignment" required maxLength={1500} placeholder={w.role+" assignment"}/>)}
          <button disabled={pending}>Complete role</button>
        </form>}
      </section>;
    })}
    {error && <p role="alert">{error}</p>}
    {room && <>
      <header><strong>{room.name}</strong><small>{room.paused?"Paused":room.messages.length+" messages"}</small></header>
      {!!room.overlaps.length && <p role="alert">Shared files · {room.overlaps.join(", ")}</p>}
      <div className="task-log">{room.messages.slice(-10).map(m=>
        <p key={m.seq}><b>{label(m.sender)}{m.to?" → "+label(m.to):""}</b> {m.text}</p>)}</div>
      {!closed && <form onSubmit={async e=>{
        e.preventDefault();
        const key=await comms.update("send",{room:room.id,text,to});
        if(key)write("");
      }}><footer>
        <select aria-label="Message recipient" value={to} onChange={e=>address(e.target.value)}>
          <option value="">Everyone</option>
          {room.members.map(m=><option value={m.id} key={m.id}>@{label(m.id)}</option>)}
        </select>
        <input aria-label="Message team" value={text} onChange={e=>write(e.target.value)} maxLength={1500} placeholder="Message team"/>
        <button disabled={!text.trim() || room.paused}>Send</button>
      </footer><small>Messages are read when agents check Comms. Use Terminal for immediate input.</small></form>}
      {comms.error && <p role="alert">{comms.error}</p>}
    </>}
  </div>;
}
