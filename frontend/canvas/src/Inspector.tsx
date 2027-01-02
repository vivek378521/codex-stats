import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { SessionChanges } from "./SessionChanges";
import { IconButton } from "./IconButton";
import {ContextMeter} from "./ActivityReport";
import {canResume,requestLaunch} from "./Terminals";
import { CodexControl } from "./CodexControl";
import { timeline } from "./tree";
import { memo, useMemo, useEffect, useRef, useLayoutEffect, useState } from "react";
import { formatCount, formatElapsed } from "./SessionNode";
import type { CanvasSession, CanvasSnapshot } from "./types";

interface InspectorProps {
  match?:number;
  treeCost?: string;
  session: CanvasSession;
  snapshot: CanvasSnapshot;
  onClose: () => void;
  onInspect: (id: string) => void;
}

type Tab = "tools" | "usage" | "conversation";

interface MessagePage {
  messages: {role: string; text: string}[];
  before: number | null;
}

function SessionExport({id}: {id: string}) {
  const [raw, setRaw] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  async function save() {
    setBusy(true);
    setStatus("");
    try {
      const response = await fetch("export-session", {
        method: "POST",
        headers: {"X-Canvas": "export-session", "Content-Type": "application/json"},
        body: JSON.stringify({id, raw}),
      });
      if (!response.ok) throw new Error();
      const result = await response.json();
      setStatus(result.folder ? "Saved to " + result.folder : result.error);
    } catch {
      setStatus("Export unavailable. Check the live connection and try again.");
    } finally {
      setBusy(false);
    }
  }
  return <details className="session-export">
    <summary>Export session</summary>
    <p>Save the conversation, usage, costs and session details to Downloads / Agenting Desk.</p>
    <label><input type="checkbox" checked={raw} disabled={busy}
      onChange={event => {setRaw(event.target.checked); setStatus("");}} /> Include raw logs</label>
    <p className="inspector-muted">{raw
      ? "Raw logs can include secrets, source code and tool output. Review before sharing."
      : "Conversations may contain private information. Files stay on this device."}</p>
    <button type="button" className="inspector-parent" disabled={busy} onClick={save}>
      {busy ? "Saving…" : "Save session folder"}
    </button>
    <div role="status">{status}</div>
  </details>;
}

export function Conversation({ session, match }: { session: CanvasSession; match?:number }) {
  const [page, setPage] = useState<MessagePage | null>(null);
  const [before, setBefore] = useState<number | null>(match ?? null);
  const [error, setError] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    const body = end.current?.closest(".inspector-body");
    if (!body || !page) return;
    if (match && before===match) body.scrollTop=body.scrollHeight;
    else if (before !== null) body.scrollTop = 0;
    else if (follow.current) body.scrollTop = body.scrollHeight;
    const onScroll = () => { follow.current = body.scrollHeight - body.clientHeight - body.scrollTop < 60; };
    body.addEventListener("scroll", onScroll);
    return () => body.removeEventListener("scroll", onScroll);
  }, [page]);
  const revision = before === null ? session.revision : 0;
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ id: session.id });
    if (before !== null) params.set("before", String(before));
    setError(false);
    fetch("messages?" + params, { signal: controller.signal, cache: "no-store" })
      .then(response => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then(data => { if (!controller.signal.aborted) setPage(data); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [session.id, revision, before]);
  if (error) return <p>Conversation unavailable.</p>;
  if (!page) return <p>Loading messages…</p>;
  return (
    <section className="inspector-section">
      {page.before !== null && <button className="inspector-parent" onClick={() => setBefore(page.before)}>Older messages</button>}
      {before !== null && <button className="inspector-parent" onClick={() => { follow.current=true; setBefore(null); }}>Latest messages</button>}
      {!page.messages.length && <p>No readable messages yet. Canvas will check again as the session updates.</p>}
      {page.messages.map((message, i) => (
        <div key={i} className="inspector-message" data-match={!!match && match===before && i===page.messages.length-1} data-role={message.role}>
          <strong>{message.role === "user" ? "You" : session.agent_name || "Agent"}</strong>
          {message.role === "user" ? <p>{message.text}</p> :
            <div className="agent-markdown">
              <Markdown remarkPlugins={[remarkGfm]} components={{
                img: ({alt}) => <span>{alt || "Image"}</span>,
                a: ({href, children}) => href && /^https?:\/\//i.test(href)
                  ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
                  : <span>{children}</span>,
              }}>{message.text}</Markdown>
            </div>}
        </div>
      ))}
      <div ref={end} />
    </section>
  );
}

function formatTime(value: string | null): string {
  if (!value) return "Not recorded";
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed)) return "Not recorded";
  return new Date(parsed).toLocaleString();
}

function TreeReplay({session, sessions}: {session: CanvasSession; sessions: CanvasSession[]}) {
  const events = useMemo(() => timeline(session, sessions), [session, sessions]);
  const [position, setPosition] = useState(0);
  const [playing, setPlaying] = useState(false);
  const index = Math.min(position, events.length - 1);
  useEffect(() => {
    if (!playing) return;
    if (index >= events.length - 1) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => setPosition(index + 1), 950);
    return () => clearTimeout(timer);
  }, [playing, index, events.length]);
  if (events.length < 2) return null;
  const current = events[index];
  const states = new Map(events.slice(0,index+1).map(e => [e.session.id,e]));
  return <section className="inspector-section replay">
    <h3>Session replay</h3>
    <small>Recorded starts and latest states · one step per event</small>
    <p>{new Date(current.time).toLocaleString()} · {index+1}/{events.length}</p>
    <input type="range" aria-label="Session event" min={0} max={events.length-1} value={index}
      onChange={e => {setPlaying(false); setPosition(Number(e.target.value));}} />
    <button onClick={() => {
      if (index === events.length-1) setPosition(0);
      setPlaying(!playing);
    }}>{playing ? "Pause session" : "Play session"}</button>
    {Array.from(states.values(), e => <p key={e.session.id} style={{opacity:e === current ? 1 : .7}}>
      {e.session.id !== session.id && "↳ "}{e.session.title} · <strong>{e.state}</strong>
    </p>)}
  </section>;
}

function Replay({session}: {session: CanvasSession}) {
  const tools = session.recent_tools;
  const [position,setPosition] = useState(0);
  const [playing,setPlaying] = useState(false);
  const index = Math.min(position,tools.length-1);
  useEffect(() => {
    if (!playing) return;
    if (index === tools.length-1) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => setPosition(index+1), 850);
    return () => clearTimeout(timer);
  }, [playing,index,tools.length]);
  if (tools.length < 2) return null;
  return <section className="inspector-section replay">
    <h3>Tool replay</h3>
    <small>Last {tools.length} calls in recorded order · equal intervals</small>
    <p className={session.status.state === "repeating" && tools.length-index <= Number(session.status.evidence.count)
        ? "is-repeating" : undefined}>{session.tool_count-tools.length+index+1} / {session.tool_count} · {tools[index].join(" · ")}</p>
    <input aria-label="Replay tool call" type="range" min={0} max={tools.length-1} value={index}
      onChange={e => {setPlaying(false); setPosition(Number(e.target.value));}} />
    <button onClick={() => {
      if (index === tools.length-1) setPosition(0);
      setPlaying(!playing);
    }}>{playing ? "Pause" : "Play"}</button>
  </section>;
}

function InspectorComponent({ match, treeCost, session, snapshot, onClose, onInspect }: InspectorProps) {
  const [tab, setTab] = useState<Tab>(match?"conversation":"usage");
  const tabs: Tab[] = ["usage", "tools"];
  if (snapshot.mode === "live" && ["codex", "claude", "dsh", "opencode", "hermes"].includes(session.source)) tabs.push("conversation");
  const active = tabs.includes(tab) ? tab : "usage";
  const [compare, setCompare] = useState(false);
  const reviewing = active === "conversation" && compare && !session.pendingUsage;
  const parent = snapshot.sessions.find(item => item.id === session.parent_id);
  const children = snapshot.sessions.filter(item => item.parent_id === session.id);
  const reasons: Record<string, string> = {
    repeated_call: `The same tool ran ${session.status.evidence.count} times in a row with matching arguments. Check whether the results are changing.`,
    running: "The harness reported an active turn or tool.",
    input_requested: "Waiting for input in the harness.",
    turn_aborted: "The last turn was interrupted.",
    turn_failed: "The last turn failed.",
    task_complete: "The last turn ended. The session may continue.",
    turn_completed: "The last turn ended. The session may continue.",
  };
  return (
    <aside data-reviewing={reviewing} className="canvas-inspector" role="dialog" aria-label={`Inspector: ${session.title}`}>
      <div className="inspector-head">
        <div>
          <button type="button" className="inspector-eyebrow ws-project-link" onClick={()=>{
            onClose();
            window.dispatchEvent(new CustomEvent("stats-project",{detail:session.project_key}));
          }}>{session.project_name} ↗</button>
          <h2>{session.title}</h2>
        </div>
        <IconButton icon="close" autoFocus className="inspector-close" aria-label="Close inspector" onClick={onClose} />
      </div>
      {snapshot.mode==="live" && canResume(session) &&
        <button className="inspector-parent" onClick={()=>{onClose();requestLaunch(session.id,true)}}>Resume session</button>}
      {session.openTerminal && session.pendingUsage ? (
        <section className="inspector-section">
          <p>Waiting for the harness to record session usage.</p>
          <button className="inspector-parent" onClick={session.openTerminal}>Open live terminal</button>
        </section>
      ) : <>
      <div className="inspector-tabs" role="tablist" aria-label="Inspector views">
        {tabs.map((item) => (
          <button
            key={item}
            type="button"
            role="tab"
            aria-selected={active === item}
            className={active === item ? "is-active" : ""}
            onClick={() => setTab(item)}
          >
            {item[0].toUpperCase() + item.slice(1)}
          </button>
        ))}
        {active === "conversation" && <button aria-pressed={compare} onClick={() => setCompare(!compare)}>
          {compare ? "Hide changes" : "Changes"}
        </button>}
      </div>
      <div className="inspector-panes">
      <div className="inspector-body">
        <section className="inspector-section">
          <button className="ws-rename" onClick={()=>{
            const title=window.prompt("Local session name (leave blank to restore the original)",session.title);
            if(title!==null)window.dispatchEvent(new CustomEvent("stats-rename",{detail:{id:session.id,title:title.trim().slice(0,100)}}));
          }}>Rename session</button>
          <ContextMeter session={session}/>
          <p><strong>{session.source_label}</strong> · {session.model || "Model not recorded"}</p>
          <p className="inspector-muted">{reasons[session.status.reason] ?? "No confirmed turn outcome in this snapshot."}</p>
          {tabs.includes("conversation") && !session.id.startsWith("terminal:") && <SessionExport key={session.id} id={session.id} />}
          {session.status.state !== "unknown" && session.status.at && <p>{formatTime(session.status.at)}</p>}
        </section>
        {active === "conversation" && <Conversation key={session.id} match={match} session={session} />}
        {active === "usage" && (
          <section className="inspector-section">
            <h3>Usage</h3>
            <dl className="inspector-stats">
              <div><dt>Requests</dt><dd>{session.requests}</dd></div>
              <div><dt>Input</dt><dd>{formatCount(session.input_tokens)}</dd></div>
              <div><dt>Cached read</dt><dd>{formatCount(session.cached_input_tokens)}</dd></div>
              <div><dt>Output</dt><dd>{formatCount(session.output_tokens)}</dd></div>
              <div><dt>Total</dt><dd>{formatCount(session.total_tokens)}</dd></div>
              <div><dt>Cost</dt><dd>{session.cost_usd === null ? "Not recorded" : `$${session.cost_usd.toFixed(4)}`}</dd></div>
              {treeCost && <div><dt>Tree estimate · snapshot</dt><dd>{treeCost}</dd></div>}
              <div><dt>Cost basis</dt><dd>{session.cost_basis}</dd></div>
              <div><dt>Elapsed</dt><dd>{formatElapsed(session.duration_seconds, session.updated_at)}</dd></div>
              <div><dt>Created</dt><dd>{formatTime(session.created_at)}</dd></div>
              <div><dt>Last activity</dt><dd>{formatTime(session.updated_at)}</dd></div>
            </dl>
          </section>
        )}
        {active === "tools" && (
          <section className="inspector-section">
            <TreeReplay key={"tree"+session.id} session={session} sessions={snapshot.sessions} />
            <Replay key={session.id} session={session} />
            <h3>Tool calls</h3>
            <p>{session.tool_count} recorded · {session.tool_errors} errors</p>
            {session.recent_tools.length > 0 && <small>Latest first</small>}
            {session.recent_tools.slice(-5).reverse().map(([name, status], index) => (
              <p key={index} className={session.status.state === "repeating" ? "inspector-tool is-repeating" : "inspector-tool"}>{name} <span>{status}</span></p>
            ))}
          </section>
        )}
        {(session.parent_id || children.length > 0) && (
          <section className="inspector-section">
            <h3>Delegation</h3>
            {session.parent_id && !parent && <p>Parent outside this snapshot</p>}
            {parent && <button className="inspector-parent" onClick={() => onInspect(parent.id)}>← Parent · {parent.title}</button>}
            {children.map(child => (
              <button key={child.id} className="inspector-parent" onClick={() => onInspect(child.id)}>↳ {child.title}</button>
            ))}
          </section>
        )}
        {active !== "conversation" && <section className="inspector-section">
          <p className="inspector-muted">Saved HTML excludes conversations and tool arguments.</p>
        </section>}
      </div>
      {reviewing && <SessionChanges key={session.id} id={session.id}/>}
      </div>
      {snapshot.mode === "live" && session.source === "codex" && !session.openTerminal &&
        <CodexControl key={session.id} id={session.id} />}
      </>}
    </aside>
  );
}

export const Inspector = memo(InspectorComponent);
