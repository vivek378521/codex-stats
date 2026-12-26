import type { CanvasSession } from "./types";

// Live updates replace individual sessions. Keep normalized text only as long as the row lives.
const index = new WeakMap<CanvasSession, string>();
export function matchesSession(row: CanvasSession, terms: string[]) {
  if (!terms.length) return true;
  let text = index.get(row);
  if (text === undefined) {
    text = [
      row.title,
      row.id,
      row.project_name,
      row.source_label,
      row.agent_name,
      row.model,
      row.status.state,
      row.latest_action,
    ]
      .join(" ")
      .toLowerCase();
    index.set(row, text);
  }
  return terms.every((term) => text.includes(term));
}

export function searchTerms(query: string) {
  return query.toLowerCase().split(/\s+/).filter(Boolean);
}

export function firstMatches<T>(rows: T[], limit: number, match: (row: T) => boolean) {
  const results = [];
  for (const row of rows) {
    if (match(row)) results.push(row);
    if (results.length === limit) break;
  }
  return results;
}
