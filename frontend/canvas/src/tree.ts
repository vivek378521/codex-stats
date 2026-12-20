import type { CanvasSession } from "./types";

export function attention(s: CanvasSession) {
  switch (s.status.state) {
    case "waiting": return "Needs input";
    case "repeating": return "Repeating";
    case "failed": return "Failed";
    case "working": return (s.duration_seconds ?? 0) >= 3600 ? "Session ≥ 1h" : "";
    default: return "";
  }
}

// Fold each child into its parent once, including sessions outside the graph page.
export function treeCosts(sessions: CanvasSession[]) {
  const totals = new Map(sessions.map(s => [s.id, {
    usd: s.cost_usd ?? 0, missing: s.cost_usd === null ? 1 : 0, count: 1, pending: 0,
  }]));
  for (const s of sessions) {
    const parent = s.parent_id && totals.get(s.parent_id);
    if (parent) parent.pending++;
  }
  const ready = sessions.filter(s => !totals.get(s.id)!.pending);
  const byId = new Map(sessions.map(s => [s.id, s]));
  const labels = new Map<string, string>();
  for (const s of ready) {
    const t = totals.get(s.id)!;
    if (t.count > 1) {
      const price = t.missing === t.count ? "unpriced" : "$" + t.usd.toFixed(2) + (t.missing ? " partial" : "");
      labels.set(s.id, price);
    }
    const parent = s.parent_id && totals.get(s.parent_id);
    if (parent && s.parent_id) {
      parent.usd += t.usd;
      parent.count += t.count;
      parent.missing += t.missing;
      if (--parent.pending === 0) ready.push(byId.get(s.parent_id)!);
    }
  }
  return labels;
}

export function timeline(root: CanvasSession, sessions: CanvasSession[]) {
  const children = new Map<string, CanvasSession[]>();
  for (const s of sessions) {
    if (!s.parent_id) continue;
    if (!children.has(s.parent_id)) children.set(s.parent_id, []);
    children.get(s.parent_id)!.push(s);
  }
  const events: {time: number; session: CanvasSession; state: string}[] = [];
  const seen = new Set<string>();
  const queue = [root];
  for (const s of queue) {
    if (seen.has(s.id)) continue;
    seen.add(s.id);
    for (const child of children.get(s.id) ?? []) queue.push(child);
    const start = Date.parse(s.created_at ?? "");
    if (Number.isFinite(start)) events.push({time:start, session:s, state:"Started"});
    s.request_times?.forEach((stamp, i) => {
      if (stamp === null) return;
      // Request timestamps have second precision, starts may include milliseconds.
      const time = Number.isFinite(start) ? Math.max(start, stamp * 1000) : stamp * 1000;
      events.push({time, session:s, state:"Request #" + (i + 1)});
    });
    const time = Date.parse(s.ended_at ?? s.status.at ?? s.updated_at ?? "");
    if (Number.isFinite(time) && !(time < start)) {
      events.push({time, session:s, state:s.status.state === "unknown" ? "Last activity" : s.status.state});
    }
  }
  return events.sort((a,b) => a.time-b.time);
}
