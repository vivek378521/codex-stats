import { IconButton } from "./IconButton";
import { useEffect, useMemo, useRef, useState } from "react";
import { Avatar } from "./Avatar";
import { cost } from "./SessionRows";
import type { CanvasSession as Session } from "./types";

const labels = {
  working: "Working", repeating: "Repeated tool calls", done: "Turn ended",
  failed: "Failed", waiting: "Needs input", unknown: "Last activity",
};
const seenKey = "stats.agentsSeen";
function readSeen() {
  try { return Number(localStorage.getItem(seenKey)) || 0; } catch { return 0; }
}

// Keep the previous visit fixed while this view is open. Only persist a timestamp.
function useLastVisit(live: boolean) {
  const [visit, setVisit] = useState(() => ({since:readSeen(), returned:Date.now()}));
  useEffect(() => {
    if (!live) return;
    function leave() {
      try { localStorage.setItem(seenKey, String(Date.now())); } catch { /* private browsing */ }
    }
    function visibility() {
      if (document.hidden) leave();
      else setVisit({since:readSeen(), returned:Date.now()});
    }
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", leave);
    return () => {
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", leave);
      if (!document.hidden) leave();
    };
  }, [live]);
  return live ? visit : {since:0, returned:0};
}

type Step = { session: Session; time: number; label: string };
function moments(rows: Session[], since: number, until: number) {
  const steps: Step[] = [];
  for (const session of rows) {
    const start = Date.parse(session.created_at || "");
    const status = Date.parse(session.status.at || "");
    const latest = Date.parse(session.updated_at || "");
    if (start > since && start <= until) steps.push({session, time:start, label: session.parent_id ? "Subagent started" : "Session started"});
    const time = Number.isFinite(status) ? status : latest;
    if (time > since && time <= until && !(time === start && session.openTerminal)) steps.push({ session, time, label: labels[session.status.state] });
    if (latest > since && latest <= until && latest > time) steps.push({ session, time:latest, label:"Session updated" });
  }
  return steps.sort((a,b) => a.time-b.time).slice(-30);
}

function Replay({steps, inspect, close, plain}: {
  steps: Step[]; inspect: (id:string) => void; close: () => void; plain: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [index, move] = useState(0);
  const [playing, play] = useState(false);
  useEffect(() => { dialog.current?.showModal(); }, []);
  useEffect(() => {
    if (!playing) return;
    if (index === steps.length-1) { play(false); return; }
    const id = setTimeout(() => move(index+1), Math.min(1800, 15000 / steps.length));
    return () => clearTimeout(id);
  }, [index, playing, steps]);
  const { session, time, label } = steps[index];
  return <dialog className="catch-replay" ref={dialog} onClose={close} aria-label="Catch up">
    <header><strong>Catch up</strong><IconButton icon="close" aria-label="Close replay" onClick={() => dialog.current?.close()} /></header>
    <small>Recent starts and latest updates · {index+1} of {steps.length}</small>
    <article key={index}>
      <Avatar id={session.id} label={session.agent_name} plain={plain}/>
      <div><small>{session.project_name} · {session.agent_name}</small>
        <h3>{session.title}</h3><b>{label}</b> · {new Date(time).toLocaleString()}
      </div>
    </article>
    <div className="catch-track" aria-label="Timeline">
      {steps.map((step,i) => <button key={i} aria-label={`Event ${i+1} · ${step.session.title} · ${step.label}`}
        aria-current={i===index ? "step" : undefined} title={step.session.title+" · "+step.label}
        className={i<=index ? "elapsed" : ""} onClick={() => {play(false);move(i);}}>
        <span style={{height:step.label.endsWith("started") ? 13 : 25}}/>
      </button>)}
    </div>
    <input aria-label="Catch up event" type="range" min={0} max={steps.length-1} value={index}
      onChange={event => { play(false); move(Number(event.target.value)); }}/>
    <footer>
      {steps.length > 1 && <button onClick={() => {
        if (index === steps.length-1) move(0);
        play(!playing);
      }}>{playing ? "Pause replay" : "Play replay"}</button>}
      <button onClick={() => { dialog.current?.close(); inspect(session.id); }}>Open session ↗</button>
    </footer>
  </dialog>;
}

export function CatchUp({rows, live, inspect, plain, onAttention, waiting, range}: {
  rows: Session[]; live: boolean; inspect: (id:string) => void; plain: boolean;
  onAttention: () => void; waiting: number; range: string;
}) {
  const {since,returned} = useLastVisit(live);
  const [steps, setSteps] = useState<Step[]>([]);
  const summary = useMemo(() => {
    let working = 0, ended = 0, changed = 0;
    let issue: Session | undefined;
    let largest: Session | undefined;
    let spend = 0;
    for (const s of rows) {
      spend += s.cost_usd ?? 0;
      if ((s.cost_usd ?? 0) > (largest?.cost_usd ?? 0)) largest = s;
      if (s.status.state === "working") working++;
      if (s.status.state === "done") ended++;
      if (s.status.state === "repeating" || (s.status.state === "failed" && !issue)) issue = s;
      if (since && [s.created_at,s.updated_at,s.status.at].some(stamp => {
        const time = Date.parse(stamp || "");
        return time > since && time <= returned;
      })) changed++;
    }
    return {working, ended, changed, issue, largest, spend, price:cost(rows)};
  }, [rows,since,returned]);
  const {working, ended, changed, issue, price, largest, spend} = summary;
  const away = since > 0 && changed > 0;
  const headline = waiting ? (waiting === 1 ? "One agent needs you" : waiting+" agents need you")
    : issue ? (issue.status.state === "repeating" ? "Repeated tool calls" : "A session failed")
    : working ? (working === 1 ? "One agent working" : working+" agents working")
    : rows.length + (rows.length === 1 ? " session" : " sessions");
  function catchUp() {
    const events = moments(rows, away ? since : 0, away ? returned : Infinity);
    if (events.length) setSteps(events);
    else if (rows.length) inspect(rows[0].id);
  }
  if (!rows.length && !steps.length) return null;
  return <div className="catch-up" data-alert={!!waiting || !!issue}>
    <div>
      <small>{away ? "While you were away · "+changed+" updated" : range}</small>
      <strong>{headline}</strong>
      <span>{(waiting || issue) && working > 0 ? working+" working · " : ""}
        {ended > 0 && ended+(ended===1?" turn ended · ":" turns ended · ")}{price} {rows.length === 1 ? "for this session" : "across matching sessions"}</span>
    </div>
    {!waiting && !issue && largest && rows.length > 1 && (
      <button className="catch-cost" title={largest.title} onClick={() => inspect(largest.id)}>
        <small>Highest cost</small>
        <b>{largest.project_name} · {Math.round(100 * largest.cost_usd! / spend)}% of priced spend ↗</b>
      </button>
    )}
    {waiting > 0 ? <button className="canvas-attention" aria-label={waiting+(waiting===1?" needs you":" need you")} onClick={onAttention}>Review input →</button>
      : issue && <button onClick={() => inspect(issue.id)}>Inspect session →</button>}
    <button onClick={catchUp}>▷ Catch up</button>
    {steps.length > 0 && <Replay steps={steps} plain={plain} inspect={inspect} close={() => setSteps([])}/>}
  </div>;
}
