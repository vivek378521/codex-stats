import type { CanvasSession } from "./types";

const DAY = 86_400_000;
export const followUpMinutes = [0, 5, 10, 30, 60];
export const defaultMinutes = 10;

export function readMinutes() {
  try {
    const value = Number(localStorage.getItem("workspace.followUp") ?? defaultMinutes);
    if (followUpMinutes.includes(value)) return value;
  } catch { /* Storage is optional. */ }
  return defaultMinutes;
}

const labels = {
  working: "Working",
  waiting: "Needs input",
  repeating: "Repeating",
  failed: "Turn failed",
  done: "Turn complete",
  unknown: "Status unconfirmed",
};

// Execution is observed. Conversation continuity is a time-limited UI decision.
// Do not extend it on a reload, indexing pass, metadata update or token accounting.
export function conversationState(session: CanvasSession, now: number, dismissed?: string, minutes = defaultMinutes) {
  const { state, reason, at } = session.status;
  const stamp = at || session.updated_at || session.created_at || "";
  const time = Date.parse(stamp) || 0;
  const age = Math.max(0, now - time);
  const ended = !!session.ended_at || reason === "session_ended";
  const active = !ended && (state === "working" || state === "waiting" || state === "repeating");
  const attention = !ended && (state === "failed" || state === "waiting" || state === "repeating");
  const exchange = state === "done" || ["user_message", "assistant_message", "tool_result", "no_turn_outcome", "terminal"].includes(reason);
  const between = !ended && !active && !attention && exchange && !!at && age < minutes * 60_000;
  const label = ended ? "Session ended"
    : reason === "turn_aborted" ? "Interrupted"
    : reason === "user_message" ? "Message sent"
    : reason === "no_turn_outcome" ? "No recent signal"
    : state === "done" && between ? "Ready for follow-up"
    : between ? "Between turns"
    : labels[state];
  const elapsed = age < 60_000 ? "just now" : age < 3_600_000
    ? Math.floor(age / 60_000) + "m ago" : Math.floor(age / 3_600_000) + "h ago";
  const revision = JSON.stringify([stamp, session.requests, state]);
  const archived = !active && dismissed === revision;
  return {
    label, active, between, time, revision, archived, elapsed: time ? elapsed : "",
    visible: archived || active || !!session.openTerminal || age < DAY,
    column: archived ? 0 : attention ? 2 : active || between ? 1 : 4,
  };
}

export function readDismissals(): Record<string, string> {
  try {
    const value = JSON.parse(localStorage.getItem("workspace.dismissed") || "{}");
    if (value && typeof value === "object" && !Array.isArray(value)) return value;
  } catch { /* Storage is optional. */ }
  return {};
}
