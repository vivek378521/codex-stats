import { useEffect, useRef, useState } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { activity } from "./activity";
import type { CanvasSession } from "./types";

type Tool = { name: string; label: string; installed: boolean; status: string };
type Options = { tools: Tool[]; directory: string };
type Row = {
  session: string | null;
  project: string;
  started: string;
  label: string;
  rows: number;
  cols: number;
  id: string;
  name: string;
  directory: string;
  model: string;
  exit: number | null;
  data: string;
  cursor: number;
};
type State = { label: string; preview: string };
type Panel = {
  term: Terminal;
  fit: FitAddon;
  cursor: number;
  last: number;
  exited: boolean;
  chain: Promise<void>;
};

async function api<T>(action: string, args: object = {}): Promise<T> {
  const response = await fetch("terminal", {
    method: "POST",
    headers: { "X-Canvas": "terminal" },
    body: JSON.stringify({ action, ...args }),
  });
  if (!response.ok) throw new Error("Terminal connection unavailable");
  const result = await response.json();
  if (result.error) throw new Error(result.error);
  return result;
}

function status(panel: Panel, row: Row): State {
  if (row.exit !== null) return { label: "Exited", preview: "Exit code " + row.exit };
  const buffer = panel.term.buffer.active;
  const lines: string[] = [];
  for (let i = buffer.baseY; i < buffer.baseY + panel.term.rows; i++) {
    const line = buffer.getLine(i)?.translateToString(true).trim();
    if (line) lines.push(line);
  }
  const recent = lines.slice(-9);
  const prompt = recent
    .reverse()
    .find((line) =>
      /\[y\/n\]|\(y\/n\)|would you like to (?:run|allow|proceed)|do you (?:trust|want to (?:allow|proceed|make this edit|run this command))|approval required|permission requested|yes, proceed|please select a login method|trust this folder|esc to cancel.*enter to confirm|allow (?:once|always)|press enter to (?:confirm|continue)|sign in (?:to|with)|enter (?:your )?(?:api key|code)|waiting for (?:your )?(?:input|approval)/i.test(
        line,
      ),
    );
  if (prompt) return { label: "Needs you", preview: prompt };
  const working = /esc to (interrupt|cancel)|ctrl.c to interrupt|working…|thinking…/i.test(recent.join(" "));
  const done = /task completed|worked for \d|finished in \d/i.test(recent.join(" "));
  return {
    label: working ? "Working" : done ? "Completed" : Date.now() - panel.last < 1800 ? "Active" : "Idle",
    preview: row.model || "Harness default",
  };
}

function Launcher({
  sessions,
  close,
  started,
}: {
  sessions: CanvasSession[];
  close: () => void;
  started: (id: string) => void;
}) {
  const [options, setOptions] = useState<Options>();
  const [name, setName] = useState("");
  const [directory, setDirectory] = useState(localStorage.getItem("canvas.cwd") || "");
  const [model, setModel] = useState("");
  const [error, setError] = useState("");
  const [folder, setFolder] = useState<{ directory: string; parent: string; folders: string[] }>();
  async function browse(path: string) {
    try {
      const result = await api<NonNullable<typeof folder>>("folders", { directory: path });
      setDirectory(result.directory);
      setFolder(result);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Options>("options")
      .then((o) => {
        setOptions(o);
        setName(o.tools.find((t) => t.installed)?.name || "");
        setDirectory((d) => d || o.directory);
      })
      .catch((e) => setError(e.message));
  }, []);
  const models = new Set(
    sessions
      .filter((s) => s.source === name)
      .map((s) => s.model)
      .filter(Boolean),
  );
  return (
    <form
      className="agent-launch"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          const row = await api<Row>("start", { name, directory, model: model.trim() });
          started(row.id);
          localStorage.setItem("canvas.cwd", directory);
        } catch (e) {
          setError((e as Error).message);
          setBusy(false);
        }
      }}
    >
      <header>
        New agent
        <button type="button" aria-label="Cancel" onClick={close}>
          ×
        </button>
      </header>
      {options ? (
        <>
          <label>
            Harness
            <select
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setModel("");
              }}
            >
              {options.tools.map((t) => (
                <option key={t.name} disabled={!t.installed} value={t.name}>
                  {t.label} · {t.status}
                </option>
              ))}
            </select>
          </label>
          <label>
            Project directory
            <input
              required
              value={directory}
              onChange={(e) => {
                setFolder(undefined);
                setDirectory(e.target.value);
              }}
            />
          </label>
          <button type="button" onClick={() => (folder ? setFolder(undefined) : browse(directory))}>
            {folder ? "Use this folder" : "Browse folders"}
          </button>
          {folder && (
            <div className="agent-folders">
              <button type="button" onClick={() => browse(folder.parent)}>
                ↑ Parent directory
              </button>
              {folder.folders.map((child) => (
                <button
                  type="button"
                  key={child}
                  onClick={() => browse(folder.directory.replace(/\/$/, "") + "/" + child)}
                >
                  {child}/
                </button>
              ))}
            </div>
          )}
          {name !== "dsh" && (
            <label>
              Model ID
              <input
                list="agent-models"
                value={model}
                placeholder={name === "opencode" ? "Default or provider/model" : "Harness default"}
                onChange={(e) => setModel(e.target.value)}
              />
              <datalist id="agent-models">
                {[...models].map((m) => (
                  <option key={m} value={m!} />
                ))}
              </datalist>
            </label>
          )}
          <small>
            {name
              ? "Uses your local credentials and harness permissions. Choose a trusted folder."
              : "No supported terminal harness found on PATH."}
          </small>
          <button className="launch-button" disabled={!name || busy}>
            Launch agent ↗
          </button>
        </>
      ) : (
        !error && "Checking local harnesses…"
      )}
      {error && <small role="alert">{error}</small>}
    </form>
  );
}

function WindowPanel({
  panel,
  row,
  visible,
  foreground,
  order,
  raise,
  minimize,
  end,
  tiled,
}: {
  panel: Panel;
  row: Row;
  visible: boolean;
  foreground: boolean;
  order: number;
  raise: () => void;
  minimize: () => void;
  end: () => void;
  tiled: boolean;
}) {
  const root = useRef<HTMLDivElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const [full, setFull] = useState(false);
  useEffect(() => {
    const el = host.current!;
    panel.term.open(el);
    const observer = new ResizeObserver(() => {
      if (el.clientWidth && el.clientHeight) panel.fit.fit();
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [panel]);
  useEffect(() => {
    if (visible && foreground) {
      panel.fit.fit();
      panel.term.focus();
    }
  }, [visible, panel, foreground]);
  return (
    <div
      ref={root}
      hidden={!visible}
      className={"agent-window" + (full ? " expanded" : "")}
      style={{ zIndex: order + 1 }}
      onKeyDown={(e) => e.stopPropagation()}
      onPointerDown={raise}
    >
      <header
        onPointerDown={(e) => {
          if (full || tiled || (e.target as Element).closest("button")) return;
          const win = root.current!,
            area = win.parentElement!;
          const x = e.clientX - win.offsetLeft,
            y = e.clientY - win.offsetTop;
          const bar = e.currentTarget;
          bar.setPointerCapture(e.pointerId);
          bar.onpointermove = (ev) => {
            win.style.left = Math.max(0, Math.min(area.clientWidth - win.offsetWidth, ev.clientX - x)) + "px";
            win.style.top = Math.max(0, Math.min(area.clientHeight - win.offsetHeight, ev.clientY - y)) + "px";
          };
          bar.onlostpointercapture = () => {
            bar.onpointermove = null;
          };
        }}
      >
        <strong title={row.directory}>
          {row.name} · {row.directory}
        </strong>
        <button onClick={end}>{row.exit === null ? "End session" : "Dismiss"}</button>
        <button title="Maximize or restore" onClick={() => setFull(!full)}>
          ⛶
        </button>
        <button title="Minimize to card" onClick={minimize}>
          ×
        </button>
      </header>
      <div ref={host} className="agent-screen" />
    </div>
  );
}

function terminalCard(row: Row, state: State, openTerminal: () => void): CanvasSession {
  const waiting = state.label === "Needs you";
  return {
    id: row.session || "terminal:" + row.id,
    openTerminal,
    pendingUsage: true,
    source: row.name,
    source_label: row.label,
    project_key: row.project,
    project_name: row.directory.split("/").pop() || row.directory,
    title: waiting ? state.preview : row.label + " · " + state.label,
    agent_name: row.label + " · Terminal",
    status: {
      state: waiting
        ? "waiting"
        : ["Working", "Active"].includes(state.label)
        ? "working"
        : state.label === "Completed"
        ? "done"
        : "unknown",
      reason: waiting ? "input_requested" : "terminal",
      at: row.started,
      evidence: {},
    },
    model: row.model || null,
    latest_action: "Open terminal",
    created_at: row.started,
    updated_at: row.started,
    ended_at: null,
    duration_seconds: null,
    requests: 0,
    tool_count: 0,
    tool_errors: 0,
    recent_tools: [],
    input_tokens: null,
    cached_input_tokens: null,
    output_tokens: null,
    total_tokens: 0,
    cost_usd: null,
    cost_basis: "",
    revision: 1,
    is_subagent: false,
    parent_id: null,
    relationship_evidence: null,
  };
}

export function Terminals({
  sessions,
  onCards,
}: {
  sessions: CanvasSession[];
  onCards: (cards: CanvasSession[]) => void;
}) {
  const panels = useRef(new Map<string, Panel>());
  const [rows, setRows] = useState<Row[]>([]);
  const [states, setStates] = useState<Record<string, State>>({});
  const [open, setOpen] = useState<string[]>([]);
  const [launcher, setLauncher] = useState(false);
  const [tiled, setTiled] = useState(false);
  const [error, setError] = useState("");
  const cycle = useRef(0);
  const audio = useRef<AudioContext | null>(null);
  const [sound, setSound] = useState(false);
  function toggleSound() {
    if (audio.current) {
      void audio.current.close();
      audio.current = null;
    } else {
      audio.current = new AudioContext();
      void audio.current.resume();
    }
    setSound(!!audio.current);
  }
  function show(id: string) {
    setOpen((ids) => [...ids.filter((k) => k !== id), id]);
  }
  useEffect(() => {
    const map = panels.current;
    let stopped = false,
      timer: number;
    let previous: Record<string, State> = {};
    let signature = "";
    async function poll() {
      try {
        const cursors = Object.fromEntries([...map].map(([id, p]) => [id, p.cursor]));
        const list = await api<Row[]>("poll", { cursors });
        if (stopped) return;
        const next: Record<string, State> = {};
        for (const row of list) {
          const id = row.id;
          if (!map.has(id)) {
            const term = new Terminal({
              cols: row.cols,
              rows: row.rows,
              fontSize: 13,
              scrollback: 5000,
              theme: { background: "#101522" },
            });
            const fit = new FitAddon();
            term.loadAddon(fit);
            const p = { term, fit, cursor: 0, last: 0, exited: row.exit !== null, chain: Promise.resolve() };
            map.set(id, p);
            function send(data: string, size: object = {}) {
              if (p.exited) return;
              p.chain = p.chain
                .then(() => api<void>("input", { id, data, ...size }))
                .catch(() => setError("Terminal input failed. Check the session before retrying."));
            }
            term.onData((data) => send(data));
            term.onResize((size) => {
              if (row.exit === null) send("", size);
            });
          }
          const p = map.get(id)!;
          p.exited = row.exit !== null;
          if (row.data) {
            p.term.write(Uint8Array.from(atob(row.data), (c) => c.charCodeAt(0)));
            p.cursor = row.cursor;
            p.last = Date.now();
            row.data = "";
          }
          next[id] = status(p, row);
          if (
            next[id].label === "Needs you" &&
            previous[id]?.label !== "Needs you" &&
            audio.current &&
            !document.body.classList.contains("presenting")
          ) {
            const ctx = audio.current,
              tone = ctx.createOscillator(),
              gain = ctx.createGain();
            tone.frequency.value = 660;
            gain.gain.setValueAtTime(0.08, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.32);
            tone.connect(gain).connect(ctx.destination);
            tone.start();
            tone.stop(ctx.currentTime + 0.33);
          }
          if (
            next[id].label === "Needs you" &&
            previous[id]?.label !== "Needs you" &&
            activity.enabled &&
            !document.body.classList.contains("presenting")
          ) {
            try {
              new Notification("An agent needs input", { tag: id });
            } catch {
              activity.enabled = false;
            }
          }
        }
        for (const [id, p] of map)
          if (!next[id]) {
            p.term.dispose();
            map.delete(id);
          }
        const ended = Object.keys(previous).filter((id) => !next[id]);
        if (ended.length) setOpen((ids) => ids.filter((id) => !ended.includes(id)));
        setError((old) => (old.startsWith("Terminal connection lost") ? "" : old));
        const running = list.filter((r) => r.exit === null);
        const key = JSON.stringify(running.map((r) => [r.id, r.session, next[r.id]]));
        if (signature !== key) {
          signature = key;
          onCards(running.map((r) => terminalCard(r, next[r.id], () => show(r.id))));
        }
        previous = next;
        setStates(next);
        setRows(list);
      } catch {
        if (!stopped) setError("Terminal connection lost. Retrying…");
      }
      if (!stopped) timer = window.setTimeout(poll, map.size ? 200 : 1200);
    }
    poll();
    return () => {
      stopped = true;
      void audio.current?.close();
      clearTimeout(timer);
      map.forEach((p) => p.term.dispose());
      map.clear();
    };
  }, []);
  const waiting = rows.filter((r) => states[r.id]?.label === "Needs you");
  return (
    <>
      <div className="agent-dock">
        <button className="launch-button" onClick={() => setLauncher(!launcher)}>
          ＋ New agent
        </button>
        {!!waiting.length && (
          <button className="agent-red" onClick={() => show(waiting[cycle.current++ % waiting.length].id)}>
            {waiting.length} need input
          </button>
        )}
        {open.length > 1 && <button onClick={() => setTiled(!tiled)}>{tiled ? "Float" : "Tile"}</button>}
        {!!rows.length && (
          <select
            aria-label="Find terminal"
            value=""
            onChange={(e) => {
              if (e.target.value) show(e.target.value);
            }}
          >
            <option value="">Terminals ({rows.length})</option>
            {rows.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label} · {r.directory.split("/").pop()} · {states[r.id].label} ·{" "}
                {new Date(r.started).toLocaleTimeString()}
              </option>
            ))}
          </select>
        )}
        {!!rows.length && "AudioContext" in window && (
          <button aria-pressed={sound} onClick={toggleSound}>
            Sound {sound ? "on" : "off"}
          </button>
        )}
        {error && <button onClick={() => setError("")}>{error} ×</button>}
      </div>
      <div className={"agent-layer" + (tiled ? " tiled" : "")}>
        {rows.map((r) => (
          <WindowPanel
            key={r.id}
            row={r}
            panel={panels.current.get(r.id)!}
            visible={open.includes(r.id)}
            foreground={open.at(-1) === r.id}
            order={open.indexOf(r.id)}
            raise={() => show(r.id)}
            tiled={tiled}
            minimize={() => setOpen((ids) => ids.filter((id) => id !== r.id))}
            end={async () => {
              if (r.exit === null && !confirm("End this agent and close its terminal?")) return;
              try {
                await api("end", { id: r.id });
                setOpen((ids) => ids.filter((id) => id !== r.id));
              } catch {
                setError("Could not end session.");
              }
            }}
          />
        ))}
        {launcher && (
          <Launcher
            sessions={sessions}
            close={() => setLauncher(false)}
            started={(id) => {
              setLauncher(false);
              show(id);
            }}
          />
        )}
      </div>
    </>
  );
}
