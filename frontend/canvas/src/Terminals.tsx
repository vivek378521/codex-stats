import { TeamSetup, type Role } from "./TeamSetup";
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
  last_output: string;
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

export async function api<T>(action: string, args: object = {}): Promise<T> {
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

type Launch = { task?: string; brief?: string; room?: string; session?: string; resume?: boolean };
type Preset = { name: string; directory: string; model: string };
let pending: Launch | undefined;
export function canResume(session?: CanvasSession) {
  return (
    session &&
    !session.is_subagent &&
    !session.openTerminal &&
    !["working", "waiting", "repeating"].includes(session.status.state) &&
    /^((codex|claude):[a-f0-9-]{36}|opencode:ses_[a-z0-9_-]{1,120}|(hermes|dsh):[a-z0-9][a-z0-9_-]{1,120})$/i.test(
      session.id,
    )
  );
}

export function requestLaunch(session = "", resume = false, room = "", task?: {id:string; brief:string}) {
  pending = { session, resume, room, task:task?.id, brief:task?.brief };
  document.querySelector<HTMLButtonElement>('[data-view-button="canvas"]')?.click();
  window.dispatchEvent(new Event("agent-launch"));
}
function Launcher({
  rooms,
  intent,
  sessions,
  close,
  started,
}: {
  sessions: CanvasSession[];
  rooms: import("./Comms").Room[];
  intent: Launch;
  close: () => void;
  started: (ids: string[]) => void;
}) {
  const [presets, save] = useState<Preset[]>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("agent.presets") || "[]");
      return Array.isArray(saved)
        ? saved
            .filter((p) => p && [p.name, p.directory, p.model].every((v) => typeof v === "string"))
            .slice(0, 12)
        : [];
    } catch {
      return [];
    }
  });
  function persist(next: Preset[]) {
    try {
      window.savePreference("agent.presets", JSON.stringify(next));
      save(next);
    } catch {
      setError("Browser storage unavailable.");
    }
  }
  const [roles,setRoles] = useState<Role[]>([]);
  const [isolate,setIsolate] = useState(false);
  const [count, setCount] = useState(1);
  const [brief, setBrief] = useState("");
  const [options, setOptions] = useState<Options>();
  const [name, setName] = useState("");
  const [directory, setDirectory] = useState(() => {
    try {
      return localStorage.getItem("canvas.cwd") || "";
    } catch {
      return "";
    }
  });
  const [room, setRoom] = useState(
    intent.room ||
      (intent.resume && rooms.find((r) => r.members.some((m) => m.session === intent.session))?.id) ||
      "",
  );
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
    api<Options>("options", intent)
      .then((o) => {
        if (intent.task) o.tools = o.tools.filter(t => ["codex","claude","opencode"].includes(t.name));
        setOptions(o);
        setName(intent.resume ? intent.session!.split(":")[0] : o.tools.find((t) => t.installed)?.name || "");
        setDirectory((d) => (intent.session ? o.directory : d || o.directory));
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
        if (busy) return;
        setBusy(true);
        setError("");
        const ids: string[] = [];
        let target = room;
        try {
          if (count > 1 && !target) {
            const result = await api<{key:string}>("comms", {op:"create", name:"Team · " + new Date().toLocaleTimeString()});
            target = result.key;
            setRoom(target);
          }
          for (let i = 0; i < count; i++) {
            const row = await api<Row>("start", { ...intent, room:roles.length ? "" : target, name, directory, model:model.trim(), team:roles, isolate });
            ids.push(row.id);
          }
          if (count > 1 && brief.trim()) {
            await api("comms", {op:"send", room:target, text:brief.trim()});
          }
          started(ids);
          if (intent.task) window.dispatchEvent(new Event("tasks-updated"));
          try {
            localStorage.setItem("canvas.cwd", directory);
          } catch {
            /* Storage may be disabled. */
          }
        } catch (e) {
          if (ids.length) {
            setCount(1);
            setError(`Started ${ids.length} of ${count}. Check Terminals before retrying. The room brief is unconfirmed. ` + (e as Error).message);
          } else setError((e as Error).message);
          setBusy(false);
        }
      }}
    >
      <header>
        {intent.task ? "Start task" : intent.resume ? "Resume session" : "New agent"}
        <button type="button" aria-label="Cancel" onClick={close}>
          ×
        </button>
      </header>
      {intent.task && <div style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{intent.brief}
        <p>Sent as a local command-line argument. Only launch trusted agents.</p>
        {options && !name && <small>Install Codex, Claude Code or OpenCode to start a task.</small>}
      </div>}
      {options ? (
        <>
          {intent.resume ? (
            <p>
              {intent.session} · {directory}
              <br />
              Close any other terminal running this session before resuming it here.
            </p>
          ) : (
            <>
              {presets.map((p, i) => (
                <div key={i}>
                  <button
                    type="button"
                    disabled={!options.tools.some((t) => t.name === p.name && t.installed)}
                    onClick={() => {
                      setName(p.name);
                      setDirectory(p.directory);
                      setModel(p.model);
                      setFolder(undefined);
                    }}
                  >
                    {p.name} · {p.directory} · {p.model || "default"}
                  </button>
                  <button
                    type="button"
                    aria-label="Remove preset"
                    onClick={() => persist(presets.filter((_, j) => i !== j))}
                  >
                    ×
                  </button>
                </div>
              ))}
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
              <button
                type="button"
                disabled={!directory || !name}
                onClick={() =>
                  persist(
                    [
                      { name, directory, model },
                      ...presets.filter(
                        (p) => p.name !== name || p.directory !== directory || p.model !== model,
                      ),
                    ].slice(0, 12),
                  )
                }
              >
                Save preset locally
              </button>
            </>
          )}
          {intent.task && <TeamSetup lead={name} setLead={v=>{setName(v);setModel("");}} roles={roles} setRoles={setRoles}
            tools={options.tools} isolate={isolate} setIsolate={setIsolate}/>}
          {!roles.length && <label>
            Comms
            <select
              value={room}
              onChange={async (e) => {
                const key = e.target.value;
                if (key !== "new") return setRoom(key);
                const title = prompt("Room name");
                if (title)
                  try {
                    const result = await api<{ key: string }>("comms", { op: "create", name: title });
                    setRoom(result.key);
                  } catch (e) {
                    setError((e as Error).message);
                  }
              }}
            >
              <option value="">None</option>
              {room && !rooms.some((r) => r.id === room) && <option value={room}>New room</option>}
              {rooms.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} · {r.members.length}
                </option>
              ))}
              <option value="new">+ Create room</option>
            </select>
            {!room && count === 1 && <small>Comms is available if you join a room later. No room data is shared now.</small>}
            {room && (
              <small>
                {name === "hermes"
                  ? "Shares activity and provides a local Comms command for Hermes."
                  : "Shares activity and enables Comms tools via MCP."}
              </small>
            )}
          </label>}
          {!intent.resume && !intent.task && <label>
            Agents to launch
            <select value={count} disabled={busy} onChange={e => setCount(Number(e.target.value))}>
              <option value={1}>One agent</option>
              {[2,3,4].map(n => <option key={n} value={n}>{n} agents in one room</option>)}
            </select>
          </label>}
          {count > 1 && <label>
            Shared brief (optional)
            <textarea value={brief} rows={3} maxLength={1500} disabled={busy}
              onChange={e => setBrief(e.target.value)} placeholder="Describe the task and split responsibilities"/>
            <small>{room ? "Everyone in this room can read the brief." : "Creates a new Comms room."} Opens {count} terminals with the same settings. Ask agents to read Comms to pick up the brief. Verify the terminal before sending input as concurrent sessions can be hard to match.</small>
          </label>}
          <small>
            {name
              ? "Uses your local credentials and harness permissions. Choose a trusted folder."
              : "No supported terminal harness found on PATH."}
          </small>
          {count > 1 && rooms.some(r => r.id === room && r.paused) && <small role="alert">Resume sharing or select another room.</small>}
          <button className="launch-button" disabled={!name || busy || (count > 1 && rooms.some(r => r.id === room && r.paused))}>
            {roles.length ? "Launch lead ↗" : intent.resume ? "Resume session ↗" : count > 1 ? `Launch ${count} agents ↗` : "Launch agent ↗"}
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
            win.style.top =
              Math.max(0, Math.min(area.clientHeight - win.offsetHeight, ev.clientY - y)) + "px";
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

function terminalCard(row: Row, state: State, last: number, openTerminal: () => void): CanvasSession {
  const waiting = state.label === "Needs you";
  return {
    id: row.session || "terminal:" + row.id,
    openTerminal,
    terminalId: row.id,
    terminalCursor: row.cursor,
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
      reason: waiting ? "input_requested" : state.label === "Working" ? "terminal_working" : "terminal",
      at: last ? new Date(last).toISOString() : row.started,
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
  rooms,
  sessions,
  onCards,
}: {
  sessions: CanvasSession[];
  rooms: import("./Comms").Room[];
  onCards: (cards: CanvasSession[]) => void;
}) {
  const panels = useRef(new Map<string, Panel>());
  const [rows, setRows] = useState<Row[]>([]);
  const [states, setStates] = useState<Record<string, State>>({});
  const openKey = "workspace.terminals." + location.pathname;
  const [open, setOpen] = useState<string[]>(()=>{
    try {
      const ids = JSON.parse(localStorage.getItem(openKey) || "[]");
      return Array.isArray(ids) ? ids.filter(id=>typeof id==="string") : [];
    } catch { return []; }
  });
  useEffect(()=>{
    try { localStorage.setItem(openKey,JSON.stringify(open)); } catch { /* Storage is optional. */ }
  },[open,openKey]);
  const [launcher, setLauncher] = useState<Launch | null>(null);
  useEffect(() => {
    if (location.search === "?launch") {
      history.replaceState(null, "", location.pathname);
      pending = {};
    }
    const receive = () => {
      if (pending) {
        setLauncher(pending);
        pending = undefined;
      }
    };
    receive();
    window.addEventListener("agent-launch", receive);
    return () => window.removeEventListener("agent-launch", receive);
  }, []);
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
            p.last = Date.parse(row.last_output || row.started);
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
        const key = JSON.stringify(running.map((r) => [r.id, r.session, next[r.id], r.cursor]));
        if (signature !== key) {
          signature = key;
          onCards(running.map((r) => terminalCard(r, next[r.id], map.get(r.id)!.last, () => show(r.id))));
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
        <button className="launch-button" onClick={() => setLauncher(launcher ? null : {})}>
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
            rooms={rooms}
            key={launcher.task || launcher.session + ":" + launcher.room}
            intent={launcher}
            sessions={sessions}
            close={() => setLauncher(null)}
            started={(ids) => {
              setLauncher(null);
              if (ids.length > 1) setTiled(true);
              ids.forEach(show);
            }}
          />
        )}
      </div>
    </>
  );
}
