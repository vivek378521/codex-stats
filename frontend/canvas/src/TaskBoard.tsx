import {ReturnSummary} from "./ReturnSummary";
import { OpenProject } from "./DeskTools";
import { IconButton } from "./IconButton";
import { QuickTask, type TaskDraft } from "./QuickTask";
import { Reply, TaskWorkspace } from "./TaskWorkspace";
import { conversationState, followUpMinutes, readDismissals, readMinutes } from "./conversations";
import { TaskTeam, type Comms, type Team } from "./TaskTeam";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, canResume, requestLaunch } from "./Terminals";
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

const homeLabels = ["Saved for later","Working","Needs your attention","Ready for review","Recent","Between turns"];

function lastAction(name:string) {
  const labels:Record<string,string>={"exec command":"Ran a command","apply patch":"Edited files","request user input":"Asked for input","write stdin":"Checked a terminal"};
  return labels[name.toLowerCase()] || name;
}

function QuickReply({session}: {session?:CanvasSession}) {
  const [open, toggle] = useState(false);
  if (!session?.terminalId || session.status.state!=="done" || session.ended_at ||
      session.source==="dsh" || session.source==="hermes") return null;
  return <>
    <button className="desk-reply" aria-expanded={open} onClick={()=>toggle(!open)}>{open ? "Close reply" : "Reply ↗"}</button>
    {open && <Reply key={session.terminalId} session={session} inline/>}
  </>;
}

function Review({task,session}: {task: Task;session?:CanvasSession}) {
  const [comment,write]=useState("");
  const [note,notify]=useState("");
  const [busy,wait]=useState(false);
  const ready=session?.terminalId && session.status.state==="done" && !session.ended_at &&
    !["hermes","dsh"].includes(session.source);
  async function send(){
    if(!ready || busy || !comment.trim()) return;
    wait(true);
    try {
      await api("follow-up",{id:session?.terminalId,cursor:session?.terminalCursor,text:comment.trim().replace(/[\r\n]+/g," ")});
      write("");notify("Sent to the selected agent.");
    } catch(e){notify((e as Error).message);}
    finally {wait(false);}
  }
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
  let file="";
  let number=0;
  const lines=changes?.diff.split("\n") || [];
  return <>
    <header><strong>Repository changes</strong><button onClick={() => refresh(revision + 1)}>Refresh diff</button></header>
    <small>{task.directory} · {task.team?.base ? "All tracked edits since the worktree was created." :
      task.team?.start_commit ? "All tracked changes since launch, including other edits in this checkout." :
      "All uncommitted changes, including edits by others."} Untracked files are listed only.</small>
    {error || (!changes ? <p>Reading Git changes…</p> : <>
      <p>{lines.filter(l=>l.startsWith("+")&&!l.startsWith("+++")).length} additions · {lines.filter(l=>l.startsWith("-")&&!l.startsWith("---")).length} deletions in preview</p>
      <small>Select a changed line to add a review comment.</small>
      <pre>{changes.status || "Clean working tree"}{"\n"}{lines.map((line,i)=>{
        if(line.startsWith("diff --git ")) file="";
        if(line.startsWith("+++ b/")) file=line.slice(6).split("\t")[0];
        const hunk=line.match(/^@@ -[0-9,]+ \+(\d+)/);
        if(hunk) number=Number(hunk[1]);
        const ref=file+":"+number;
        const changed=file && /^[+-]/.test(line) && !line.startsWith("+++ ");
        if(file && !line.startsWith("-") && !hunk) number++;
        return <span key={i} className={line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : ""}>
          {changed ? <button className="review-line" title={"Comment on "+ref} onClick={()=>{
            write(c=>c+(c?"\n":"")+ref+" "+line.slice(0,100)+" — ");notify("");
          }}>{line}</button> : line}
          {file && line.startsWith("+++ b/") && task.directory && <OpenProject file={file} directory={task.directory}/>}{"\n"}
        </span>;
      })}</pre>
      {comment && <div className="desk-context">
        <textarea aria-label="Review comments" value={comment} readOnly={busy} onChange={e=>write(e.target.value)}/>
        <footer><button onClick={()=>navigator.clipboard.writeText(comment).then(()=>notify("Copied."),()=>notify("Select the text to copy."))}>Copy</button>
          {ready && <button className="task-primary" disabled={busy || comment.length>4000} onClick={send}>Request changes · {session?.source_label}</button>}</footer>
        {!ready && <small>Copy into the original conversation or wait for a connected agent to finish.</small>}
      </div>}
      {note && <small role="status">{note}</small>}
    </>)}
  </>;
}

export function TaskBoard({draft, home, sessions, inspect, connection, comms}: {
  draft: React.RefObject<TaskDraft>;
  home: boolean;
  comms: Comms;
  sessions: CanvasSession[]; inspect: (id:string) => void; connection: string;
}) {
  const [overlaps, setOverlaps]=useState<Record<string,number>>({});
  const parallel=home && sessions.filter(s=>["working","repeating","waiting"].includes(s.status.state)).length>1;
  useEffect(()=>{
    if (!parallel) {setOverlaps({});return;}
    let active=true;
    async function check(){
      try {
        const result=await api<Record<string,number>>("overlaps");
        if(active)setOverlaps(result);
      } catch {if(active)setOverlaps({});}
    }
    void check();
    const timer=setInterval(check,8000);
    return ()=>{active=false;clearInterval(timer);};
  },[parallel]);
  const [undo, offerUndo]=useState<{id:string;task:boolean}>();
  useEffect(()=>{
    if (!undo) return;
    const timer=setTimeout(()=>offerUndo(undefined),12000);
    return ()=>clearTimeout(timer);
  },[undo]);
  const [filter, filterBy] = useState<number>();
  const [expanded, expand] = useState<number[]>([]);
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
    offerUndo(revision ? {id,task:false} : undefined);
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
  const [previous,setPrevious]=useState(()=>{
    try {return localStorage.getItem("workspace.last") || "";} catch {return "";}
  });
  const [role, setRole] = useState(0);
  const returnPoint = useRef<{top:number; key?:string} | undefined>(undefined);
  function navigate(next="") {
    if (next && home) {
      returnPoint.current = {top:board.current?.scrollTop || 0,
        key:document.activeElement?.closest<HTMLElement>("[data-entry]")?.dataset.entry};
    }
    if (next && !archive) {
      setPrevious(next);
      try {window.savePreference("workspace.last",next);} catch { /* window only */ }
    }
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
      if (e.key==="/" && !e.metaKey && !e.ctrlKey && !e.altKey && board.current?.offsetWidth &&
          !document.querySelector("dialog[open],.agent-launch,.agent-window") &&
          !(e.target as HTMLElement)?.closest?.("input,textarea,select,[contenteditable]")) {
        const input = board.current.querySelector<HTMLTextAreaElement>(".quick-task textarea");
        if (input) {e.preventDefault(); input.focus();}
      }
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
      if(action==="task-done" && current) offerUndo(current.done ? undefined : {id:current.id,task:true});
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
    return s ? activity(s).label : "Disconnected · no linked session";
  }
  const owned = new Set(tasks.flatMap(t => [linked(t)?.id,...(t.team?.slots || []).map(m=>linked(m)?.id)]));
  const matches = (text:string) => text.toLowerCase().includes(query.trim().toLowerCase());
  const columns: React.ReactNode[][] = homeLabels.map(() => []);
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
    const between = home && index===1 && (roles.length>1
      ? !running.some(m=>{const session=linked(m);return session && activity(session).active;})
      : s && activity(s).between);
    columns[between ? 5 : index].push(<article key={task.id} data-entry={"task:"+task.id}>
      <button className="task-title" onKeyDown={e=>{
        if(e.key===" " && !e.repeat){e.preventDefault();open(task);}
      }} onClick={() => task.terminal ? navigate("task:"+task.id) : open(task)}>
        <strong>{task.brief}</strong>
        {s && !!overlaps[s.id] && <small role="alert">Shared edits · {overlaps[s.id]} files</small>}
        {home && s?.status.state==="working" && s.latest_action && s.latest_action!=="Not recorded" &&
          <small className="desk-action">Last action · {lastAction(s.latest_action)}</small>}
        {roles.length>1 ? <small>{roles.length} agents · {roles.filter(m=>m.state==="complete" || (m.kind==="solo" && lane(linked(m))===3)).length} complete · {task.directory?.split("/").pop()}</small> : task.terminal && <small>{s?.source_label || task.agent} · {task.directory?.split("/").pop()} · {roleStatus(s)}</small>}
      </button>
      {roles.length>1 && <div className="task-roles">{roles.map((m,i)=>
        <button key={i} title={m.assignment || m.role} onClick={()=>open(task)}>
          <span>{m.role}</span><small>{m.error?"Retry":m.state==="running" ? roleStatus(linked(m)) : m.state}</small>
        </button>)}</div>}
      {!!room?.overlaps.length && <p role="alert">Overlap · {room.overlaps.join(", ")}</p>}
      {!task.terminal ? <button onClick={() => requestLaunch("",false,"",task)}>Start ↗</button> :
        <footer>
          {home && !archive && roles.length<=1 && s && canResume(s) && <button onClick={()=>requestLaunch(s.id,true)}>Resume</button>}
          {home && !archive && roles.length<=1 && <QuickReply session={s}/>}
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
    columns[home && row.between && !archive ? 5 : column].push(<article key={s.id} data-entry={s.id} className="board-conversation" data-active={active}>
      <button className="task-title" onKeyDown={e=>{
        if(e.key===" " && !e.repeat){e.preventDefault();inspect(s.id);}
      }} onClick={select}>
        <span className="conversation-state">{label} <small>{elapsed}</small></span>
        <strong>{s.title}</strong>
        {!!overlaps[s.id] && <small role="alert">Shared edits · {overlaps[s.id]} files</small>}
        {home && active && s.latest_action && s.latest_action!=="Not recorded" && <small className="desk-action">Last action · {lastAction(s.latest_action)}</small>}
        <small>{s.source_label} · {s.project_name} · {s.requests} {s.requests===1?"request":"requests"}</small>
      </button>
      {!!agents.length && <details>
        <summary>{agents.length} {agents.length===1?"subagent":"subagents"}</summary>
        {agents.map(child=><button key={child.id} onClick={()=>inspect(child.id)}>
          {child.title} · {activity(child).label}
        </button>)}
      </details>}
      <footer>
        {home && !archive && canResume(s) && <button onClick={()=>requestLaunch(s.id,true)}>Resume</button>}
        {home && !archive && <QuickReply session={s}/>}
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
  useLayoutEffect(()=>{
    const point = returnPoint.current;
    if (!point || focus || !board.current) return;
    returnPoint.current = undefined;
    if (!home) return;
    board.current.scrollTop = point.top;
    if (point.key) {
      const target = board.current.querySelector<HTMLButtonElement>('[data-entry="'+CSS.escape(point.key)+'"] .task-title');
      target?.focus({preventScroll:true});
      target?.scrollIntoView({block:"nearest"});
    }
  },[focus,home]);
  const last = previous;
  const lastTitle = last?.startsWith("task:") ? tasks.find(t=>!t.done && "task:"+t.id===last)?.brief :
    last && sessions.find(s=> (s.terminalId ? "terminal:"+s.terminalId : s.id)===last && !activity(s).archived)?.title;
  useEffect(()=>{
    function keyboard(e:KeyboardEvent){
      if(e.defaultPrevented || !board.current?.offsetWidth || document.querySelector("dialog[open],.agent-launch,.agent-window,.ws-drawer,.canvas-inspector") ||
        (e.target as HTMLElement)?.closest?.("input,textarea,select,[contenteditable]")) return;
      if(e.key==="Escape" && inWorkspace){e.preventDefault();navigate();}
      if(e.key.toLowerCase()==="r" && e.shiftKey && (e.ctrlKey||e.metaKey) && last && lastTitle && !inWorkspace){
        e.preventDefault();navigate(last);
      }
    }
    document.addEventListener("keydown",keyboard);
    return ()=>document.removeEventListener("keydown",keyboard);
  });
  const hour = new Date(now).getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const overview = home && !archive;
  const groups = [2,3,1,5,0,4].filter(i=>columns[i].length);
  const selectedGroup = filter!==undefined && groups.includes(filter) ? filter : undefined;
  const order = overview ? selectedGroup===undefined ? groups : [selectedGroup] : archive ? [0] : [0, 1, 2, 3, 4];
  const empty = columns.every(c=>!c.length);
  return <div className="task-board" data-home={overview && !inWorkspace} ref={board}>
    {inWorkspace && <TaskWorkspace home={home}
      key={focus} title={task?.brief || conversation?.title || "Conversation"}
      status={roleStatus(conversation)} session={conversation} close={()=>navigate()}
      roles={slots.length>1 && <select aria-label="Conversation role" value={role}
        onChange={e=>setRole(Number(e.target.value))}>
        {slots.map((m,i)=><option key={i} value={i}>{m.role} · {m.agent}</option>)}
      </select>}
      details={()=>{if(task)open(task);else if(conversation)inspect(conversation.id);}}
      changes={task && <Review task={task} session={conversation}/>}
      team={task && <TaskTeam id={task.id} team={task.team} comms={comms} lookup={linked}
        closed={!!task.done} close={()=>navigate()} inspect={inspect}/>}
    />}
    {!inWorkspace && <>
    <header>
      {overview && <svg className="desk-sun" viewBox="0 0 64 64" aria-hidden="true">
        <circle cx="32" cy="32" r="31" fill="currentColor" opacity=".09"/>
        <g fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round">
          <path d="M13 39h38M19 45h26M26 51h12M20 34a12 12 0 0 1 24 0M32 11v5M16 18l4 4M48 18l-4 4M10 31h4M50 31h4"/>
        </g>
      </svg>}
      {overview ? <div className="desk-greeting">
        <h2>{greeting}</h2>
        <small>{query.trim() ? "Matching tasks and conversations" : empty ? "What would you like to build today?" :
          [columns[2].length ? columns[2].length === 1 ? "1 needs attention" : columns[2].length + " need attention" : "All caught up",
           columns[3].length && columns[3].length + " ready for review",
           columns[1].length && columns[1].length + " working"].filter(Boolean).join(" · ")}</small>
      </div> : <h2>{archive ? "Done" : "Workspace"}</h2>}
        {!home && !archive && <label className="follow-up" title="Keep a conversation here after a reply. Only a Working badge indicates live execution.">
          Follow-up window
          <select value={minutes} onChange={e=>{
            setMinutes(Number(e.target.value));
            try { window.savePreference("workspace.followUp",e.target.value); }
            catch { setFailure("Follow-up window changed for this window only."); }
          }}>
            {followUpMinutes.map(n=><option key={n} value={n}>{n?n+" min":"Off"}</option>)}
          </select>
        </label>}
      <span className={"canvas-mode mode-" + connection}>{connection}</span>
      <input type="search" aria-label="Filter tasks" placeholder={overview ? "Search this desk" : "Filter tasks or projects"} value={query} onChange={e => {search(e.target.value); filterBy(undefined);}} />
      <button onClick={() => showArchive(!archive)}>{archive ? (home ? "Back to Home" : "Back to board") : "Done · " + archivedCount}</button>
      {!overview && <button className="task-primary" onClick={() => open()}>＋ New task</button>}
    </header>
    {overview && <ReturnSummary sessions={sessions} inspect={inspect}/>}
    {!archive && <QuickTask draft={draft} home={home} saved={()=>{search("");filterBy(undefined);}} started={id=>navigate("task:"+id)}/>}
    {overview && last && lastTitle && !query.trim() && selectedGroup===undefined &&
      <button className="desk-continue" title={"Reopen · ⌘/Ctrl Shift R · "+lastTitle} onClick={()=>navigate(last)}>
        <span>Continue</span><strong>{lastTitle}</strong><span aria-hidden="true">→</span>
      </button>}
    {undo && !archive && <div className="desk-undo" role="status">Moved to Done
      <button onClick={async()=>{
        if(!undo.task) dismiss(undo.id);
        else try {
          await api("task-done",{id:undo.id,done:false});
          offerUndo(undefined);
          window.dispatchEvent(new Event("tasks-updated"));
        } catch(e){setFailure((e as Error).message);}
      }}>Undo</button></div>}
    {failure && <p role="alert">{failure}</p>}
    {overview && groups.length>1 && <nav className="desk-filters" aria-label="Filter by status">
      <button aria-pressed={selectedGroup===undefined} onClick={()=>filterBy(undefined)}>All</button>
      {groups.map(i=><button key={i} aria-pressed={selectedGroup===i} onClick={()=>filterBy(selectedGroup===i ? undefined : i)}>
        {["Saved","Working","Needs you","Review","Recent","Between turns"][i]} <span>{columns[i].length}</span>
      </button>)}
    </nav>}
    <div className="task-columns">
      {overview && empty && <p>{query.trim() ? <>No matching tasks. <button onClick={()=>search("")}>Clear search</button></> : "Your tasks and conversations will appear here."}</p>}
      {order.map(i => {
        if (overview && !columns[i].length) return null;
        const label = archive ? "Done" : overview ? homeLabels[i] : lanes[i];
        const limit = overview && !expanded.includes(i) && !query.trim() ? 4 : columns[i].length;
        return <section key={i} data-lane={i}>
        <h3 title={label==="Recent" ? "Last 24 hours and idle terminals" : undefined}>{label} <small>{columns[i].length}</small></h3>
        {columns[i].length ? columns[i].slice(0,limit) : <p>{query ? "No matches" : archive ? "No finished tasks" : hints[i]}</p>}
        {overview && columns[i].length > 4 && !query.trim() &&
          <button onClick={()=>expand(expanded.includes(i) ? expanded.filter(n=>n!==i) : [...expanded,i])}>
            {expanded.includes(i) ? "Show less" : "Show "+(columns[i].length-4)+" more"}
          </button>}
        {!home && !i && !archive && <button onClick={() => open()}>＋ Add task</button>}
      </section>;})}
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
        <Review task={current} session={selected}/>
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
