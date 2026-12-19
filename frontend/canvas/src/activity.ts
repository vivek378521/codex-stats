import type { CanvasSession } from "./types";

export const activity = {
  enabled: false,
  updates: [] as { id: string; at: number; state: string; tokens: number }[],
};

export function recordChange(session: CanvasSession, previous?: CanvasSession) {
  const state = session.status.state;
  activity.updates.unshift({id: session.id, at: Date.now(), state, tokens: session.total_tokens});
  activity.updates.length = Math.min(50, activity.updates.length);
  if (!activity.enabled || state !== "waiting" || previous?.status.state === state ||
      document.body.classList.contains("presenting")) return;
  try {
    new Notification("An agent needs input", {body: "Open Canvas to review the request.", tag: "codex-stats"});
  } catch {
    activity.enabled = false;
  }
}
