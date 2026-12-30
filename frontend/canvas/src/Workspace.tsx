import { Inbox } from "./Inbox";
import { IconButton } from "./IconButton";
import { SearchResults, type Command, type Projects } from "./SearchResults";
import { ProjectOverview, ProjectHistory, MonthlySpending } from "./ProjectDetails";
import { Rows, cost, group, running, recent, type RowsProps } from "./SessionRows";
import { ActivityReport, Recommendations, dailySummary, useLiveTotals } from "./ActivityReport";
import { requestLaunch as launch } from "./Terminals";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { attention, treeCosts } from "./tree";
import { Inspector } from "./Inspector";
import type { CanvasSession as Session, CanvasSnapshot } from "./types";

export function useSaved(key: string, fallback: string) {
  const [value, set] = useState(() => {
    try {
      return localStorage.getItem(key) ?? fallback;
    } catch {
      return fallback;
    }
  });
  return [
    value,
    (next: string) => {
      set(next);
      try {
        window.savePreference(key, next);
      } catch {
        /* private browsing */
      }
    },
  ] as const;
}

function go(view: string) {
  document.querySelector<HTMLButtonElement>('[data-view-button="' + view + '"]')?.click();
}
function cacheShare(rows: Session[]) {
  const reported = rows.filter((s) => s.cached_input_tokens != null && s.input_tokens != null);
  const inputs = reported.reduce((v, s) => v + s.input_tokens!, 0);
  return inputs ? reported.reduce((v, s) => v + s.cached_input_tokens!, 0) / inputs : null;
}

function Digest({ rows, inspect, now }: RowsProps & { now: string }) {
  const end = new Date(now);
  const start = new Date(end);
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - 6);
  const previous = new Date(start);
  previous.setDate(previous.getDate() - 7);
  const week = rows.filter(
    (s) => s.created_at && Date.parse(s.created_at) >= +start && Date.parse(s.created_at) <= +end,
  );
  const last = rows.filter(
    (s) => s.created_at && Date.parse(s.created_at) >= +previous && Date.parse(s.created_at) < +start,
  );
  const tokens = week.reduce((v, s) => v + s.total_tokens, 0);
  const heavy = week.reduce<Session | undefined>(
    (a, s) => (!a || s.total_tokens > a.total_tokens ? s : a),
    undefined,
  );
  const cache = cacheShare(week),
    priorCache = cacheShare(last);
  const model = group(week, (s) => s.model || s.source_label).sort((a, b) => b[1].length - a[1].length)[0];
  return (
    <details>
      <summary>
        Weekly digest · {week.length} sessions · {cost(week)}
      </summary>
      <p>
        Sessions started {start.toLocaleDateString()} – {end.toLocaleDateString()} · {tokens.toLocaleString()}{" "}
        tokens. Previous seven days · {last.length} sessions · {cost(last)}.
      </p>
      {model && (
        <p>
          Most used · {model[0]} in {model[1].length} sessions.{" "}
          <button onClick={() => go("visual")}>Compare models</button>
        </p>
      )}
      {cache !== null && priorCache !== null && (
        <p>
          Reported cache reuse · {(100 * cache).toFixed(1)}% vs {(100 * priorCache).toFixed(1)}% the previous
          week.
        </p>
      )}
      {!!tokens && heavy && (
        <button onClick={() => inspect(heavy.id)}>
          Inspect largest session · {((100 * heavy.total_tokens) / tokens).toFixed(1)}% of tokens
        </button>
      )}
      {!week.length && <button onClick={() => go("stats")}>Browse history</button>}
    </details>
  );
}

function FloatingMonitor({
  mode,
  working,
  queue,
  inspect,
  hide,
}: {
  mode: string;
  working: number;
  queue: Session[];
  inspect: (id: string) => void;
  hide: () => void;
}) {
  const [popup, setPopup] = useState<Window | null>(null);
  const [blocked, setBlocked] = useState(false);
  function detach() {
    const win = window.open("", "_blank", "popup,width=365,height=160");
    if (!win) {
      setBlocked(true);
      return;
    }
    win.document.title = "Agent monitor";
    win.document.body.style.cssText = "background:#10152e;color:white;font:15px system-ui;margin:18px";
    win.addEventListener("pagehide", () => setPopup(null), { once: true });
    setPopup(win);
  }
  useEffect(() => {
    if (!popup) return;
    const close = () => popup.close();
    window.addEventListener("pagehide", close);
    return () => {
      window.removeEventListener("pagehide", close);
      close();
    };
  }, [popup]);
  const review = () => {
    window.focus();
    if (queue.length) inspect(queue[0].id);
    else go("canvas");
  };
  const summary = [
    mode,
    working ? working + " working" : "",
    queue.length ? queue.length + " awaiting input" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  return popup ? (
    createPortal(
      <>
        <p>{summary}</p>
        <button onClick={review}>Review in dashboard</button>
      </>,
      popup.document.body,
    )
  ) : (
    <div className="ws-monitor">
      <button onClick={review}>{summary}</button>
      <IconButton icon="open" aria-label="Detach monitor" title="Open a separate monitor window" onClick={detach} />
      <IconButton icon="close" aria-label="Close monitor" onClick={hide} />
      {blocked && <small>Allow pop-ups to detach.</small>}
    </div>
  );
}

export function Workspace({ snapshot }: { snapshot: CanvasSnapshot }) {
  useLiveTotals(snapshot);
  const [view, setView] = useState(document.body.dataset.view);
  const [storedProject, setProject] = useSaved("stats.project", "");
  const [saved, pin] = useSaved("stats.pinned", "");
  const [monitor, toggle] = useSaved("stats.monitor", "off");
  const [open, setOpen] = useState(false);
  const [filter, filterProjects] = useState("");
  const [projectLimit, showProjects] = useState(50);
  const [id, select] = useState("");
  const [match,setMatch]=useState<number>();
  const [attentionLimit, expand] = useState(2);
  const dialog = useRef<HTMLDialogElement>(null);
  const invoker = useRef<HTMLElement | null>(null);
  const host = document.getElementById("stats-workspace");
  const live = snapshot.mode === "live";
  const rows = useMemo(() => [...snapshot.sessions].sort(recent), [snapshot.sessions]);
  const pins = useMemo(() => saved.split(",").filter(Boolean), [saved]);
  const projects = useMemo(
    () =>
      group(rows, (s) => s.project_key).sort(
        ([a], [b]) => Number(pins.includes(b)) - Number(pins.includes(a)),
      ),
    [rows, pins],
  );
  const queue = useMemo(() => rows.filter(attention), [rows]);
  const work = useMemo(() => rows.filter(running), [rows]);
  const selected = id && rows.find((s) => s.id === id);
  const costs = useMemo(() => (id ? treeCosts(rows) : null), [id, rows]);

  const [project, current] = projects.find(([key]) => key === storedProject) ??
    projects[0] ?? ["", undefined];
  const name = current?.[0].project_name;
  const matchingProjects = useMemo(() => {
    const term = filter.trim().toLowerCase();
    return term
      ? projects.filter(([, items]) => items[0].project_name.toLowerCase().includes(term))
      : projects;
  }, [projects, filter]);
  function inspect(key: string, position?:number) {
    setMatch(position);
    if (!id) invoker.current = document.activeElement as HTMLElement;
    select(key);
  }
  function close() {
    select("");
    invoker.current?.focus();
  }
  function openProject(key: string, preserveFilter = false) {
    setProject(key);
    if (!preserveFilter) filterProjects("");
    go("projects");
  }
  useEffect(() => {
    const update = () => {
      setView(document.body.dataset.view);
      select("");
    };
    const show = () => {
      setOpen(true);
      dialog.current?.showModal();
    };
    const key = (e: KeyboardEvent) => {
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]")
      ) {
        e.preventDefault();
        show();
      }
      if (e.key === "Escape" && !document.querySelector("dialog[open]") && id) close();
    };
    const fromInspector = (event: Event) => openProject((event as CustomEvent<string>).detail);
    function historyRow(event: Event) {
      const target = event.target;
      if (!(target instanceof Element)) return;
      const row = target.closest<HTMLElement>("[data-session-id]");
      if (!row) return;
      const matches = rows.filter((s) => s.id.slice(s.source.length + 1) === row.dataset.sessionId);
      if (matches.length === 1) inspect(matches[0].id);
    }
    window.addEventListener("stats-project", fromInspector);
    document.addEventListener("click", historyRow);
    const button = document.getElementById("find-anything");
    button?.addEventListener("click", show);
    window.addEventListener("stats-view", update);
    document.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("stats-project", fromInspector);
      document.removeEventListener("click", historyRow);
      button?.removeEventListener("click", show);
      window.removeEventListener("stats-view", update);
      document.removeEventListener("keydown", key);
    };
  }, [id, rows]);
  if (!host) return null;
  const settings = () => document.querySelector<HTMLButtonElement>("[data-settings]")?.click();
  const actions: Command[] = [
    ["Insights · Overview · H", () => go("summary")],
    ["Agents · C", () => go("canvas")],
    ["Projects · P", () => go("projects")],
    ["Analytics · G", () => go("visual")],
    ["History · S", () => go("stats")],
    ["Settings", settings],
    [monitor === "on" ? "Hide monitor" : "Show monitor", () => toggle(monitor === "on" ? "off" : "on")],
  ];
  if (live) actions.push(["New agent", () => launch()]);
  const policy =
    view === "projects" &&
    name &&
    Array.from(document.querySelectorAll<HTMLElement>('[data-window="all"] [data-project-panel]')).find(
      (p) => p.querySelector("h3")?.textContent === name && p.querySelector("[data-policy-button]"),
    );
  const commits = document.querySelector<HTMLElement>(".recent-commits-panel");
  const status = (
    <span
      className={"ws-state ws-" + snapshot.mode}
      tabIndex={0}
      title={"Last session update · " + new Date(snapshot.generated_at).toLocaleString()}
    >
      {snapshot.mode}
    </span>
  );
  const monitorHost = document.getElementById("stats-monitor");
  const summary = useMemo(
    () => (view === "summary" ? dailySummary(rows, snapshot.generated_at) : ""),
    [view, rows, snapshot.generated_at],
  );
  const heading = (
    <div className="ws-head">
      <div className="ws-counts">
        {status}
        {!!work.length && <button onClick={() => go("canvas")}>{work.length} working</button>}
        {!!queue.length && (
          <button className="ws-waiting" onClick={() => inspect(queue[0].id)}>
            {queue.length} awaiting input
          </button>
        )}
      </div>
      {summary && <p>{summary}</p>}
      {live && (
        <button className="ws-primary" onClick={() => launch()}>
          ＋ New agent
        </button>
      )}
    </div>
  );
  function projectLinks(list: Projects) {
    return list.map(([key, items]) => (
      <button
        className="ws-row"
        key={key}
        aria-current={view === "projects" && key === project ? "true" : undefined}
        onClick={() => openProject(key, view === "projects")}
      >
        <span>
          <b>
            {pins.includes(key) ? "★ " : ""}
            {items[0].project_name}
          </b>
          <small>
            {items.length} sessions {items.some(running) && " · " + items.filter(running).length + " working"}
          </small>
        </span>
        <span>{cost(items)} ›</span>
      </button>
    ));
  }
  return createPortal(
    <div className="ws">
      {monitorHost &&
        createPortal(
          <button
            className="action-button"
            type="button"
            title={monitor === "on" ? "Hide monitor" : "Float monitor"}
            aria-label={monitor === "on" ? "Hide monitor" : "Float monitor"}
            aria-pressed={monitor === "on"}
            onClick={() => toggle(monitor === "on" ? "off" : "on")}
          >
            <svg
              width="17"
              height="17"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <rect x="2" y="4" width="20" height="16" rx="3" />
              <path d="M5 12h3l2-4 4 8 2-4h3" />
            </svg>
          </button>,
          monitorHost,
        )}
      {view === "visual" && !!rows.length && (
        <ActivityReport rows={rows} now={snapshot.generated_at} inspect={inspect} />
      )}
      {view === "summary" && (
        <section className="ws-panel ws-home">
          {heading}
          {snapshot.coverage_note && <small>{snapshot.coverage_note}</small>}
          {!rows.length && (
            <div className="ws-welcome">
              <h2>Track your first session</h2>
              <p>
                Start a task in Codex, Claude Code, OpenCode, Hermes or DeepSeek Harness.{" "}
                {live
                  ? "New activity will appear here automatically."
                  : "Reopen Agenting Desk to include the session in your report."}
              </p>
              <p>
                Already used an agent? <button data-check-sources>Check data sources</button>
              </p>
            </div>
          )}
          {!!queue.length && (
            <div className="ws-alert">
              <Rows rows={queue.slice(0, attentionLimit)} inspect={inspect} />
              {queue.length > attentionLimit && (
                <button onClick={() => expand(attentionLimit + 20)}>Review more</button>
              )}
              {attentionLimit > 2 && <button onClick={() => expand(2)}>Show less</button>}
            </div>
          )}
        </section>
      )}
      {view === "summary" &&
        !!rows.length &&
        createPortal(
          <div className="ws ws-panel ws-more">
            <div className="ws-columns">
              {!!work.length && (
                <div>
                  <h3>Active agents</h3>
                  <Rows rows={work.slice(0, 3)} inspect={inspect} />
                </div>
              )}
              <div>
                <h3>Recent &amp; pinned projects · all time</h3>
                {projectLinks(projects.slice(0, 3))}
              </div>
            </div>
            <Recommendations rows={rows} now={snapshot.generated_at} inspect={inspect} />
            <Digest rows={rows} now={snapshot.generated_at} inspect={inspect} />
          </div>,
          document.getElementById("stats-more")!,
        )}
      {view === "projects" && (
        <div className="ws-projects">
          <section className="ws-panel">
            <h2>
              Projects <small>{matchingProjects.length.toLocaleString()}</small>
            </h2>
            <input
              type="search"
              placeholder="Find a project"
              aria-label="Find a project"
              value={filter}
              onChange={(e) => {
                filterProjects(e.target.value);
                showProjects(50);
              }}
            />
            {projectLinks(matchingProjects.slice(0, projectLimit))}
            {matchingProjects.length > projectLimit && (
              <button onClick={() => showProjects(projectLimit + 50)}>Show more projects</button>
            )}
            {projects.length > 0 && !matchingProjects.length && <p>No matching projects.</p>}
            {!projects.length && <p>Check Settings → Data sources to find session logs.</p>}
          </section>
          <section key={project} className="ws-panel ws-project-detail">
            {current ? (
              <>
                <div className="ws-head">
                  <h2>{name}</h2>
                  <button
                    onClick={() =>
                      pin(
                        (pins.includes(project)
                          ? pins.filter((k) => k !== project)
                          : [project, ...pins]
                        ).join(","),
                      )
                    }
                  >
                    {pins.includes(project) ? "Unpin" : "Pin project"}
                  </button>
                  {live && <button onClick={() => launch(current[0].id)}>＋ New agent</button>}
                </div>
                <div className="ws-scope">{status} · All indexed history</div>
                <ProjectOverview rows={current} />
                <MonthlySpending rows={current} />
                <Digest rows={current} now={snapshot.generated_at} inspect={inspect} />
                {policy && (
                  <div>
                    <p>{policy.querySelector(".project-meta p")?.textContent}</p>
                    <button
                      onClick={() => policy.querySelector<HTMLButtonElement>("[data-policy-button]")?.click()}
                    >
                      Generate policy file
                    </button>
                  </div>
                )}
                {commits?.dataset.repo === project && (
                  <button
                    onClick={() => {
                      go("stats");
                      commits.scrollIntoView();
                    }}
                  >
                    Review recent commits
                  </button>
                )}
                {current.some((s) => running(s) || s.status.state === "waiting") && (
                  <>
                    <h3>Active agents</h3>
                    <Rows
                      rows={current.filter((s) => running(s) || s.status.state === "waiting")}
                      inspect={inspect}
                    />
                  </>
                )}
                <ProjectHistory rows={current} inspect={inspect} />
              </>
            ) : (
              <p>Choose a project to review agents, history and spending.</p>
            )}
          </section>
        </div>
      )}
      {monitor === "on" && (
        <FloatingMonitor
          mode={snapshot.mode}
          working={work.length}
          queue={queue}
          inspect={inspect}
          hide={() => toggle("off")}
        />
      )}
      {document.querySelector("[data-canvas-mount][data-live]") && <Inbox rows={rows} inspect={inspect}/>}
      <dialog
        ref={dialog}
        onClose={() => setOpen(false)}
        className="ws-search"
        aria-label="Search and commands"
      >
        {open && (
          <SearchResults
            rows={rows}
            projects={projects}
            actions={actions}
            openHit={inspect}
            inspect={inspect}
            openProject={openProject}
            close={() => dialog.current?.close()}
          />
        )}
      </dialog>
      {selected && (
        <div className="ws-drawer">
          <Inspector key={selected.id+":"+match} match={match}
            session={selected}
            snapshot={snapshot}
            treeCost={costs?.get(selected.id)}
            onInspect={inspect}
            onClose={close}
          />
        </div>
      )}
    </div>,
    host,
  );
}
