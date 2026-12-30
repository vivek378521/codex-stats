import type { TaskDraft } from "./QuickTask";
import { TaskBoard } from "./TaskBoard";
import { branch } from "./branches";
import { matchesSession, searchTerms } from "./search";
import { AgentRows, recent } from "./SessionRows";
import { Workspace, useSaved } from "./Workspace";
import { useComms, CommsPanel, RoomMenu } from "./Comms";
import { Terminals, requestLaunch } from "./Terminals";
import { attention, treeCosts } from "./tree";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  BackgroundVariant,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
  useViewport,
  type Edge,
  type NodeTypes,
} from "@xyflow/react";
import { Inspector } from "./Inspector";
import { boardWidth, buildGraph, projectHues, type CanvasFlowNode } from "./layout";
import { ProjectNode } from "./ProjectNode";
import { SessionNode } from "./SessionNode";
import { Toolbar } from "./Toolbar";
import type { CanvasBridge } from "./bridge";
import { loadPreferences, savePreferences, type Preferences } from "./store";
import { EMPTY_FILTERS, type CanvasSession, type CanvasSnapshot, type Filters } from "./types";

const nodeTypes = {
  project: ProjectNode,
  session: SessionNode,
} as NodeTypes;

const PAGE_SIZE = 500;
const DAY_MS = 86_400_000;

// Compute local calendar boundaries once per filter change, including weeks across DST.
function rangeBounds(range: string, reference: number): [number, number] | null {
  if (range === "all") return null;
  if (range === "week" || range === "month")
    return [reference - (range === "week" ? 7 : 30) * DAY_MS, Infinity];
  const start = new Date(reference);
  start.setHours(0, 0, 0, 0);
  if (range === "today") return [+start, Infinity];
  if (range !== "yesterday") start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
  if (range === "thisWeek") return [+start, reference + 1];
  const end = +start;
  start.setDate(start.getDate() - (range === "yesterday" ? 1 : 7));
  return [+start, end];
}

const timestamps = new WeakMap<CanvasSession, number>();
function inRange(session: CanvasSession, bounds: [number, number] | null) {
  if (!bounds) return true;
  let time = timestamps.get(session);
  if (time === undefined) {
    time = Date.parse(session.updated_at || session.created_at || "");
    timestamps.set(session, time);
  }
  return time >= bounds[0] && time < bounds[1];
}

type SurfaceProps = {bridge:CanvasBridge; snapshot:CanvasSnapshot; draft:React.RefObject<TaskDraft>};
function CanvasSurface({ bridge, snapshot, draft }: SurfaceProps) {
  const [storedMode, setMode] = useSaved("stats.mode", document.querySelector("[data-canvas-mount][data-live]") ? "Home" : "Canvas");
  const live = Boolean(document.querySelector("[data-canvas-mount][data-live]"));
  const views = live ? ["Home", "Board", "List", "Canvas"] : ["Board", "List", "Canvas"];
  const mode = views.includes(storedMode) ? storedMode : "Canvas";
  const workspace = live && (mode === "Board" || mode === "Home");
  const comms = useComms(live);
  const { rooms } = comms;
  const overlap = rooms.find(r => r.overlaps.length > 0);
  useEffect(() => {
    const receive = (e: Event) => comms.show((e as CustomEvent<string>).detail);
    window.addEventListener("open-comms", receive);
    return () => window.removeEventListener("open-comms", receive);
  }, []);
  const [cards, setCards] = useState<CanvasSnapshot["sessions"]>([]);
  const sessions = useMemo(() => {
    if (!cards.length) return snapshot.sessions;
    const history = new Map(snapshot.sessions.map((s) => [s.id, s]));
    const live = cards.map((card) => {
      const recorded = history.get(card.id);
      if (!recorded) return card;
      history.delete(card.id);
      return {
        ...recorded,
        terminalId: card.terminalId,
        terminalCursor: card.terminalCursor,
        openTerminal: card.openTerminal,
        status: card.status.state === "waiting" ||
          (card.status.state === "working" && card.status.reason === "terminal_working" &&
            ["unknown", "done", "failed"].includes(recorded.status.state))
          ? card.status : recorded.status,
      };
    });
    return [...live, ...history.values()];
  }, [cards, snapshot.sessions]);
  useEffect(()=>{
    window.dispatchEvent(new CustomEvent("desk-rows",{detail:sessions}));
    return ()=>{window.dispatchEvent(new CustomEvent("desk-rows",{detail:undefined}));};
  },[sessions]);
  const [filters, setFilters] = useState<Filters>(() => ({
    ...EMPTY_FILTERS,
    ...bridge.preferences?.filters,
  }));
  const [preferences, setPreferences] = useState<Preferences>(() => bridge.preferences ?? loadPreferences());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [queueOpen, setQueueOpen] = useState(false);
  const [minimap, setMinimap] = useState(preferences.minimap ?? true);
  const [plainAvatar, setPlainAvatar] = useState(preferences.plainAvatar ?? false);
  const [quiet, setQuiet] = useState(false);
  const [following, setFollowing] = useState(false);
  const [isolated, isolate] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [expanded, expand] = useState(new Map<string, boolean>());
  const [panelWidth, resizePanel] = useState(360);
  const [fullscreen, setFullscreen] = useState(false);
  const [undoStack, setUndoStack] = useState<Preferences[]>([]);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const lastInvokerRef = useRef<HTMLElement | null>(null);
  const flowRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const columns = Math.max(1, Math.min(6, Math.floor(width / 345)));
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(flowRef.current!);
    return () => observer.disconnect();
  }, []);
  const { zoom } = useViewport();
  const flow = useReactFlow<CanvasFlowNode, Edge>();
  const [nodes, setNodes, onNodesChange] = useNodesState<CanvasFlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);

  useEffect(() => {
    bridge.preferences = { ...preferences, minimap, plainAvatar };
    savePreferences(bridge.preferences);
  }, [preferences, bridge, minimap, plainAvatar]);

  const referenceTime = useMemo(() => {
    const parsed = Date.parse(snapshot.generated_at);
    return Number.isFinite(parsed) ? parsed : Date.now();
  }, [snapshot.generated_at]);
  const bounds = useMemo(() => rangeBounds(filters.range, referenceTime), [filters.range, referenceTime]);
  const terms = useMemo(() => searchTerms(filters.search), [filters.search]);
  const focusIds = useMemo(() => isolated && sessions.some(s => s.id === isolated)
    ? branch(sessions, isolated) : null, [isolated, sessions]);
  const filtered = useMemo(
    () =>
      sessions.filter(
        (session) =>
          focusIds ? focusIds.has(session.id) :
          (filters.source === "all" || session.source === filters.source) &&
          (filters.project === "all" || session.project_key === filters.project) &&
          (filters.status === "all" || session.status.state === filters.status) &&
          inRange(session, bounds) &&
          matchesSession(session, terms),
      ),
    [sessions, filters, bounds, terms, focusIds],
  );

  // Search and attention span the whole history. Bound graph, minimap and
  // native option counts even when All Time contains tens of thousands of rows.
  const [page, setPage] = useState(0);
  const currentPage = Math.min(page, Math.max(0, Math.ceil(filtered.length / PAGE_SIZE) - 1));
  const beforeInspector = useRef<ReturnType<typeof flow.getViewport> | null>(null);
  const focusBranch = useCallback((id: string | null) => {
    beforeInspector.current = null;
    setPage(0);
    setHover(null);
    setSelectedId(null);
    isolate(id);
  }, []);
  const costs = useMemo(() => treeCosts(sessions), [sessions]);
  const visible = useMemo(
    () =>
      filtered
        .slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE)
        .map((s) => ({ ...s, treeCost: costs.get(s.id) })),
    [filtered, currentPage, costs],
  );
  // Group the full filtered history before per-project row virtualization.
  const listRows = useMemo(() => mode === "List" ? [...filtered].sort(recent) : [], [mode, filtered]);
  const inspectDetails = useCallback((id: string) => {
    if (!lastInvokerRef.current) lastInvokerRef.current = document.activeElement as HTMLElement | null;
    if (!beforeInspector.current && flow.viewportInitialized) beforeInspector.current = flow.getViewport();
    setSelectedId(id);
    setQueueOpen(false);
  }, [flow]);
  const inspect = useCallback(
    (id: string) => {
      const terminal = cards.find((card) => card.id === id);
      if (terminal?.openTerminal) {
        setQueueOpen(false);
        setSelectedId(null);
        terminal.openTerminal();
        return;
      }
      inspectDetails(id);
    },
    [cards, inspectDetails],
  );

  const toggleProject = useCallback((key: string) => {
    setPreferences((previous) => ({
      ...previous,
      collapsed: previous.collapsed.includes(key)
        ? previous.collapsed.filter((item) => item !== key)
        : [...previous.collapsed, key],
    }));
  }, []);

  const detailZoom = zoom < 0.5 ? 0.4 : 1;
  const graphPreferences = useMemo(
    () => ({
      positions: preferences.positions,
      collapsed: preferences.collapsed,
    }),
    [preferences.positions, preferences.collapsed],
  );
  const hues = useMemo(() => projectHues(sessions), [sessions]);
  const showEmpty = !filtered.length && (mode !== "Canvas" || !rooms.some((r) => !r.members.length));
  const fitProject = useCallback((key: string) => {
    const frame = flow.getNode("project:" + key);
    if (frame) void flow.fitBounds({...frame.position, width:Number(frame.style?.width),
      height:Number(frame.style?.height)}, {padding:0.12});
  }, [flow]);
  const toggleBranch = useCallback((id: string, open: boolean) => {
    expand(old => new Map(old).set(id, open));
  }, []);
  const graphSelection = visible.some((item) => item.id === selectedId) ? selectedId : null;
  useLayoutEffect(() => {
    if (mode !== "Canvas") return;
    const graph = buildGraph(visible, graphPreferences, {
      rooms: isolated ? rooms.filter(r => r.members.length) : rooms,
      expanded, isolated, onFold:toggleBranch, onFocus:focusBranch, onFitProject:fitProject,
      zoom: detailZoom,
      hues,
      columns,
      selectedId: graphSelection,
      plainAvatar,
      onInspect: inspectDetails,
      onToggleProject: toggleProject,
    });
    setNodes((current) => {
      const dragging = new Map(current.filter((n) => n.dragging).map((n) => [n.id, n]));
      return graph.nodes.map((n) => dragging.get(n.id) ?? n);
    });
    setEdges(graph.edges);
  }, [
    mode,
    rooms, expanded, isolated, toggleBranch, focusBranch, fitProject,
    visible,
    hues,
    graphPreferences,
    detailZoom,
    columns,
    graphSelection,
    plainAvatar,
    inspectDetails,
    toggleProject,
    setNodes,
    setEdges,
  ]);

  const highlight = hover && visible.some(s => s.id === hover) ? hover : graphSelection;
  const related = useMemo(() => highlight ? branch(visible,highlight,true) : null,[visible,highlight]);
  const paintedNodes = useMemo(() => related ? nodes.map(n =>
    n.type === "session" && !related.has(n.data.session.id) ? {...n,className:"canvas-session is-dimmed"} : n
  ) : nodes,[related,nodes]);
  const paintedEdges = useMemo(() => related ? edges.map(edge => ({...edge,
    className: related.has(edge.target.slice("session:".length)) ? "canvas-edge highlighted" : "canvas-edge muted"
  })) : edges,[related,edges]);

  // Start at a readable scale even if the history spans hundreds of screens.
  // Restore the user's viewport once. Reframe after explicit filters or a resize.
  const initialViewport = useRef(preferences.viewport);
  const [layoutVersion, setLayoutVersion] = useState(0);
  useEffect(() => {
    if (mode !== "Canvas" || !width || !flow.viewportInitialized) return;
    const frame = requestAnimationFrame(() => {
      const saved = initialViewport.current;
      initialViewport.current = null;
      if (saved && columns > 1) {
        void flow.setViewport(saved);
        return;
      }
      if (graphSelection) return;
      if (beforeInspector.current) {
        void flow.setViewport(beforeInspector.current);
        beforeInspector.current = null;
        return;
      }
      if (isolated) {
        void flow.fitView({padding:0.16,maxZoom:1});
        return;
      }
      const projects = flow.getNodes().filter((n) => n.type === "project");
      const span = Math.min(
        boardWidth(columns),
        Math.max(boardWidth(1), ...projects.map((p) => p.position.x + Number(p.style?.width))),
      );
      const scale = Math.min(1, (width - 18) / span);
      void flow.setViewport({ x: (width - span * scale) / 2, y: 30, zoom: scale });
    });
    return () => cancelAnimationFrame(frame);
  }, [mode, width, columns, filters, currentPage, layoutVersion, flow, isolated, graphSelection]);

  // Pan only as far as necessary. Incoming usage updates never reset the zoom.
  const activeId = useMemo(() => {
    if (!following) return null;
    const active = visible.filter(s => ["working","waiting","repeating"].includes(s.status.state));
    return active.find(s => s.id === snapshot.latest)?.id ?? active[0]?.id;
  }, [following, snapshot.latest, visible]);
  const target = graphSelection || activeId;
  useEffect(() => {
    if (!target || mode !== "Canvas" || !width) return;
    const frame = requestAnimationFrame(() => {
      const pane = flowRef.current;
      const node = flow.getNode("session:"+target);
      if (!pane || !node) return;
      const {x,y,zoom} = flow.getViewport();
      const box = flow.getNodesBounds([node]);
      const shift = (start:number, size:number, end:number) =>
        start < 16 ? 16-start : Math.min(0,end-16-start-size);
      const dx = shift(x + box.x*zoom,box.width*zoom,pane.clientWidth);
      const dy = shift(y + box.y*zoom,box.height*zoom,pane.clientHeight-56);
      if (dx || dy) void flow.setViewport({x:x+dx,y:y+dy,zoom});
    });
    return () => cancelAnimationFrame(frame);
  }, [flow, target, mode, width, quiet, columns]);

  useEffect(() => {
    const onFullscreenChange = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", onFullscreenChange);
  }, []);

  const closeInspector = useCallback(() => {
    setSelectedId(null);
    setQueueOpen(false);
    const invoker = lastInvokerRef.current;
    if (invoker && document.contains(invoker)) invoker.focus();
    lastInvokerRef.current = null;
  }, []);

  useEffect(() => {
    if (!bridge.active) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (document.querySelector("dialog[open]") || event.defaultPrevented) return;
      if (mode === "Canvas" && event.key.toLowerCase() === "f" && !event.repeat &&
          !event.metaKey && !event.ctrlKey && !event.altKey &&
          !(event.target as HTMLElement)?.closest?.("input, textarea, select, [contenteditable], .agent-window")) {
        event.preventDefault();
        setQuiet(value => !value);
        return;
      }
      if (event.key !== "Escape") return;
      if (comms.panel !== null) {
        event.preventDefault();
        comms.open(null);
        return;
      }
      if (selectedId || queueOpen) {
        event.preventDefault();
        closeInspector();
        return;
      }
      if (isolated) { focusBranch(null); return; }
      if (quiet) { setQuiet(false); return; }
      if (document.fullscreenElement) {
        event.preventDefault();
        void document.exitFullscreen();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [bridge.active, selectedId, queueOpen, closeInspector, comms.panel, comms.open, quiet, isolated, mode, focusBranch]);

  const waiting = useMemo(
    () =>
      filtered
        .filter((session) => attention(session))
        .sort(
          (a, b) =>
            Number(b.status.state === "waiting") - Number(a.status.state === "waiting") ||
            (a.status.at || "").localeCompare(b.status.at || ""),
        ),
    [filtered],
  );
  const hiddenWaiting = useMemo(
    () => sessions.filter((session) => attention(session)).length - waiting.length,
    [sessions, waiting.length],
  );

  const projects = useMemo(
    () =>
      Array.from(new Map(sessions.map((s) => [s.project_key, s.project_name]))).sort((a, b) =>
        a[1].localeCompare(b[1]),
      ),
    [sessions],
  );
  const sources = useMemo(
    () => Array.from(new Map(sessions.map((s) => [s.source, s.source_label]))).sort(),
    [sessions],
  );
  const selected = sessions.find((session) => session.id === selectedId) ?? null;

  const onFilters = useCallback((next: Filters) => {
    isolate(null);
    beforeInspector.current = null;
    setSelectedId(null);
    setQueueOpen(false);
    setPage(0);
    setFilters(next);
    setPreferences((previous) => ({
      ...previous,
      filters: {
        source: next.source,
        project: next.project,
        status: next.status,
        range: next.range,
      },
    }));
  }, []);

  const onAutoLayout = () => {
    setLayoutVersion((value) => value + 1);
    setUndoStack((previous) => [...previous.slice(-9), preferences]);
    setPreferences((previous) => ({ ...previous, positions: {}, pinned: [] }));
  };

  const onUndoLayout = () => {
    const saved = undoStack[undoStack.length - 1];
    if (!saved) return;
    setPreferences((previous) => ({ ...previous, positions: saved.positions, pinned: saved.pinned }));
    if (saved.viewport) void flow.setViewport(saved.viewport);
    setUndoStack((previous) => previous.slice(0, -1));
  };

  const sessionOptions = useMemo(() => visible.map((s) => ({ id: s.id, label: s.title })), [visible]);

  return (
    <div className="canvas-shell" data-mode={mode} ref={containerRef}
      data-quiet={quiet && mode==="Canvas"} data-inspecting={!!selected}
      style={{"--side-width":panelWidth+"px"} as React.CSSProperties}>
      <div className="desk-nav">
        <div className="agent-modes" role="group" aria-label="Agent views">
          {views.map((m) => (
            <button key={m} aria-pressed={mode === m} onClick={() => {focusBranch(null);setQuiet(false);setMode(m);}}>
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
                <path d={m === "Home" ? "M3 10L12 3L21 10V21H15V14H9V21H3Z" : m === "List" ? "M3 5h3m3 0h12M3 12h3m3 0h12M3 19h3m3 0h12" : m === "Board" ? "M3 4h7v16H3zM14 4h7v11h-7z" : "M3 4h7v6H3zM14 14h7v6h-7zM6 10v7h8"}/>
              </svg>{m}
            </button>
          ))}
          {live && (
            <button onClick={() => comms.show()} aria-pressed={comms.panel !== null}>
              Comms {rooms.reduce((n, r) => n + comms.unread(r), 0) || ""}
              {comms.error ? " !" : ""}
            </button>
          )}
        </div>
        {live && (
          <Terminals rooms={rooms} sessions={snapshot.sessions} onCards={setCards} />
        )}
      </div>
      {live && <RoomMenu comms={comms}/>}
      {live && comms.panel !== null && (
        <CommsPanel key={comms.panel + ":" + comms.member} comms={comms} sessions={sessions} />
      )}
        {overlap && <button className="shared-warning" onClick={() => comms.show(overlap.id)}>
          Shared files · {overlap.name} ↗
        </button>}
      {workspace ? <TaskBoard draft={draft} home={mode==="Home"} comms={comms} sessions={sessions} inspect={inspectDetails} connection={snapshot.mode}/> : <Toolbar
        rows={filtered}
        sessions={sessions}
        page={currentPage}
        pageSize={mode === "List" ? Math.max(1, filtered.length) : PAGE_SIZE}
        matches={filtered.length}
        onPage={(value) => {
          setSelectedId(null);
          setPage(value);
        }}
        filters={filters}
        onFilters={onFilters}
        snapshot={snapshot}
        projects={projects}
        sources={sources}
        waiting={waiting.length}
        hiddenWaiting={hiddenWaiting}
        onAttention={() => {
          if (waiting.length === 1) inspect(waiting[0].id);
          else if (waiting.length > 1) setQueueOpen((value) => !value);
        }}
        onRevealWaiting={() => onFilters({ ...EMPTY_FILTERS, range: "all", status: "all" })}
        zoom={zoom}
        onZoomIn={() => void flow.zoomIn()}
        onZoomOut={() => void flow.zoomOut()}
        onFit={() => void flow.fitView({ padding: 0.2 })}
        quiet={quiet}
        toggleQuiet={() => setQuiet(!quiet)}
        following={following}
        toggleFollow={() => setFollowing(!following)}
        isolated={!!isolated}
        showAll={() => focusBranch(null)}
        reset={() => {
          setFollowing(false);
          expand(new Map());
          onFilters(EMPTY_FILTERS);
          onAutoLayout();
          setPreferences(prev => ({...prev,collapsed:[],viewport:null}));
        }}
        onAutoLayout={onAutoLayout}
        onUndoLayout={onUndoLayout}
        canUndo={undoStack.length > 0}
        minimap={minimap}
        onMinimap={() => setMinimap((value) => !value)}
        plainAvatar={plainAvatar}
        onPlainAvatar={() => setPlainAvatar((value) => !value)}
        fullscreen={fullscreen}
        onFullscreen={() => {
          if (document.fullscreenElement) void document.exitFullscreen();
          else void containerRef.current?.requestFullscreen();
        }}
        sessionOptions={sessionOptions}
        onSelectSession={inspect}
      />}
      {queueOpen && waiting.length > 1 && (
        <div className="canvas-attention-queue" role="list" aria-label="Needs attention">
          {waiting.map((session) => (
            <button key={session.id} type="button" role="listitem" onClick={() => inspect(session.id)}>
              <strong>{attention(session)}</strong> · {session.title} · {session.project_name}
            </button>
          ))}
        </div>
      )}
      {!workspace && mode !== "Canvas" && !showEmpty && <AgentRows rows={mode === "List" ? listRows : visible} board={mode === "Board"} inspect={inspect} />}
      <div className="canvas-flow" hidden={workspace || (mode !== "Canvas" && !showEmpty)} ref={flowRef}>
        {mode === "Canvas" && <ReactFlow<CanvasFlowNode, Edge>
          nodes={paintedNodes}
          edges={paintedEdges}
          onNodeMouseEnter={(_,node) => setHover(node.type === "session" ? node.data.session.id : null)}
          onNodeMouseLeave={() => setHover(null)}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onNodeClick={(_, node) => {
            if (node.type === "session") inspect(node.data.session.id);
          }}
          onNodeContextMenu={(e, node) => {
            if (live && node.type === "session") {
              e.preventDefault();
              comms.show("", node.data.session.id);
            }
          }}
          onNodeDragStop={(e, node) => {
            if (node.type === "session" && live && rooms.length) {
              const pointer = "changedTouches" in e ? e.changedTouches[0] : e;
              const point = flow.screenToFlowPosition({ x: pointer.clientX, y: pointer.clientY });
              const target = flow
                .getNodes()
                .find(
                  (n) =>
                    n.type === "project" &&
                    n.data.room &&
                    point.x >= n.position.x &&
                    point.y >= n.position.y &&
                    point.x <= n.position.x + Number(n.style?.width) &&
                    point.y <= n.position.y + Number(n.style?.height),
                );
              const room = target?.type === "project" ? target.data.room?.id : "";
              const old = rooms.find((r) => r.members.some((m) => m.session === node.data.session.id));
              if (room || old) {
                if (room !== old?.id)
                  void comms.update("move", {
                    member:
                      old?.members.find((m) => m.session === node.data.session.id)?.id ??
                      node.data.session.id,
                    room,
                  });
                setPreferences((previous) => ({ ...previous, positions: { ...previous.positions } }));
                return;
              }
            }
            if (!node.id.startsWith("session:") && !node.id.startsWith("project:room:")) return;
            if (columns === 1 && node.type === "session") {
              setPreferences((previous) => ({ ...previous, positions: { ...previous.positions } }));
              return;
            }
            setPreferences((previous) => ({
              ...previous,
              positions: { ...previous.positions, [node.id]: node.position },
              pinned: Array.from(new Set([...previous.pinned, node.id])),
            }));
          }}
          onMoveEnd={(_, viewport) => {
            setPreferences((previous) => ({ ...previous, viewport }));
          }}
          onPaneClick={() => {
            if (selectedId || queueOpen) closeInspector();
          }}
          deleteKeyCode={null}
          nodesConnectable={false}
          minZoom={0.2}
          maxZoom={2}
          proOptions={{ hideAttribution: true }}
          onlyRenderVisibleElements={visible.length > 50}
          nodesFocusable
          edgesFocusable={false}
        >
          <Background variant={BackgroundVariant.Dots} gap={24} size={1} color="var(--canvas-grid-dot)" />
          {!quiet && !selected && !following && minimap && width >= 680 && (
            <MiniMap
              pannable
              zoomable
              className="canvas-minimap"
              nodeColor={(node) =>
                node.type === "project" ? "var(--bg-deep)" : `hsl(${node.data.hue} 66% 60%)`
              }
              maskColor="var(--canvas-map-mask)"
            />
          )}
        </ReactFlow>}
        {showEmpty && (
          <div className="canvas-empty">
            {sessions.length ? (
              <>
                <strong>No sessions match these filters</strong>
                <span>{sessions.length.toLocaleString()} indexed across all projects and dates</span>
                <button onClick={() => onFilters({ ...EMPTY_FILTERS, range: "all" })}>
                  Show all sessions
                </button>
              </>
            ) : (
              <>
                <strong>Start your first session</strong>
                <span>Run a task in your coding agent. {live ? "Its card will appear here as soon as the agent records activity." : "Then reopen Agenting Desk to refresh this snapshot."}</span>
                {live && <button onClick={() => requestLaunch()}>Launch your first agent</button>}
                <button data-check-sources>Check data sources</button>
              </>
            )}
          </div>
        )}
      </div>
      {selected ? (
        <>
        <div role="separator" aria-label="Resize inspector" aria-orientation="vertical"
          aria-valuemin={320} aria-valuemax={600} aria-valuenow={panelWidth} tabIndex={0}
          className="resize-inspector"
          onPointerDown={e => e.currentTarget.setPointerCapture(e.pointerId)}
          onPointerMove={e => {
            if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
            const right = containerRef.current!.getBoundingClientRect().right;
            resizePanel(Math.min(600,Math.max(320,right-e.clientX)));
          }}
          onKeyDown={e => {
            if (!["ArrowLeft","ArrowRight"].includes(e.key)) return;
            e.preventDefault();
            resizePanel(Math.min(600,Math.max(320,panelWidth+(e.key==="ArrowLeft"?24:-24))));
          }}/>
        <Inspector
          treeCost={costs.get(selected.id)}
          session={selected}
          snapshot={snapshot}
          onClose={closeInspector}
          onInspect={inspect}
        />
        </>
      ) : (
        <p className="canvas-status" role="status" hidden={mode !== "Canvas" || showEmpty}>
          {sessions.length === 0
            ? "No sessions were indexed for this snapshot."
            : `${filtered.length} of ${sessions.length} sessions · ${new Date(
                snapshot.generated_at,
              ).toLocaleString()}`}
        </p>
      )}
    </div>
  );
}

export function CanvasApp({ bridge }: { bridge: CanvasBridge }) {
  const [active, setActive] = useState(bridge.active);
  const draft = useRef<TaskDraft>({brief:""});

  useEffect(() => {
    bridge.setActive = setActive;
    return () => {
      bridge.setActive = null;
    };
  }, [bridge]);

  const [raw, setSnapshot] = useState(bridge.snapshot);
  const [aliases, setAliases] = useSaved("stats.names", "{}");
  const snapshot = useMemo(() => {
    let names: Record<string, string>;
    try {
      names = JSON.parse(aliases);
    } catch {
      return raw;
    }
    if (!names || !Object.keys(names).length) return raw;
    return {
      ...raw,
      sessions: raw.sessions.map((s) => (typeof names[s.id] === "string" ? { ...s, title: names[s.id] } : s)),
    };
  }, [raw, aliases]);
  useEffect(() => {
    function rename(event: Event) {
      const { id, title } = (event as CustomEvent<{ id: string; title: string }>).detail;
      let names: Record<string, string> = {};
      try {
        names = { ...JSON.parse(aliases) };
      } catch {
        /* discard invalid data */
      }
      if (title) names[id] = title;
      else delete names[id];
      setAliases(JSON.stringify(names));
    }
    window.addEventListener("stats-rename", rename);
    return () => window.removeEventListener("stats-rename", rename);
  }, [aliases]);
  useEffect(() => {
    bridge.setSnapshot = setSnapshot;
    setSnapshot(bridge.snapshot);
    return () => {
      bridge.setSnapshot = null;
    };
  }, [bridge]);

  return (
    <>
      <Workspace snapshot={snapshot} />
      {active && <Graph bridge={bridge} snapshot={snapshot} draft={draft} />}
    </>
  );
}

function Graph(props:SurfaceProps) {
  return (
    <ReactFlowProvider>
      <CanvasSurface {...props} />
    </ReactFlowProvider>
  );
}

export type { CanvasSnapshot };
