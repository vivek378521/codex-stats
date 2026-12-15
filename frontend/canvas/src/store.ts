import type { Filters } from "./types";

const STORAGE_KEY = "codex-stats-canvas-layout-v1";

export interface ViewportPreference {
  x: number;
  y: number;
  zoom: number;
}

export interface Preferences {
  version: 1;
  minimap?: boolean;
  plainAvatar?: boolean;
  positions: Record<string, { x: number; y: number }>;
  pinned: string[];
  collapsed: string[];
  viewport: ViewportPreference | null;
  filters: Omit<Filters, "search">;
}

export const DEFAULT_PREFERENCES: Preferences = {
  version: 1,
  positions: {},
  pinned: [],
  collapsed: [],
  viewport: null,
  filters: { source: "all", project: "all", status: "all", range: "today" },
};

function finite(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

export function loadPreferences(): Preferences {
  try {
    const raw = document.querySelector<HTMLElement>("[data-canvas-mount][data-live]")?.dataset.layout
      ?? localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_PREFERENCES;
    const parsed = JSON.parse(raw) as Partial<Preferences>;
    if (parsed.version !== 1) return DEFAULT_PREFERENCES;
    const positions: Record<string, { x: number; y: number }> = {};
    if (parsed.positions && typeof parsed.positions === "object") {
      for (const [key, value] of Object.entries(parsed.positions)) {
        if (!value || typeof value !== "object") continue;
        const point = value as { x?: unknown; y?: unknown };
        positions[key.slice(0, 200)] = { x: finite(point.x, 0), y: finite(point.y, 0) };
      }
    }
    const filters: Record<string, unknown> =
      parsed.filters && typeof parsed.filters === "object"
        ? (parsed.filters as Record<string, unknown>)
        : {};
    return {
      version: 1,
      positions,
      minimap: parsed.minimap !== false,
      plainAvatar: parsed.plainAvatar === true,
      pinned: Array.isArray(parsed.pinned) ? parsed.pinned.filter((item) => typeof item === "string").slice(0, 500) : [],
      collapsed: Array.isArray(parsed.collapsed)
        ? parsed.collapsed.filter((item) => typeof item === "string").slice(0, 500)
        : [],
      viewport: parsed.viewport
        ? {
            x: finite(parsed.viewport.x, 0),
            y: finite(parsed.viewport.y, 0),
            zoom: Math.max(0.2, Math.min(2, finite(parsed.viewport.zoom, 1))),
          }
        : null,
      filters: {
        source: typeof filters.source === "string" ? filters.source : "all",
        project: typeof filters.project === "string" ? filters.project : "all",
        status: typeof filters.status === "string" ? filters.status : "all",
        range: typeof filters.range === "string" ? filters.range : "today",
      },
    };
  } catch {
    return DEFAULT_PREFERENCES;
  }
}

let saveTimer: number | null = null;

export function savePreferences(preferences: Preferences): void {
  if (saveTimer !== null) window.clearTimeout(saveTimer);
  saveTimer = window.setTimeout(() => {
    const body = JSON.stringify(preferences);
    const mount = document.querySelector<HTMLElement>("[data-canvas-mount][data-live]");
    if (mount) {
      if (mount.dataset.layout !== body) {
        void fetch("layout", { method: "PUT", headers: { "X-Canvas": "layout" }, body })
          .then(response => { if (response.ok) mount.dataset.layout = body; })
          .catch(() => {});
      }
    }
    try {
      localStorage.setItem(STORAGE_KEY, body);
    } catch {
      return;
    }
  }, 300);
}

export function clearPreferences(): void {
  if (saveTimer !== null) window.clearTimeout(saveTimer);
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    return;
  }
}
