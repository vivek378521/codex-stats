import { Workspace, AgentRows, useSaved } from "./Workspace";
import { useComms, CommsPanel, RoomMenu } from "./Comms";
import { Terminals } from "./Terminals";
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

function inRange(session: CanvasSession, range: string, reference: number): boolean {
  if (range === "all") return true;
  const raw = session.updated_at || session.created_at;
  if (!raw) return false;
  const parsed = Date.parse(raw);
  if (!Number.isFinite(parsed)) return false;
  const now = new Date(reference);
  if (["yesterday", "thisWeek", "lastWeek"].includes(range)) {
    const start = new Date(now);
    start.setHours(0, 0, 0, 0);
    const yesterday = range === "yesterday";
    if (!yesterday) start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
    if (range === "thisWeek") return parsed >= +start && parsed <= reference;
    const end = +start;
    start.setDate(start.getDate() - (yesterday ? 1 : 7));
    return parsed >= +start && parsed < end;
  }
  if (range === "today") {
    const start = new Date(now);
    start.setHours(0, 0, 0, 0);
    return parsed >= start.getTime();
  }
  const days = range === "week" ? 7 : 30;
  return parsed >= now.getTime() - days * DAY_MS;
}

function matchesSearch(session: CanvasSession, search: string): boolean {
  if (!search.trim()) return true;
  const needle = search.trim().toLowerCase();
  return [session.title, session.agent_name, session.model, session.project_name, session.latest_action]
    .filter(Boolean)
    .some((value) => (value as string).toLowerCase().includes(needle));
}

function CanvasSurface({ bridge, snapshot }: { bridge: CanvasBridge; snapshot: CanvasSnapshot }) {
  const [mode, setMode] = useSaved("stats.mode", "Canvas");
  const live = snapshot.mode !== "snapshot";
  const comms = useComms(live);
  const { rooms } = comms;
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
        openTerminal: card.openTerminal,
        status: card.status.state === "waiting" ? card.status : recorded.status,
      };
    });
    return [...live, ...history.values()];
  }, [cards, snapshot.sessions]);
  const [filters, setFilters] = useState<Filters>(() => ({
    ...EMPTY_FILTERS,
    ...bridge.preferences?.filters,
  }));
  const [preferences, setPreferences] = useState<Preferences>(() => bridge.preferences ?? loadPreferences());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [queueOpen, setQueueOpen] = useState(false);
  const [minimap, setMinimap] = useState(preferences.minimap ?? true);
  const [plainAvatar, setPlainAvatar] = useState(preferences.plainAvatar ?? false);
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
  const filtered = useMemo(
    () =>
      sessions.filter(
        (session) =>
          (filters.source === "all" || session.source === filters.source) &&
          (filters.project === "all" || session.project_key === filters.project) &&
          (filters.status === "all" || session.status.state === filters.status) &&
          inRange(session, filters.range, referenceTime) &&
          matchesSearch(session, filters.search),
      ),
    [sessions, filters, referenceTime],
  );

  // Search and attention span the whole history. Bound graph, minimap and
  // native option counts even when All Time contains tens of thousands of rows.
  const [page, setPage] = useState(0);
  const currentPage = Math.min(page, Math.max(0, Math.ceil(filtered.length / PAGE_SIZE) - 1));
  const costs = useMemo(() => treeCosts(sessions), [sessions]);
  const visible = useMemo(
    () =>
      filtered
        .slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE)
        .map((s) => ({ ...s, treeCost: costs.get(s.id) })),
    [filtered, currentPage, costs],
  );
  const inspectDetails = useCallback((id: string) => {
    if (!lastInvokerRef.current) lastInvokerRef.current = document.activeElement as HTMLElement | null;
    setSelectedId(id);
    setQueueOpen(false);
  }, []);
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
  const graphSelection = visible.some((item) => item.id === selectedId) ? selectedId : null;
  useLayoutEffect(() => {
    const graph = buildGraph(visible, graphPreferences, {
      rooms,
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
    rooms,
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

  // Start at a readable scale even if the history spans hundreds of screens.
  // Restore the user's viewport once. Reframe after explicit filters or a resize.
  const initialViewport = useRef(preferences.viewport);
  const [layoutVersion, setLayoutVersion] = useState(0);
  useEffect(() => {
    if (!width || !flow.viewportInitialized) return;
    const frame = requestAnimationFrame(() => {
      const saved = initialViewport.current;
      initialViewport.current = null;
      if (saved) {
        void flow.setViewport(saved);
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
  }, [width, columns, filters, currentPage, layoutVersion, flow]);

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
      if (document.fullscreenElement) {
        event.preventDefault();
        void document.exitFullscreen();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [bridge.active, selectedId, queueOpen, closeInspector, comms.panel, comms.open]);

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
    <div className="canvas-shell" ref={containerRef}>
      {snapshot.mode !== "snapshot" && (
        <Terminals rooms={rooms} sessions={snapshot.sessions} onCards={setCards} />
      )}
      {live && <RoomMenu comms={comms}/>}
      {live && comms.panel !== null && (
        <CommsPanel key={comms.panel + ":" + comms.member} comms={comms} sessions={sessions} />
      )}
      <div className="agent-modes">
        {["List", "Board", "Canvas"].map((m) => (
          <button key={m} aria-pressed={mode === m} onClick={() => setMode(m)}>
            {m}
          </button>
        ))}
        {live && (
          <button onClick={() => comms.show()} aria-pressed={comms.panel !== null}>
            Comms {rooms.reduce((n, r) => n + comms.unread(r), 0) || ""}
            {comms.error ? " !" : ""}
          </button>
        )}
      </div>
      <Toolbar
        page={currentPage}
        pageSize={PAGE_SIZE}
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
      />
      {queueOpen && waiting.length > 1 && (
        <div className="canvas-attention-queue" role="list" aria-label="Needs attention">
          {waiting.map((session) => (
            <button key={session.id} type="button" role="listitem" onClick={() => inspect(session.id)}>
              <strong>{attention(session)}</strong> · {session.title} · {session.project_name}
            </button>
          ))}
        </div>
      )}
      {mode !== "Canvas" && <AgentRows rows={visible} board={mode === "Board"} inspect={inspect} />}
      <div className="canvas-flow" hidden={mode !== "Canvas"} ref={flowRef}>
        <ReactFlow<CanvasFlowNode, Edge>
          nodes={nodes}
          edges={edges}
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
          {minimap && width >= 680 && (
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
        </ReactFlow>
        {!filtered.length && !rooms.some((r) => !r.members.length) && (
          <div className="canvas-empty">
            {sessions.length ? (
              <>
                <strong>No sessions match these filters</strong>
                <button onClick={() => onFilters({ ...EMPTY_FILTERS, range: "all" })}>
                  Show all sessions
                </button>
              </>
            ) : (
              <strong>No sessions found. Check Settings → Data sources.</strong>
            )}
          </div>
        )}
      </div>
      {selected ? (
        <Inspector
          treeCost={costs.get(selected.id)}
          session={selected}
          snapshot={snapshot}
          onClose={closeInspector}
          onInspect={inspect}
        />
      ) : (
        <p className="canvas-status" role="status">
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
      {active && <Graph bridge={bridge} snapshot={snapshot} />}
    </>
  );
}

function Graph({ bridge, snapshot }: { bridge: CanvasBridge; snapshot: CanvasSnapshot }) {
  return (
    <ReactFlowProvider>
      <CanvasSurface bridge={bridge} snapshot={snapshot} />
    </ReactFlowProvider>
  );
}

export type { CanvasSnapshot };
