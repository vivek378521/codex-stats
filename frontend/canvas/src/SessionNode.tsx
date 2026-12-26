import { memo, type CSSProperties } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import { Avatar } from "./Avatar";
import type { SessionFlowNode } from "./layout";
import type { StatusState } from "./types";

const STATUS_LABEL: Record<StatusState, string> = {
  working: "Working",
  repeating: "Repeating",
  waiting: "Needs you",
  done: "Turn ended",
  failed: "Failed",
  unknown: "Unknown",
};

const STATUS_SYMBOL: Record<StatusState, string> = {
  working: "●",
  repeating: "↻",
  waiting: "Ⅱ",
  done: "✓",
  failed: "!",
  unknown: "?",
};

export function formatCount(value: number | null): string {
  if (value === null) return "Not recorded";
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}m`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return String(value);
}

export function formatElapsed(duration: number | null, updatedAt: string | null): string {
  if (duration !== null) {
    if (duration < 60) return `${duration}s`;
    if (duration < 3_600) return `${Math.floor(duration / 60)}m`;
    if (duration < 86_400) return `${Math.floor(duration / 3_600)}h`;
    return `${Math.floor(duration / 86_400)}d`;
  }
  if (!updatedAt) return "Not recorded";
  const parsed = Date.parse(updatedAt);
  if (!Number.isFinite(parsed)) return "Not recorded";
  const minutes = Math.max(0, Math.round((Date.now() - parsed) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  if (minutes < 1_440) return `${Math.floor(minutes / 60)}h ago`;
  return `${Math.floor(minutes / 1_440)}d ago`;
}

function SessionNodeComponent({ data }: NodeProps<SessionFlowNode>) {
  const { session, zoom, onInspect } = data;
  const state = session.status.state;
  const action = session.latest_action === "Not recorded"
    ? session.requests + (session.requests === 1 ? " request" : " requests")
    : session.latest_action;
  return (
    <article style={{ "--project-hue": data.hue } as CSSProperties} className={`session-card status-${state}${data.selected ? " is-selected" : ""}`}>
      {session.revision > 1 && <span key={session.revision} className="session-flash" aria-hidden="true" />}
      <Handle type="target" position={data.vertical ? Position.Top : Position.Left} className="canvas-handle" />
      <div className="session-card-top">
        <Avatar id={session.id} plain={data.plainAvatar} label={session.agent_name} />
        <div className="session-card-heading">
          <div className="session-identity">
            <div className="session-project-line">
              <strong className="session-project" title={session.project_name}>{session.project_name}</strong>
            </div>
            <span className="session-agent">{session.agent_name}{session.is_subagent && " · Subagent"}</span>
          </div>
          <span className={`status-pill status-${state}`}>
            <span aria-hidden="true">{STATUS_SYMBOL[state]}</span> {session.openTerminal && (state==="unknown" || state==="done") ? "Idle" : STATUS_LABEL[state]}
          </span>
        </div>
      </div>
      <h3 className="session-title" title={session.title}>{session.title}</h3>
      {zoom >= 0.5 && (
        <p className="session-action">
          {session.openTerminal ? (
            <button className="nodrag terminal-open" type="button"
              aria-label={`Open running terminal for ${session.project_name}`}
              onClick={e=>{e.stopPropagation(); session.openTerminal?.();}}>▶ Open terminal</button>
          ) : <>
          {session.latest_action !== "Not recorded" && <span className="session-action-label">Last tool · </span>}
          {action}{state === "repeating" && " ×" + session.status.evidence.count} · {formatElapsed(session.duration_seconds, session.updated_at)}</>}
        </p>
      )}
      <div className="session-meta">
        <span title={session.model ?? undefined}>{session.model || (session.openTerminal ? "Harness default" : "Model not recorded")}</span>
        {session.pendingUsage ? <span>Waiting for usage</span> : <span>{formatCount(session.total_tokens)} tokens
          {session.cost_usd != null && " · $" + session.cost_usd.toFixed(2)}
          {session.treeCost && " · Tree " + session.treeCost}</span>}
      </div>
      <button
        type="button"
        aria-label={`Inspect ${session.title}`}
        className="session-inspect"
        onClick={(event) => {
          event.stopPropagation();
          onInspect(session.id);
        }}
      >↗</button>
      <Handle type="source" position={data.vertical ? Position.Bottom : Position.Right} className="canvas-handle" />
    </article>
  );
}

export const SessionNode = memo(SessionNodeComponent);
