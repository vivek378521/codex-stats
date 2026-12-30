import { recordChange } from "./activity";
import type { CanvasBridge } from "./bridge";
import type { CanvasSession } from "./types";

interface Patch {
  reset: string[];
  removed: string[];
  upsert: CanvasSession[];
  health: Record<string, "indexing" | "ready" | "degraded">;
}

export function connect(bridge: CanvasBridge) {
  const sessions = new Map(bridge.snapshot.sessions.map(s => [s.id, s]));
  const tab = document.querySelector('[data-view-button="canvas"]');
  let stream: EventSource;
  let offlineTimer: number | undefined;
  let revision = 1;
  const unconfirmed = new Set<string>();
  function publish(mode: string, patch?: Patch) {
    const previous = bridge.snapshot;
    const next = { ...previous, mode };
    tab?.setAttribute("data-connection", mode);
    if (patch) {
      // A reconnect includes a fresh view per source. Keep existing insertion
      // order so token changes don't move the cards beneath the pointer.
      if (patch.reset.length) {
        for (const [id, session] of sessions) {
          if (patch.reset.includes(session.source)) unconfirmed.add(id);
        }
      }
      for (const id of patch.removed) sessions.delete(id);
      let newest = 0;
      for (const session of patch.upsert) {
        const updated = Date.parse(session.updated_at ?? "");
        const changed = !patch.reset.includes(session.source)
          && ((!unconfirmed.has(session.id) && sessions.has(session.id)) || updated >= Date.now() - 5000);
        unconfirmed.delete(session.id);
        if (changed) {
          recordChange(session, sessions.get(session.id));
          session.revision = ++revision;
          if (updated > newest) {
            next.latest = session.id;
            newest = updated;
          }
        }
        sessions.set(session.id, session);
      }
      // A slow initial scan must not temporarily remove saved cards.
      for (const id of unconfirmed) {
        const row = sessions.get(id);
        if (!row || patch.health[row.source] === "ready") {
          sessions.delete(id);
          unconfirmed.delete(id);
        }
      }
      if (next.latest && !sessions.has(next.latest)) delete next.latest;
      next.sessions = Array.from(sessions.values());
      next.generated_at = new Date().toISOString();
      const issues = Object.entries(patch.health).filter(([, state]) => state === "degraded");
      next.coverage_note = issues.length
        ? "Some data may be stale · " + issues.map(([key]) => key).join(", ")
        : Object.values(patch.health).includes("indexing") ? "Indexing local history…" : null;
    }
    if (mode === "live") {
      let working = 0, waiting = 0;
      for (const row of sessions.values()) {
        if (row.status.state === "working" || row.status.state === "repeating") working++;
        if (row.status.state === "waiting") waiting++;
      }
      window.dispatchEvent(new CustomEvent("canvas-health", {detail: {working, waiting, indexed: sessions.size}}));
    } else {
      const summary = document.getElementById("private-live");
      if (summary) summary.hidden = true;
    }
    bridge.snapshot = next;
    bridge.setSnapshot?.(next);
  }
  function start() {
    publish("connecting");
    stream = new EventSource("events");
    stream.onmessage = event => {
      clearTimeout(offlineTimer);
      publish("live", JSON.parse(event.data));
    };
    stream.onerror = () => {
      if (bridge.snapshot.mode === "offline") return;
      if (bridge.snapshot.mode !== "reconnecting") {
        publish("reconnecting");
        offlineTimer = window.setTimeout(() => publish("offline"), 7000);
      }
    };
  }
  start();
  window.addEventListener("pagehide", () => { clearTimeout(offlineTimer); stream.close(); });
  window.addEventListener("pageshow", event => { if (event.persisted) start(); });
}
