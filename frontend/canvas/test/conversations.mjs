import assert from "node:assert/strict";
import { conversationState } from "../src/conversations.ts";

const now = Date.parse("2026-12-28T09:30:00Z");
const at = new Date(now).toISOString();
for (const source of ["codex", "claude", "opencode", "hermes", "dsh"]) {
  function session(state, reason) {
    return { source, status: { state, reason, at }, requests: 2, updated_at: at };
  }
  const reply = session("done", "turn_completed");
  const paused = conversationState(reply, now + 599999);
  assert.equal(paused.column, 1);
  assert.equal(paused.active, false);
  assert.equal(paused.label, "Ready for follow-up");
  // Reindexing a conversation or updating the token count cannot restart the timer.
  const later = now + 600000;
  reply.updated_at = new Date(later).toISOString();
  assert.equal(conversationState(reply, later).column, 4);
  assert.equal(conversationState(reply, later, undefined, 30).column, 1);
  assert.equal(conversationState(reply, now, paused.revision).column, 0);
  assert.equal(conversationState(session("working", "running"), now, paused.revision).column, 1);
  assert.equal(conversationState(session("unknown", "user_message"), now).column, 1);
  assert.equal(conversationState(session("unknown", "insufficient_evidence"), now).column, 4);
  assert.equal(conversationState(session("waiting", "input_requested"), now).column, 2);
  assert.equal(conversationState(session("failed", "turn_failed"), now).column, 2);
  assert.equal(conversationState(session("done", "session_ended"), now).column, 4);
  assert.equal(conversationState(session("unknown", "turn_aborted"), now).column, 4);
  assert.equal(conversationState(reply, now + 86400000).visible, false);
}
console.log("Conversation lifecycle checks passed for all five harnesses.");
