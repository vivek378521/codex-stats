import { createRoot, type Root } from "react-dom/client";
import "@xyflow/react/dist/style.css";
import "./canvas.css";
import { CanvasApp } from "./Canvas";
import type { CanvasBridge } from "./bridge";
import { loadPreferences } from "./store";
import { connect } from "./live";
import type { CanvasController, CanvasSnapshot } from "./types";

interface MountOptions {
  mount: HTMLElement | null;
  snapshot: CanvasSnapshot;
  active?: boolean;
}

declare global {
  interface Window {
    mountAgentCanvas?: (options: MountOptions) => CanvasController;
  }
}

function mountAgentCanvas({ mount, snapshot, active: initialActive = false }: MountOptions): CanvasController {
  if (!mount) {
    throw new Error("Agent Canvas mount point is missing");
  }
  const bridge: CanvasBridge = {
    active: initialActive,
    snapshot,
    preferences: loadPreferences(),
    setActive: null,
    setSnapshot: null,
  };
  const root: Root = createRoot(mount);
  if (mount.hasAttribute("data-live")) connect(bridge);
  const render = () => root.render(<CanvasApp bridge={bridge} />);
  render();
  return {
    setActive(active: boolean) {
      bridge.active = active;
      if (bridge.setActive) bridge.setActive(active);
      else render();
    },
    updateSnapshot(next: CanvasSnapshot) {
      bridge.snapshot = next;
      bridge.setSnapshot?.(next);
    },
  };
}

window.mountAgentCanvas = mountAgentCanvas;
