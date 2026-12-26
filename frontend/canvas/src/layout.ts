import { foldBranches, type Fold } from "./branches";
import { MarkerType, type Edge, type Node } from "@xyflow/react";
import type { Preferences } from "./store";
import type { CanvasSession } from "./types";

export interface ProjectNodeData extends Record<string, unknown> {
  room?: import("./Comms").Room;
  label: string;
  hue: number;
  key: string;
  working: number;
  repeating: number;
  waiting: number;
  done: number;
  total: number;
  collapsed: boolean;
  fit: () => void;
  onToggle: (key: string) => void;
}

export interface SessionNodeData extends Record<string, unknown> {
  fold?: Fold;
  toggle: () => void;
  focus: () => void;
  focused: boolean;
  session: CanvasSession;
  hue: number;
  zoom: number;
  vertical: boolean;
  selected: boolean;
  plainAvatar: boolean;
  onInspect: (id: string) => void;
}

export type ProjectFlowNode = Node<ProjectNodeData, "project">;
export type SessionFlowNode = Node<SessionNodeData, "session">;
export type CanvasFlowNode = ProjectFlowNode | SessionFlowNode;

const COLUMN = 376;
const ROW = 232;
const HEADER = 86;
const GAP = 64;
const PAD = 24;
const CARD_WIDTH = 310;
const CARD_HEIGHT = 190;
const HUES = [173, 252, 204, 334, 272, 24, 149, 222, 307, 245];

// Pick colors from workspace IDs before filtering, so a status change or a
// hidden project cannot recolor the remaining cards.
export function projectHues(sessions: CanvasSession[]) {
  const colors = new Map<string, number>();
  const used = new Set<number>();
  for (const { project_key: key } of sessions) {
    if (colors.has(key)) continue;
    if (used.size === HUES.length) used.clear();
    let index = (parseInt(key.slice(0, 6), 16) || 0) % HUES.length;
    while (used.has(index)) index = (index + 1) % HUES.length;
    used.add(index);
    colors.set(key, HUES[index]);
  }
  return colors;
}

export function boardWidth(columns: number) {
  return columns * (CARD_WIDTH + 2 * PAD) + (columns - 1) * GAP;
}

// Give each tree a local grid and arrange independent trees side by side.
// A parent sits between its first and last child, even for deep delegations.
function slots(group: CanvasSession[], columns: number) {
  // Stack related cards on narrow screens so a child never starts off screen.
  if (columns === 1) return group.map((_, row) => ({col:0,row}));
  const ids = new Set(group.map((s) => s.id));
  const children = new Map<string, string[]>();
  const roots: string[] = [];
  for (const { id, parent_id } of group) {
    if (parent_id && ids.has(parent_id)) {
      const list = children.get(parent_id) ?? [];
      list.push(id);
      children.set(parent_id, list);
    } else {
      roots.push(id);
    }
  }
  const placed = new Map<string, { col: number; row: number }>();
  let row = 0,
    col = 0,
    rowHeight = 0;
  for (const root of roots) {
    const tree = new Map<string, { col: number; row: number }>();
    let width = 1,
      leaves = 0;
    const stack = [{ id: root, depth: 0, returning: false }];
    while (stack.length) {
      const node = stack.pop()!;
      const branch = children.get(node.id);
      if (!branch) {
        tree.set(node.id, { col: node.depth, row: leaves++ });
        width = Math.max(width, node.depth + 1);
      } else if (node.returning) {
        const first = tree.get(branch[0])!;
        const last = tree.get(branch[branch.length - 1])!;
        tree.set(node.id, { col: node.depth, row: (first.row + last.row) / 2 });
      } else {
        stack.push({ ...node, returning: true });
        for (let i = branch.length - 1; i >= 0; i--) {
          stack.push({ id: branch[i], depth: node.depth + 1, returning: false });
        }
      }
    }
    if (col && col + width > columns) {
      row += rowHeight;
      col = rowHeight = 0;
    }
    for (const [id, slot] of tree) placed.set(id, { col: col + slot.col, row: row + slot.row });
    rowHeight = Math.max(rowHeight, leaves);
    col += width;
  }
  return group.map((session, index) => placed.get(session.id) ?? { col: 0, row: row + index + 1 });
}

type Point = { x: number; y: number };

// Reserve valid manual positions first. A new session or a changed tree can
// otherwise put an automatic slot directly underneath a previously moved card.
function cardPositions(
  group: CanvasSession[],
  grid: ReturnType<typeof slots>,
  span: number,
  saved?: Preferences["positions"],
) {
  const automatic = grid.map(({col, row}) => ({x: PAD + col * COLUMN, y: HEADER + row * ROW}));
  if (!saved || !group.some(s => saved["session:" + s.id])) return automatic;

  const placed = new Map<number, Point>();
  const free = (point: Point) => {
    for (const other of placed.values()) {
      if (Math.abs(other.x - point.x) < CARD_WIDTH + 12 &&
          Math.abs(other.y - point.y) < CARD_HEIGHT + 12) return false;
    }
    return true;
  };
  const right = PAD + (span - 1) * COLUMN;
  group.forEach((session, index) => {
    const point = saved["session:" + session.id];
    if (!point) return;
    const bounded = {x: Math.max(PAD, Math.min(right, point.x)), y: Math.max(HEADER, point.y)};
    if (free(bounded)) placed.set(index, bounded);
  });
  automatic.forEach((point, index) => {
    if (!placed.has(index) && free(point)) placed.set(index, point);
  });

  // Fill holes before adding rows. Each candidate is checked at most once.
  let slot = 0;
  return automatic.map((_, index) => {
    const existing = placed.get(index);
    if (existing) return existing;
    let point: Point;
    do {
      point = {x: PAD + (slot % span) * COLUMN, y: HEADER + Math.floor(slot / span) * ROW};
      slot++;
    } while (!free(point));
    placed.set(index, point);
    return point;
  });
}

export function buildGraph(
  sessions: CanvasSession[],
  preferences: Pick<Preferences, "positions" | "collapsed">,
  options: {
    zoom: number;
    columns: number;
    hues: Map<string, number>;
    selectedId: string | null;
    isolated: string | null;
    expanded: Map<string, boolean>;
    onFold: (id: string, expand: boolean) => void;
    onFocus: (id: string | null) => void;
    onFitProject: (key: string) => void;
    plainAvatar: boolean;
    rooms?: import("./Comms").Room[];
    onInspect: (id: string) => void;
    onToggleProject: (key: string) => void;
  },
): { nodes: CanvasFlowNode[]; edges: Edge[] } {
  const grouped = new Map<string, CanvasSession[]>();
  const membership = new Map(
    options.rooms?.flatMap((r) => r.members.map((m) => [m.session, "room:" + r.id] as const)),
  );
  for (const session of sessions) {
    const key = membership.get(session.id) ?? session.project_key;
    const list = grouped.get(key) ?? [];
    list.push(session);
    grouped.set(key, list);
  }
  for (const room of options.rooms ?? []) {
    if (!room.members.length) grouped.set("room:" + room.id, []);
  }
  const nodes: CanvasFlowNode[] = [];
  const edges: Edge[] = [];
  const visible = new Set<string>();

  // A short project can use the space alongside a taller one instead
  // of waiting for the tallest project in the row to finish.
  const lanes = Array<number>(options.columns).fill(0);
  for (const [key, all] of grouped) {
    const {shown:group, folds} = foldBranches(all, options.expanded, options.selectedId);
    const room = options.rooms?.find((r) => "room:" + r.id === key);
    const hue = room ? HUES[options.rooms!.indexOf(room) % HUES.length] : options.hues.get(key) ?? HUES[0];
    const collapsed = preferences.collapsed.includes(key);
    const grid = collapsed ? [] : slots(group, options.columns);
    const span = grid.reduce((w, p) => Math.max(w, p.col + 1), 1);
    const width = CARD_WIDTH + 2 * PAD + (span - 1) * COLUMN;
    const positions = cardPositions(group, grid, span,
      room || collapsed || options.columns === 1 ? undefined : preferences.positions);
    const height =
      room && !group.length && !collapsed
        ? 174
        : positions.reduce((h, p) => Math.max(h, p.y + CARD_HEIGHT + PAD), HEADER);
    const count = Math.min(span, lanes.length);
    let lane = 0,
      y = Infinity;
    for (let i = 0; i <= lanes.length - count; i++) {
      const top = Math.max(...lanes.slice(i, i + count));
      if (top < y) {
        y = top;
        lane = i;
      }
    }
    const x = lane * (CARD_WIDTH + 2 * PAD + GAP);
    lanes.fill(y + height + GAP, lane, lane + count);
    const selectedProject = options.selectedId
      ? group.some((session) => session.id === options.selectedId)
      : false;
    const groupNode: ProjectFlowNode = {
      id: `project:${key}`,
      type: "project",
      position: (room && preferences.positions["project:" + key]) || { x, y },
      data: {
        room,
        label: room?.name ?? group[0]?.project_name ?? key,
        hue,
        key,
        repeating: group.filter((session) => session.status.state === "repeating").length,
        working: group.filter((session) => session.status.state === "working").length,
        waiting: group.filter((session) => session.status.state === "waiting").length,
        done: all.filter((session) => session.status.state === "done").length,
        total: all.length,
        fit: () => options.onFitProject(key),
        collapsed,
        onToggle: options.onToggleProject,
      },
      style: { width, height },
      draggable: !!room,
      dragHandle: room ? ".project-group-head" : undefined,
      selectable: false,
      zIndex: 0,
      className: selectedProject ? "canvas-project is-related" : "canvas-project",
    };
    nodes.push(groupNode);

    if (!collapsed) {
      group.forEach((session, index) => {
        const id = `session:${session.id}`;
        visible.add(session.id);
        const fold = folds.get(session.id);
        const node: SessionFlowNode = {
          id,
          type: "session",
          parentId: groupNode.id,
          position: positions[index],
          data: {
            hue,
            session,
            fold,
            toggle: () => options.onFold(session.id, !fold?.expanded),
            focused: options.isolated === session.id,
            focus: () => options.onFocus(options.isolated === session.id ? null : session.id),
            vertical: options.columns === 1,
            zoom: options.zoom,
            selected: options.selectedId === session.id,
            plainAvatar: options.plainAvatar,
            onInspect: options.onInspect,
          },
          draggable: options.columns > 1 || !!options.rooms?.length,
          width: CARD_WIDTH,
          height: CARD_HEIGHT,
          zIndex: 1,
          className: "canvas-session",
        };
        nodes.push(node);
      });
    }
  }

  for (const session of sessions) {
    if (!session.parent_id || !visible.has(session.parent_id) || !visible.has(session.id)) continue;
    const source = `session:${session.parent_id}`;
    const target = `session:${session.id}`;
    const guardian = session.relationship_evidence === "guardian_review";
    const edgeId = `edge:${session.parent_id}:${session.id}`;
    const stroke = guardian ? "var(--guardian)" : `hsl(${options.hues.get(session.project_key)} 56% 56%)`;
    edges.push({
      id: edgeId,
      source,
      target,
      type: "default",
      className: "canvas-edge",
      markerEnd: {type: MarkerType.ArrowClosed, width: 6, height: 6, color: stroke},
      ariaLabel: guardian ? "Guardian review of parent session" : undefined,
      style: { stroke, strokeWidth: 2, strokeDasharray: guardian ? "7 5" : undefined },
    });
  }

  return { nodes, edges };
}
