import { SessionChanges } from "./SessionChanges";
import { Handoff } from "./Handoff";
import { useState, type ReactNode } from "react";
import { CodexControl } from "./CodexControl";
import { Conversation } from "./Inspector";
import { api, canResume, requestLaunch } from "./Terminals";
import type { CanvasSession } from "./types";

export function Reply({session:s, inline=false}: {session:CanvasSession; inline?:boolean}) {
  const [draft, write] = useState("");
  const [notice, notify] = useState("");
  const [busy, setBusy] = useState(false);
  if (!s.terminalId) {
    return <div className="workspace-reply">
      {s.source==="codex" && !s.is_subagent ? <CodexControl key={s.id} id={s.id}/> :
        <small>Read-only session · Continue in the original app.</small>}
      {canResume(s) && <button onClick={()=>requestLaunch(s.id,true)}>Resume session ↗</button>}
    </div>;
  }
  if (s.status.state==="waiting" || s.source==="dsh" || s.source==="hermes") {
    return <div className="workspace-reply">
      <button onClick={s.openTerminal}>Open terminal to respond ↗</button>
    </div>;
  }
  const ready=s.status.state==="done";
  return <form className="workspace-reply" onSubmit={async e=>{
    e.preventDefault();
    if (!draft.trim() || busy || !ready) return;
    setBusy(true);
    try {
      await api("follow-up",{id:s.terminalId, text:draft.trim(), cursor:s.terminalCursor});
      notify("Sent to the terminal. Check the agent’s response above.");
      write("");
    } catch(e) { notify((e as Error).message); }
    finally { setBusy(false); }
  }}>
    <div className="reply-controls">
      <input autoFocus={inline} aria-label="Follow-up" placeholder="Ask a follow-up…" maxLength={4000} value={draft}
        readOnly={busy} onChange={e=>{write(e.target.value);notify("");}}/>
      {ready ? <button className="task-primary" disabled={!draft.trim() || busy}>Send ↵</button> :
        <button type="button" onClick={s.openTerminal}>Open terminal ↗</button>}
    </div>
    <small role="status">{notice || (ready ? "Sends one line to this agent’s terminal." : "Use the terminal for live instructions or approvals.")}</small>
  </form>;
}

export function TaskWorkspace({home, title, session, status, close, changes, team, roles, details}:{
  home:boolean; title:string; session?:CanvasSession; status:string; close:()=>void;
  changes?:ReactNode; team?:ReactNode; roles?:ReactNode; details:()=>void;
}) {
  const [focus, toggle]=useState(false);
  const [tab, select] = useState(changes?"Changes":"Activity");
  const review = changes || (session && !session.pendingUsage && <SessionChanges key={session.id} id={session.id}/>);
  return <div className="task-workspace" data-focus={focus}>
    <header>
      <button onClick={close}>← {home ? "Home" : "Board"}</button>
      <strong title={title}>{title}</strong>
      {roles}
      <button aria-pressed={focus} onClick={()=>toggle(!focus)}>{focus?"Show details":"Focus"}</button>
      {session?.openTerminal && <button onClick={session.openTerminal}>Terminal ↗</button>}
      <button onClick={details}>{changes?"Task details":"Session details"}</button>
    </header>
    <div className="workspace-panes">
      <div className="workspace-chat">
        <header><strong>Conversation</strong><small>{session?.source_label} · {status}</small></header>
        <div className="inspector-body">
          {session && !session.pendingUsage ?
            <Conversation key={session.id} session={session}/> :
            <><div className="inspector-message"><strong>Task</strong><p>{title}</p></div>
              <small>{session?.openTerminal?"Waiting for a transcript. The live terminal is available now.":"No connected agent. Check the task details or session history."}</small></>}
        </div>
        {session && <Reply session={session} key={session.terminalId || session.id}/>}
      </div>
      <div className="workspace-side">
        <header>{[...(review?["Changes"]:[]),...(team?["Team"]:[]),"Activity"].map(name=>
          <button key={name} aria-pressed={tab===name} onClick={()=>select(name)}>{name}</button>)}</header>
        <div className="workspace-content">
          {tab==="Changes" && review ? review : tab==="Team" ? team : session ? <>
            <h3>{session.project_name}</h3>
            {!session.pendingUsage && <Handoff key={session.id} session={session} title={title}/>}
            <p>{session.model || session.source_label} · {session.total_tokens.toLocaleString()} tokens</p>
            <p>{session.tool_count} tool calls · {session.tool_errors} errors</p>
            <ol>{session.recent_tools.slice().reverse().map(([name,state],i)=>
              <li key={i}>{name} <small>{state}</small></li>)}</ol>
            {!session.tool_count && <small>No recorded tools yet.</small>}
          </> : <small>Waiting for activity…</small>}
        </div>
      </div>
    </div>
  </div>;
}
