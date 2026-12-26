import type { CanvasSession as Session } from "./types";

// Relationships come only from recorded IDs. Cyclic or missing links never
// justify hiding a session.
export function branch(rows: Session[], id: string, includeAncestors = false) {
  const parents = new Map(rows.map(s => [s.id, s.parent_id]));
  const children = new Map<string,string[]>();
  for (const row of rows) {
    if (!row.parent_id) continue;
    const siblings = children.get(row.parent_id) ?? [];
    siblings.push(row.id);
    children.set(row.parent_id, siblings);
  }
  const seen = new Set<string>();
  let root = id;
  if (includeAncestors) {
    while (!seen.has(root)) {
      seen.add(root);
      const parent = parents.get(root);
      if (!parent || !parents.has(parent)) break;
      root = parent;
    }
  }
  const result = new Set([root]);
  for (const current of result) for (const child of children.get(current) ?? []) result.add(child);
  return result;
}

export type Fold = { count: number; expanded: boolean };

// Fold only completely ended branches inside the same frame. An active,
// waiting, failed or uncertain descendant keeps its full ancestry visible.
export function foldBranches(rows: Session[], overrides: Map<string, boolean>, selected: string | null) {
  const byId = new Map(rows.map(s => [s.id,s]));
  const remaining = new Map(rows.map(s => [s.id,0]));
  const size = new Map<string,number>();
  const children = new Map<string,Session[]>();
  for (const s of rows) {
    if (!s.parent_id || !byId.has(s.parent_id)) continue;
    remaining.set(s.parent_id, remaining.get(s.parent_id)! + 1);
  }
  const queue = rows.filter(s => !remaining.get(s.id));
  for (const s of queue) {
    const parent = s.parent_id && byId.get(s.parent_id);
    if (!parent) continue;
    const count = size.get(s.id) ?? 1;
    if (s.status.state === "done" && !s.openTerminal && count && selected !== s.id) {
      const list = children.get(parent.id) ?? [];
      list.push(s);
      children.set(parent.id,list);
      const previous = size.get(parent.id) ?? 1;
      if (previous) size.set(parent.id,previous + count);
    } else size.set(parent.id,0);
    const n = remaining.get(parent.id)! - 1;
    remaining.set(parent.id,n);
    if (!n) queue.push(parent);
  }
  const hidden = new Set<string>();
  const folds = new Map<string,Fold>();
  for (const [id, list] of children) {
    const count = list.reduce((n,s) => n + (size.get(s.id) ?? 1),0);
    const expanded = overrides.get(id) ?? count < 2;
    folds.set(id,{count,expanded});
    if (!expanded) for (const s of list) hidden.add(s.id);
  }
  for (const id of hidden) for (const s of children.get(id) ?? []) hidden.add(s.id);
  return {shown:rows.filter(s => !hidden.has(s.id)),folds};
}
