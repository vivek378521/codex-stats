import type { Preferences } from "./store";
import type { CanvasSnapshot } from "./types";

export interface CanvasBridge {
  active: boolean;
  snapshot: CanvasSnapshot;
  preferences: Preferences;
  setActive: ((active: boolean) => void) | null;
  setSnapshot: ((snapshot: CanvasSnapshot) => void) | null;
}
