import type { Edge, Node } from "@xyflow/react";
import type { Preferences } from "./store";
import type { CanvasSession } from "./types";

export interface ProjectNodeData extends Record<string, unknown> {
  label: string;
  key: string;
  working: number;
  waiting: number;
  done: number;
  total: number;
  collapsed: boolean;
  onToggle: (key: string) => void;
}

export interface SessionNodeData extends Record<string, unknown> {
  session: CanvasSession;
  zoom: number;
  selected: boolean;
  plainAvatar: boolean;
  onInspect: (id: string) => void;
}

export type ProjectFlowNode = Node<ProjectNodeData, "project">;
export type SessionFlowNode = Node<SessionNodeData, "session">;
export type CanvasFlowNode = ProjectFlowNode | SessionFlowNode;

const COLUMN = 356;
const ROW = 190;
const HEADER = 56;
const GAP = 24;

// Lay out each delegation tree in its own rows. Place a parent midway
// between its first and last child. Stack traversal avoids recursion limits.
function slots(group: CanvasSession[], columns: number) {
  const ids = new Set(group.map(s => s.id));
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
  let row = 0, col = 0;
  for (const root of roots) {
    if (!children.has(root)) {
      placed.set(root, { col, row });
      if (++col === columns) { row++; col = 0; }
      continue;
    }
    if (col) { row++; col = 0; }
    const stack = [{ id: root, depth: 0, returning: false }];
    while (stack.length) {
      const node = stack.pop()!;
      const branch = children.get(node.id);
      if (!branch) {
        placed.set(node.id, { col: node.depth, row: row++ });
      } else if (node.returning) {
        const first = placed.get(branch[0])!;
        const last = placed.get(branch[branch.length - 1])!;
        placed.set(node.id, { col: node.depth, row: (first.row + last.row) / 2 });
      } else {
        stack.push({ ...node, returning: true });
        for (let i = branch.length - 1; i >= 0; i--) {
          stack.push({ id: branch[i], depth: node.depth + 1, returning: false });
        }
      }
    }
  }
  return group.map((session, index) => placed.get(session.id) ?? { col: 0, row: row + index + 1 });
}

export function buildGraph(
  sessions: CanvasSession[],
  preferences: Pick<Preferences, "positions" | "collapsed">,
  options: {
    zoom: number;
    columns: number;
    selectedId: string | null;
    plainAvatar: boolean;
    onInspect: (id: string) => void;
    onToggleProject: (key: string) => void;
  },
): { nodes: CanvasFlowNode[]; edges: Edge[] } {
  const grouped = new Map<string, CanvasSession[]>();
  for (const session of sessions) {
    const list = grouped.get(session.project_key) ?? [];
    list.push(session);
    grouped.set(session.project_key, list);
  }
  const nodes: CanvasFlowNode[] = [];
  const edges: Edge[] = [];
  const visible = new Set<string>();
  let nextX = 0, nextY = 0, rowHeight = 0;
  for (const [key, group] of grouped) {
    const collapsed = preferences.collapsed.includes(key);
    const grid = collapsed ? [] : slots(group, options.columns);
    const width = grid.reduce((w, p) => Math.max(w, (p.col + 1) * COLUMN), COLUMN);
    const height = grid.reduce((h, p) => Math.max(h, HEADER + (p.row + 1) * ROW), HEADER);
    if (nextX && nextX + width > options.columns * (COLUMN + GAP)) {
      nextY += rowHeight + GAP;
      nextX = rowHeight = 0;
    }
    const x = nextX, y = nextY;
    nextX += width + GAP;
    rowHeight = Math.max(rowHeight, height);
    const selectedProject = options.selectedId
      ? group.some((session) => session.id === options.selectedId)
      : false;
    const groupNode: ProjectFlowNode = {
      id: `project:${key}`,
      type: "project",
      position: { x, y },
      data: {
        label: group[0]?.project_name ?? key,
        key,
        working: group.filter((session) => session.status.state === "working").length,
        waiting: group.filter((session) => session.status.state === "waiting").length,
        done: group.filter((session) => session.status.state === "done").length,
        total: group.length,
        collapsed,
        onToggle: options.onToggleProject,
      },
      style: { width, height },
      draggable: false,
      selectable: false,
      zIndex: 0,
      className: selectedProject ? "canvas-project is-related" : "canvas-project",
    };
    nodes.push(groupNode);

    if (!collapsed) {
      group.forEach((session, index) => {
        const id = `session:${session.id}`;
        visible.add(session.id);
        const saved = preferences.positions[id];
        const dimmed = Boolean(options.selectedId) && !selectedProject;
        const node: SessionFlowNode = {
          id,
          type: "session",
          parentId: groupNode.id,
          position: saved ?? { x: 23 + grid[index].col * COLUMN, y: HEADER + grid[index].row * ROW },
          data: {
            session,
            zoom: options.zoom,
            selected: options.selectedId === session.id,
            plainAvatar: options.plainAvatar,
            onInspect: options.onInspect,
          },
          draggable: true,
          width: 310,
          height: 166,
          zIndex: 1,
          className: dimmed ? "canvas-session is-dimmed" : "canvas-session",
        };
        nodes.push(node);
      });
    }
  }

  for (const session of sessions) {
    if (!session.parent_id || !visible.has(session.parent_id) || !visible.has(session.id)) continue;
    const source = `session:${session.parent_id}`;
    const target = `session:${session.id}`;
    const edgeId = `edge:${session.parent_id}:${session.id}`;
    edges.push({
      id: edgeId,
      source,
      target,
      type: "default",
      className: "canvas-edge",
      style: { stroke: "var(--canvas-line-strong)", strokeWidth: 1.4 },
    });
  }

  return { nodes, edges };
}
