import { IconButton } from "./IconButton";
import { QuickTask } from "./QuickTask";
import { TaskWorkspace } from "./TaskWorkspace";
import { conversationState, followUpMinutes, readDismissals, readMinutes } from "./conversations";
import { TaskTeam, type Comms, type Team } from "./TaskTeam";
import { useEffect, useRef, useState } from "react";
import { api, requestLaunch } from "./Terminals";
import type { CanvasSession } from "./types";

type Task = {
  id: string;
  brief: string;
  directory: string | null;
  agent: string | null;
  terminal: string | null;
  session: string | null;
  done: number;
  team?: Team;
};
type Changes = { status: string; diff: string };
const lanes = ["Backlog", "In progress", "Needs me", "Review", "Recent"];
const hints = ["Save an idea for later", "Start a task to see progress", "No requests for input", "Finished runs appear here", "No recent conversations"];

function Review({task}: {task: Task}) {
  const [changes, setChanges] = useState<Changes>();
  const [error, setError] = useState("");
  const [revision, refresh] = useState(0);
  useEffect(() => {
    let current = true;
    setError("");
    setChanges(undefined);
    api<Changes>("task-changes", {id:task.id})
      .then(data => { if (current) setChanges(data); })
      .catch(e => { if (current) setError(e.message); });
    return () => { current = false; };
  }, [task.id, revision]);
  return <>
    <header><strong>Repository changes</strong><button onClick={() => refresh(revision + 1)}>Refresh diff</button></header>
    <small>{task.directory} · {task.team?.base ? "All tracked edits since the worktree was created." : "All uncommitted changes, including edits by others."} Untracked files are listed only.</small>
    {error || (!changes ? <p>Reading Git changes…</p> :
      <pre>{changes.status || "Clean working tree"}{"\n"}{changes.diff.split("\n").map((line,i) =>
        <span key={i} className={line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : ""}>{line}{"\n"}</span>)}</pre>)}
  </>;
}

export function TaskBoard({sessions, inspect, connection, comms}: {
  comms: Comms;
  sessions: CanvasSession[]; inspect: (id:string) => void; connection: string;
}) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [failure, setFailure] = useState("");
  const [error, setError] = useState("");
  const [query, search] = useState("");
  const [minutes, setMinutes] = useState(readMinutes);
  const [now, tick] = useState(Date.now);
  const [dismissals, setDismissals] = useState(readDismissals);
  useEffect(() => {
    const timer = setInterval(() => tick(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  function dismiss(id: string, revision?: string) {
    const next = {...dismissals};
    delete next[id];
    if (revision) next[id] = revision;
    const saved = Object.fromEntries(Object.entries(next).slice(-500));
    setDismissals(saved);
    try { window.savePreference("workspace.dismissed", JSON.stringify(saved)); }
    catch { setFailure("Conversation changes are only available in this window."); }
  }
  const focusKey = "workspace.focus." + location.pathname;
  const [focus, setFocus] = useState(()=>{
    try { return localStorage.getItem(focusKey) || ""; } catch { return ""; }
  });
  const [role, setRole] = useState(0);
  function navigate(next="") {
    setRole(0);
    setFocus(next);
    try { localStorage.setItem(focusKey,next); } catch { /* Storage is optional. */ }
  }
  const [archive, showArchive] = useState(false);
  const [editing, edit] = useState<string>();
  const [brief, write] = useState("");
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const board = useRef<HTMLDivElement>(null);
  const current = tasks.find(t => t.id === editing);

  function open(task?: Task) {
    setError("");
    edit(task?.id || "");
    write(task?.brief || "");
    dialog.current?.showModal();
    requestAnimationFrame(() => dialog.current?.querySelector("textarea")?.focus());
  }
  function close() {
    dialog.current?.close();
    edit(undefined);
  }
  useEffect(() => {
    let sequence = 0;
    async function load() {
      const n = ++sequence;
      try {
        const data = await api<Task[]>("tasks");
        if (sequence === n) {
          setTasks(data);
          setFailure("");
        }
      } catch (e) {
        if (sequence === n) setFailure((e as Error).message);
      }
    }
    function shortcut(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "n" &&
          board.current?.offsetWidth && !document.querySelector("dialog[open],.agent-launch")) {
        e.preventDefault();
        open();
      }
    }
    void load();
    const timer = setInterval(load, 4000);
    window.addEventListener("tasks-updated", load);
    document.addEventListener("keydown", shortcut);
    return () => {
      sequence++;
      clearInterval(timer);
      window.removeEventListener("tasks-updated", load);
      document.removeEventListener("keydown", shortcut);
    };
  }, []);

  async function change(action:string, launch = false) {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api<{id:string}>(action, {id:editing, brief, done:!current?.done});
      close();
      navigate();
      if (action === "task-save") { search(""); showArchive(false); }
      window.dispatchEvent(new Event("tasks-updated"));
      if (launch) requestLaunch("",false,"",{id:result.id, brief:brief.trim()});
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  const byTerminal = new Map(sessions.filter(s => s.terminalId).map(s => [s.terminalId,s]));
  const bySession = new Map(sessions.map(s => [s.id,s]));
  const linked = (task: Pick<Task,"terminal"|"session">) => (task.terminal ? byTerminal.get(task.terminal) : undefined) || bySession.get(task.session || "");
  const selected = current && linked(current);
  const activity = (s: CanvasSession) => conversationState(s, now, dismissals[s.id], minutes);
  function lane(s?: CanvasSession) {
    if (!s) return 2;
    const {column} = conversationState(s,now,undefined,minutes);
    if (column===1 || column===2) return column;
    if (s.status.state==="done") return 3;
    return s.openTerminal ? 4 : 2;
  }
  function roleStatus(s?: CanvasSession) {
    return s ? activity(s).label : "Run unavailable";
  }
  const owned = new Set(tasks.flatMap(t => [linked(t)?.id,...(t.team?.slots || []).map(m=>linked(m)?.id)]));
  const matches = (text:string) => text.toLowerCase().includes(query.trim().toLowerCase());
  const columns: React.ReactNode[][] = lanes.map(() => []);
  for (const task of tasks) {
    const s = linked(task);
    if (!!task.done !== archive || !matches([task.brief,task.agent,task.directory].join(" "))) continue;
    const roles=task.team?.slots || [];
    const running=roles.filter(m=>m.state==="running" && !(m.kind==="solo" && lane(linked(m))===3));
    const room=comms.rooms.find(r=>r.id===task.team?.room);
    const needsInput=roles.some(m=>m.error) || running.some(m=>lane(linked(m))===2 || (m.kind!=="solo" && lane(linked(m))===3));
    const teamLane = running.some(m=>lane(linked(m))===1) ? 1 : running.length ? 4 : 3;
    const index = archive || !task.terminal ? 0 : roles.length>1 ?
      (needsInput || room?.paused || room?.overlaps.length ? 2 : teamLane) : roles[0]?.state==="complete" ? 3 : lane(s);
    columns[index].push(<article key={task.id}>
      <button className="task-title" onClick={() => task.terminal ? navigate("task:"+task.id) : open(task)}>
        <strong>{task.brief}</strong>
        {roles.length>1 ? <small>{roles.length} agents · {roles.filter(m=>m.state==="complete" || (m.kind==="solo" && lane(linked(m))===3)).length} complete · {task.directory?.split("/").pop()}</small> : task.terminal && <small>{s?.source_label || task.agent} · {task.directory?.split("/").pop()} · {roleStatus(s)}</small>}
      </button>
      {roles.length>1 && <div className="task-roles">{roles.map((m,i)=>
        <button key={i} title={m.assignment || m.role} onClick={()=>open(task)}>
          <span>{m.role}</span><small>{m.error?"Retry":m.state==="running" ? roleStatus(linked(m)) : m.state}</small>
        </button>)}</div>}
      {!!room?.overlaps.length && <p role="alert">Overlap · {room.overlaps.join(", ")}</p>}
      {!task.terminal ? <button onClick={() => requestLaunch("",false,"",task)}>Start ↗</button> :
        <footer>
          {room && <button onClick={()=>comms.show(room.id)}>Comms {comms.unread(room) || ""}</button>}
          {s?.openTerminal && roles.length<=1 && <button onClick={s.openTerminal}>Terminal</button>}
          <button onClick={() => open(task)}>Review</button>
        </footer>}
    </article>);
  }
  const conversations = sessions
    .filter(s => !owned.has(s.id) && !s.is_subagent)
    .map(s => ({s, ...activity(s)}))
    .filter(row => row.visible)
    .sort((a,b) => Number(b.active)-Number(a.active) || b.time-a.time);
  const archivedCount = tasks.filter(t=>t.done).length + conversations.filter(row=>row.archived).length;
  const children = new Map<string, CanvasSession[]>();
  for (const child of sessions) {
    if (!child.parent_id) continue;
    const group=children.get(child.parent_id) || [];
    group.push(child);
    children.set(child.parent_id,group);
  }
  for (const row of conversations) {
    const {s,archived,active,column,label,elapsed,revision} = row;
    if (archive !== archived || !matches([s.title,s.source_label,s.project_name].join(" "))) continue;
    const agents = children.get(s.id) || [];
    const select = () => navigate(s.terminalId ? "terminal:"+s.terminalId : s.id);
    columns[column].push(<article key={s.id} className="board-conversation" data-active={active}>
      <button className="task-title" onClick={select}>
        <span className="conversation-state">{label} <small>{elapsed}</small></span>
        <strong>{s.title}</strong>
        <small>{s.source_label} · {s.project_name} · {s.requests} {s.requests===1?"request":"requests"}</small>
      </button>
      {!!agents.length && <details>
        <summary>{agents.length} {agents.length===1?"subagent":"subagents"}</summary>
        {agents.map(child=><button key={child.id} onClick={()=>inspect(child.id)}>
          {child.title} · {activity(child).label}
        </button>)}
      </details>}
      <footer>
        <button onClick={s.openTerminal || (()=>inspect(s.id))}>{s.openTerminal ? "Terminal" : "Inspect"} ↗</button>
        {!active && !s.openTerminal && <button onClick={()=>dismiss(s.id,archived?undefined:revision)}>
          {archived?"Reopen":"Mark done"}
        </button>}
      </footer>
    </article>);
  }
  const task = tasks.find(t=>"task:"+t.id===focus);
  const slots = task?.team?.slots || [];
  const conversation = task ? linked(slots[role] || task) :
    focus.startsWith("terminal:") ? byTerminal.get(focus.slice(9)) : bySession.get(focus);
  const inWorkspace = !!task || !!conversation;
  return <div className="task-board" ref={board}>
    {inWorkspace && <TaskWorkspace
      key={focus} title={task?.brief || conversation?.title || "Conversation"}
      status={roleStatus(conversation)} session={conversation} close={()=>navigate()}
      roles={slots.length>1 && <select aria-label="Conversation role" value={role}
        onChange={e=>setRole(Number(e.target.value))}>
        {slots.map((m,i)=><option key={i} value={i}>{m.role} · {m.agent}</option>)}
      </select>}
      details={()=>{if(task)open(task);else if(conversation)inspect(conversation.id);}}
      changes={task && <Review task={task}/>}
      team={task && <TaskTeam id={task.id} team={task.team} comms={comms} lookup={linked}
        closed={!!task.done} close={()=>navigate()} inspect={inspect}/>}
    />}
    {!inWorkspace && <>
    <header>
      <h2>{archive ? "Done" : "Workspace"}</h2>
      <span className={"canvas-mode mode-" + connection}>{connection}</span>
      <input type="search" aria-label="Filter tasks" placeholder="Filter tasks or projects" value={query} onChange={e => search(e.target.value)} />
      <button onClick={() => showArchive(!archive)}>{archive ? "Back to board" : "Done · " + archivedCount}</button>
      <button className="task-primary" onClick={() => open()}>＋ New task</button>
    </header>
    {!archive && <QuickTask started={id=>navigate("task:"+id)}/>}
    {failure && <p role="alert">{failure}</p>}
    <div className="task-columns">
      {(archive ? ["Done"] : lanes).map((label,i) => <section key={label}>
        <h3>{label} <small>{columns[i].length}</small></h3>
        {!archive && i===1 && <label className="follow-up" title="Keep a conversation here after a reply. Only a Working badge indicates live execution.">
          Follow-up window
          <select value={minutes} onChange={e=>{
            setMinutes(Number(e.target.value));
            try { window.savePreference("workspace.followUp",e.target.value); }
            catch { setFailure("Follow-up window changed for this window only."); }
          }}>
            {followUpMinutes.map(n=><option key={n} value={n}>{n?n+" min":"Off"}</option>)}
          </select>
        </label>}
        {!archive && label==="Recent" && <small>Last 24 hours and idle terminals</small>}
        {columns[i].length ? columns[i] : <p>{query ? "No matches" : archive ? "No finished tasks" : hints[i]}</p>}
        {!i && !archive && <button onClick={() => open()}>＋ Add task</button>}
      </section>)}
    </div>
    </>}
    <dialog ref={dialog} onClose={() => { edit(undefined); write(""); }}>
      <header><h2>{current?.terminal ? "Task workspace" : editing ? "Edit task" : "New task"}</h2>
        <IconButton icon="close" onClick={close} aria-label="Close task" /></header>
      {editing && !current ? <p>Task unavailable</p> : current?.terminal ? <>
        <p className="task-brief">{current.brief}</p>
        <footer>
          {selected?.openTerminal && <button onClick={() => { close(); selected.openTerminal?.(); }}>Open terminal</button>}
          {selected && !selected.id.startsWith("terminal:") && <button onClick={() => { close(); inspect(selected.id); }}>Session details</button>}
          <button onClick={() => { edit(""); write(current.brief + "\n\n"); requestAnimationFrame(() => dialog.current?.querySelector("textarea")?.focus()); }}>New task from this</button>
          <button className="task-primary" disabled={busy} onClick={() => change("task-done")}>{current.done ? "Reopen" : "Mark done"}</button>
        </footer>
        <small>Marking done archives the card. The terminal and files stay unchanged.</small>
        <TaskTeam id={current.id} team={current.team} comms={comms} lookup={linked} closed={!!current.done} close={close} inspect={inspect}/>
        <Review task={current}/>
      </> : <form onSubmit={e => {e.preventDefault(); void change("task-save");}}>
        <textarea aria-label="Task instructions" placeholder="What should the agent do?" required maxLength={8000} value={brief} onChange={e => write(e.target.value)} />
        <footer><small>Saved locally · Choose a project and agent at launch</small>
          <button disabled={busy || !brief.trim()}>{editing ? "Save changes" : "Add to backlog"}</button>
          <button type="button" className="task-primary" disabled={busy || !brief.trim()} onClick={() => change("task-save",true)}>Save &amp; launch ↗</button></footer>
      </form>}
      {current && (!current.terminal || !!current.done) && <button disabled={busy} onClick={() => {
        if (confirm("Delete this task from the workspace?")) void change("task-delete");
      }}>Delete task</button>}
      {error && <p role="alert">{error}</p>}
    </dialog>
  </div>;
}
