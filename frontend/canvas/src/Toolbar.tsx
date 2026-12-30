import { IconButton } from "./IconButton";
import { running } from "./SessionRows";
import { memo, useState } from "react";
import { CatchUp } from "./CatchUp";
import { activity } from "./activity";
import { EMPTY_FILTERS, type CanvasSnapshot, type Filters } from "./types";

const ranges: Record<string,string> = {
  today:"Today", yesterday:"Yesterday", thisWeek:"This week", lastWeek:"Last week",
  week:"Last 7 Days", month:"Last 30 Days", all:"All Time"
};

interface ToolbarProps {
  quiet: boolean;
  toggleQuiet: () => void;
  following: boolean;
  toggleFollow: () => void;
  isolated: boolean;
  showAll: () => void;
  reset: () => void;
  sessions: CanvasSnapshot["sessions"];
  rows: CanvasSnapshot["sessions"];
  page: number;
  pageSize: number;
  matches: number;
  onPage: (page: number) => void;
  filters: Filters;
  onFilters: (filters: Filters) => void;
  snapshot: CanvasSnapshot;
  projects: [string, string][];
  sources: [string, string][];
  waiting: number;
  hiddenWaiting: number;
  onAttention: () => void;
  onRevealWaiting: () => void;
  zoom: number;
  onZoomIn: () => void;
  onZoomOut: () => void;
  onFit: () => void;
  onAutoLayout: () => void;
  onUndoLayout: () => void;
  canUndo: boolean;
  minimap: boolean;
  onMinimap: () => void;
  plainAvatar: boolean;
  onPlainAvatar: () => void;
  fullscreen: boolean;
  onFullscreen: () => void;
  sessionOptions: { id: string; label: string }[];
  onSelectSession: (id: string) => void;
}

function ToolbarComponent({
  quiet, toggleQuiet, following, toggleFollow, isolated, showAll, reset,
  sessions,
  rows, page, pageSize, matches, onPage,
  filters,
  onFilters,
  snapshot,
  projects,
  sources,
  waiting,
  hiddenWaiting,
  onAttention,
  onRevealWaiting,
  zoom,
  onZoomIn,
  onZoomOut,
  onFit,
  onAutoLayout,
  onUndoLayout,
  canUndo,
  minimap,
  onMinimap,
  plainAvatar,
  onPlainAvatar,
  fullscreen,
  onFullscreen,
  sessionOptions,
  onSelectSession,
}: ToolbarProps) {
  const [alerts, setAlerts] = useState(activity.enabled);
  const [blocked, setBlocked] = useState(false);
  async function toggleAlerts() {
    try {
      activity.enabled = !alerts && await Notification.requestPermission() === "granted";
      setBlocked(!alerts && !activity.enabled);
      setAlerts(activity.enabled);
    } catch {
      setBlocked(true);
    }
  }
  const [expanded, setExpanded] = useState(false);
  const set = (patch: Partial<Filters>) => onFilters({ ...filters, ...patch });
  const narrowed = filters.source !== "all" || filters.project !== "all" || filters.status !== "all" || !!filters.search;
  const modeLabel = snapshot.mode[0].toUpperCase() + snapshot.mode.slice(1);
  const latest = snapshot.sessions.find(s => s.id === snapshot.latest);
  const active = sessions.filter(running);
  const stale = ["offline", "reconnecting"].includes(snapshot.mode);
  return (
    <>
      <div className="canvas-toolbar">
        <CatchUp rows={rows} live={snapshot.mode === "live"} plain={plainAvatar}
          inspect={onSelectSession} waiting={waiting} onAttention={onAttention} range={ranges[filters.range]}/>
        <div className="canvas-toolbar-row">
          <span className={`canvas-mode mode-${snapshot.mode}`} role="status" title={new Date(snapshot.generated_at).toLocaleString()}>{modeLabel}</span>
          {snapshot.mode === "live" && active.length > 0 && (
            <label className="running-agents">
              <select aria-label="Running agents" value="" onChange={event => onSelectSession(event.target.value)}>
                <option value="" disabled>{active.length} running</option>
                {active.map(s => <option key={s.id} value={s.id}>{s.project_name} · {s.title}</option>)}
              </select>
            </label>
          )}
          <label className="canvas-find">
            <span>Search</span>
            <input type="search" aria-label="Find a session" value={filters.search}
              placeholder="Find a session" onChange={(event) => set({ search: event.target.value })} />
          </label>
          {matches > pageSize && (
            <select aria-label="Session range" value={page} onChange={event => onPage(Number(event.target.value))}>
              {Array.from({length: Math.ceil(matches / pageSize)}, (_, index) =>
                <option key={index} value={index}>
                  {index * pageSize + 1}–{Math.min(matches, (index + 1) * pageSize)} of {matches}
                </option>)}
            </select>
          )}
          <select aria-label="Time" value={filters.range} onChange={event => set({range:event.target.value})}>
            {Object.entries(ranges).map(([value,label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          <button className="canvas-filter-toggle" onClick={() => setExpanded(!expanded)} aria-expanded={expanded}>
            {expanded ? "Hide filters" : "Filters"}
          </button>
          <div className={`canvas-filters${expanded ? " is-open" : ""}`}>
            <label>
              Harness
              <select value={filters.source} onChange={(event) => set({ source: event.target.value })}>
                <option value="all">All harnesses</option>
                {sources.map(([source, label]) => (
                  <option key={source} value={source}>{label}</option>
                ))}
              </select>
            </label>
            <label>
              Project
              <select value={filters.project} onChange={(event) => set({ project: event.target.value })}>
                <option value="all">All projects</option>
                {projects.map(([project, label]) => (
                  <option key={project} value={project}>{label}</option>
                ))}
              </select>
            </label>
            <label>
              Status
              <select value={filters.status} onChange={(event) => set({ status: event.target.value })}>
                <option value="all">Any status</option>
                {["working", "repeating", "waiting", "done", "failed", "unknown"].filter(status =>
                  status === filters.status || snapshot.sessions.some(item => item.status.state === status)
                ).map((status) => (
                  <option key={status} value={status}>{status === "done" ? "Turn ended" : status[0].toUpperCase() + status.slice(1)}</option>
                ))}
              </select>
            </label>
            <label className="canvas-session-list">
              Session
              <select
                value=""
                onChange={(event) => {
                  if (event.target.value) onSelectSession(event.target.value);
                  setExpanded(false);
                }}
              >
                <option value="">Choose a session</option>
                {sessionOptions.map((option) => (
                  <option key={option.id} value={option.id}>{option.label}</option>
                ))}
              </select>
            </label>
          </div>
          {narrowed && <button type="button" className="canvas-reset"
            onClick={() => onFilters({...EMPTY_FILTERS,range:filters.range})}>Clear filters</button>}
        </div>
          {hiddenWaiting > 0 && (
            <button type="button" className="canvas-hidden-attention" onClick={onRevealWaiting}>
              {hiddenWaiting} hidden alerts · Reveal
            </button>
          )}
        {stale && <p className="canvas-coverage">Showing the last update. {snapshot.mode === "offline" ? "Reopen Agenting Desk to reconnect." : "Trying to reconnect…"}</p>}
        {snapshot.mode === "live" && (latest ? (
          <button className="canvas-latest" onClick={() => onSelectSession(latest.id)}>
            Latest activity · {latest.project_name} / {latest.title} · {latest.status.state === "done" ? "turn ended" : latest.status.state} ↗
          </button>
        ) : <span className="canvas-latest canvas-listening">Watching for local activity</span>)}
        {snapshot.coverage_note && <p className="canvas-coverage">{snapshot.coverage_note}</p>}
      </div>
      <div className="canvas-toolbar-secondary">
          {isolated && <button onClick={showAll}>Show all agents</button>}
          <button onClick={toggleQuiet} title="Focus mode (F)" aria-keyshortcuts="F" aria-pressed={quiet}>
            {quiet ? "Exit focus" : "Focus"}
          </button>
          <IconButton icon="minus" aria-label="Zoom out" title="Zoom out" onClick={onZoomOut} />
          <output aria-label="Zoom level">{Math.round(zoom * 100)}%</output>
          <IconButton icon="plus" aria-label="Zoom in" title="Zoom in" onClick={onZoomIn} />
          <button type="button" onClick={onFit}>Fit</button>
          {snapshot.mode === "live" && <button aria-pressed={following} onClick={toggleFollow}
            title="Follow the latest active agent">Follow</button>}
          {!quiet && <>
          <button type="button" onClick={reset}>Reset view</button>
          <button type="button" onClick={onAutoLayout}>Auto layout</button>
          {canUndo && <button type="button" onClick={onUndoLayout}>Undo layout</button>}
          <button className="canvas-map-toggle" type="button" aria-pressed={minimap} onClick={onMinimap}>Minimap</button>
          <button className="canvas-icon-toggle" type="button" aria-pressed={plainAvatar} onClick={onPlainAvatar}>Plain icons</button>
          {snapshot.mode === "live" && "Notification" in window &&
            <button type="button" aria-pressed={alerts && activity.enabled} onClick={toggleAlerts}>
              {blocked ? "Alerts blocked" : alerts && activity.enabled ? "Alerts on" : "Enable alerts"}
            </button>}
          {activity.updates.length > 0 && <select aria-label="Recent activity" value=""
            onChange={event => onSelectSession(event.target.value)}>
            <option value="">Recent activity</option>
            {activity.updates.map(({id, at, state, tokens}, index) => {
              const row = snapshot.sessions.find(s => s.id === id);
              return row && <option value={id} key={index}>
                {new Date(at).toLocaleTimeString()} · {row.project_name} · {state} · {tokens.toLocaleString()} tokens
              </option>;
            })}
          </select>}
          </>}
          {document.fullscreenEnabled && <IconButton icon="expand" onClick={onFullscreen} aria-label={fullscreen ? "Exit full screen" : "Full screen"} title="Toggle full screen" />}
      </div>
    </>
  );
}

export const Toolbar = memo(ToolbarComponent);
