import { IconButton } from "./IconButton";
import { useLayoutEffect, useCallback, useEffect, useRef, useState } from "react";
import { api, canResume, requestLaunch } from "./Terminals";
import type { CanvasSession } from "./types";

type Member = {
  id: string;
  session: string;
  title: string;
  activity: string;
  harness: string;
  status: string;
  task?: string;
  files?: string;
  checked?: number;
  state: string;
};
type Message = { retrieved?: string[]; seq: number; at: number; sender: string; to: string; text: string };
export type Room = {
  overlaps: string[];
  id: string;
  name: string;
  paused: boolean;
  members: Member[];
  messages: Message[];
};

const promptText =
  "Use comms_read to check this room. Summarize what each other session is working on and flag any overlap with your task.";
const time = (at: number) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function roomStatus(room: Room) {
  if (room.paused) return "Paused";
  if (!room.members.length) return "Empty";
  const connected = room.members.filter((m) => m.state === "Connected").length;
  if (connected) return connected + " connected";
  if (room.members.some((m) => m.state === "Local command")) return "Local command";
  if (room.members.some((m) => m.state === "Awaiting MCP")) return "Connecting";
  return "Observe only";
}

function CheckPrompt() {
  const [result, setResult] = useState("");
  useEffect(() => {
    if (result !== "Copied") return;
    const timer = setTimeout(() => setResult(""), 2500);
    return () => clearTimeout(timer);
  }, [result]);
  return (
    <div className="comms-check">
      <small>Paste this prompt into an agent’s terminal to check who it can see.</small>
      <button
        title={promptText}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(promptText);
            setResult("Copied");
          } catch {
            setResult("manual");
          }
        }}
      >
        {result === "Copied" ? "Copied" : "Copy check-in prompt"}
      </button>
      {result === "manual" && (
        <textarea
          aria-label="Check-in prompt"
          readOnly
          onFocus={(e) => e.target.select()}
          value={promptText}
        />
      )}
    </div>
  );
}

export function useComms(live: boolean) {
  const [rooms, setRooms] = useState<Room[]>([]);
  const [panel, open] = useState<string | null>(null);
  const [member, choose] = useState("");
  const [error, fail] = useState("");
  const [seen, mark] = useState<Record<string, number>>({});
  const serial = useRef(0);
  const update = useCallback(async (op = "list", options: object = {}) => {
    const seq = ++serial.current;
    try {
      const data = await api<{ rooms: Room[]; key: string }>("comms", { op, ...options });
      if (seq === serial.current)
        setRooms((old) => (JSON.stringify(old) === JSON.stringify(data.rooms) ? old : data.rooms));
      if (op !== "list") fail("");
      return data.key;
    } catch (e) {
      if (op !== "list" || seq === serial.current) fail((e as Error).message);
    }
  }, []);
  useEffect(() => {
    if (!live) return;
    void update();
    const timer = setInterval(() => void update(), 2000);
    return () => clearInterval(timer);
  }, [live, update]);
  const room = rooms.find((r) => r.id === panel);
  const last = room?.messages.at(-1)?.seq;
  useEffect(() => {
    if (panel && last) mark((old) => ({ ...old, [panel]: last }));
  }, [panel, last]);
  function show(id = "", session = "") {
    choose(session);
    open(id);
  }
  function unread(r: Room) {
    return r.messages.filter((m) => m.seq > (seen[r.id] || 0)).length;
  }
  return { rooms, room, panel, open, show, member, update, error, unread, fail };
}

export function RoomActions({ room }: { room: Room }) {
  return (
    <IconButton icon="more"
      className="room-actions nodrag"
      aria-label={"Room actions for " + room.name}
      title="Room actions"
      onClick={(e) => {
        e.stopPropagation();
        window.dispatchEvent(
          new CustomEvent("room-actions", { detail: { id: room.id, button: e.currentTarget } }),
        );
      }} />
  );
}

export function RoomMenu({ comms: c }: { comms: ReturnType<typeof useComms> }) {
  const [anchor, setAnchor] = useState<{ id: string; button: HTMLButtonElement } | null>(null);
  const menu = useRef<HTMLDivElement>(null);
  const room = c.rooms.find((r) => r.id === anchor?.id);
  useEffect(() => {
    const show = (e: Event) => setAnchor((e as CustomEvent).detail);
    window.addEventListener("room-actions", show);
    return () => window.removeEventListener("room-actions", show);
  }, []);
  useLayoutEffect(() => {
    const node = menu.current;
    if (!node || !anchor) return;
    const box = anchor.button.getBoundingClientRect();
    node.showPopover();
    node.style.left = Math.max(8, Math.min(box.right, window.innerWidth - 8) - node.offsetWidth) + "px";
    node.style.top = Math.max(8, Math.min(box.bottom + 5, window.innerHeight - node.offsetHeight - 8)) + "px";
    node.querySelector("button")?.focus();
  }, [anchor, room?.id]);
  if (!room || !anchor) return null;
  async function run(op: string) {
    if (!room || !anchor) return;
    menu.current?.hidePopover();
    anchor.button.focus();
    const name = op === "rename" ? prompt("Room name", room.name) : undefined;
    if (op === "rename" && (name == null || name === room.name)) return;
    if (
      op === "clear" &&
      !confirm(
        "Remove all members from " +
          room.name +
          "? Agents keep running. The room and its messages will stay.",
      )
    )
      return;
    if (op === "delete" && !confirm("Delete " + room.name + " and its messages? Agents will keep running."))
      return;
    const result = await c.update(op, { room: room.id, name });
    if (result === undefined) c.show(room.id);
    else if (op === "delete" && c.panel === room.id) c.show();
  }
  return (
    <div
      ref={menu}
      popover="auto"
      className="room-menu"
      aria-label="Room actions"
      role="group"
      onToggle={(e) => {
        if (e.newState === "closed") setAnchor(null);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          menu.current?.hidePopover();
          anchor.button.focus();
        }
      }}
    >
      <button onClick={() => run("rename")}>Rename room</button>
      <button onClick={() => run("pause")}>{room.paused ? "Resume sharing" : "Pause sharing"}</button>
      <button disabled={!room.members.length} onClick={() => run("clear")}>
        Remove all members
      </button>
      <button className="room-danger" onClick={() => run("delete")}>
        Delete room
      </button>
    </div>
  );
}

export function CommsPanel({
  comms: c,
  sessions,
}: {
  comms: ReturnType<typeof useComms>;
  sessions: CanvasSession[];
}) {
  const { room: r, member, update, show } = c;
  const [sending, setSending] = useState(false);
  const [text, setText] = useState("");
  const [to, target] = useState("");
  const [name, setName] = useState("");
  const [search, filter] = useState("");
  const log = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [r?.messages.length, r?.messages.at(-1)?.seq]);
  const label = (id: string) => r?.members.find((m) => m.id === id)?.title || id;
  const current = c.rooms.find((x) => x.members.some((m) => m.session === member));
  const move = async (id: string, room: string) => {
    if ((await update("move", { member: id, room })) !== undefined) show(room);
  };
  const launch = () => {
    c.open(null);
    requestLaunch("", false, r!.id);
  };
  const recipients = r?.members.filter((m) => m.state !== "Observe only") ?? [];
  const missing = !!to && !recipients.some((m) => m.id === to);
  const candidates = sessions.filter(
    (s) =>
      !c.rooms.some((x) => x.members.some((m) => m.session === s.id)) &&
      (s.title + " " + s.project_name + " " + s.source_label).toLowerCase().includes(search.toLowerCase()),
  );
  return (
    <aside className="comms-panel" aria-label="Comms">
      <header>
        {r && (
          <IconButton icon="previous" aria-label="All rooms" onClick={() => show()} />
        )}
        <strong>{r?.name || "Comms"}</strong>
        {r && <RoomActions room={r} />}
        <IconButton icon="close"
          aria-label="Close Comms"
          onClick={() => {
            c.open(null);
            c.fail("");
          }} />
      </header>
      {c.error && <div role="alert">{c.error}</div>}
      {!r ? (
        <>
          {member && <b>{sessions.find((s) => s.id === member)?.title}</b>}
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const key = await update("create", { name, member });
              if (key) show(key);
            }}
          >
            <input
              autoFocus
              placeholder="Room name"
              aria-label="Room name"
              required
              maxLength={48}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <button className="primary">Create Comms</button>
          </form>
          <small>
            Rooms last until the live server stops. Members share titles, latest actions and room updates.
            Only launch trusted agents together.
          </small>
          {current && (
            <button onClick={() => move(current.members.find((m) => m.session === member)!.id, "")}>
              Leave {current.name}
            </button>
          )}
          {c.rooms.map((x) => (
            <button
              className="comms-room-row"
              key={x.id}
              onClick={() => (member && current !== x ? move(member, x.id) : show(x.id))}
            >
              {member && current !== x ? "Join " : ""}
              <strong>{x.name}</strong>
              <small>
                {roomStatus(x)} · {x.members.length} {x.members.length === 1 ? "member" : "members"}{" "}
                {c.unread(x) > 0 && " · " + c.unread(x) + " new"}
              </small>
            </button>
          ))}
        </>
      ) : (
        <>
          <div className="comms-line">
            <button className="primary" onClick={launch}>
              + New agent
            </button>
            <button onClick={() => update("pause", { room: r.id })}>
              {r.paused ? "Resume sharing" : "Pause sharing"}
            </button>
          </div>
          <div className="comms-summary" role="status">
            <strong>{roomStatus(r)}</strong>
            <small>
              {r.paused
                ? "Agents cannot read or post until you resume sharing."
                : !r.members.length
                ? "Launch an agent or drag a session into this room."
                : !recipients.length
                ? "No agent can read messages yet. Launch a new agent or resume an eligible session here."
                : "Agents check messages when they call Comms. Posting here won’t interrupt them."}
            </small>
          </div>
          <details open={!r.members.length || undefined}>
            <summary>Add existing session</summary>
            <input
              placeholder="Find a session"
              aria-label="Find a session"
              value={search}
              onChange={(e) => filter(e.target.value)}
            />
            {!candidates.length && <small>No matching sessions available</small>}
            {candidates.slice(0, 12).map((s) => (
              <button key={s.id} onClick={() => move(s.id, r.id)}>
                + {s.source_label} · {s.title}
              </button>
            ))}
          </details>
          <b>Activity · {r.members.length}</b>
          {r.overlaps.length > 0 && <strong role="alert">Shared files · {r.overlaps.join(", ")}</strong>}
          <div className="comms-members">
            {r.members.map((m) => (
              <div className="comms-member" key={m.id}>
                <button className="comms-leave" onClick={() => update("move", { member: m.id, room: "" })}>
                  Leave
                </button>
                <strong>{m.title}</strong>
                <small>
                  <span className="comms-state" data-state={m.state}>
                    {m.state}
                  </span>{" "}
                  · {m.harness}
                  {m.status !== "unknown" && " · " + m.status}
                  {m.checked && " · Last check " + time(m.checked)}
                </small>
                {m.task || (m.activity !== "Not recorded" && m.activity)}
                {m.files && <small>{m.files}</small>}
                {m.state === "Observe only" && canResume(sessions.find((s) => s.id === m.session)) && (
                  <div className="comms-line">
                    <button
                      onClick={() => {
                        c.open(null);
                        requestLaunch(m.session, true, r.id);
                      }}
                    >
                      Resume in room
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
          {!!recipients.length && !r.paused && <CheckPrompt />}
          <b>Messages · {r.messages.length}</b>
          <div className="comms-log" role="log" aria-label="Room messages" ref={log}>
            {!r.messages.length && <small>No messages yet</small>}
            {r.messages.map((m) => (
              <article key={m.seq} className={m.sender === "You" ? "is-mine" : ""}>
                <small>
                  {label(m.sender)} {m.to && "→ " + label(m.to)} · {time(m.at)}
                </small>
                {m.text}
                {m.sender === "You" && (
                  <small title={m.retrieved?.map(label).join(", ")}>
                    {m.retrieved?.length
                      ? "Retrieved by " +
                        m.retrieved.length +
                        (m.retrieved.length === 1 ? " agent" : " agents")
                      : "Not retrieved yet"}
                  </small>
                )}
              </article>
            ))}
          </div>
          <select aria-label="Recipient" value={to} onChange={(e) => target(e.target.value)}>
            <option value="">Everyone</option>
            {missing && (
              <option disabled value={to}>
                Recipient unavailable · select another
              </option>
            )}
            {recipients.map((m) => (
              <option key={m.id} value={m.id}>
                @{m.title} · {m.id.slice(-6)}
              </option>
            ))}
          </select>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (sending || missing || !text.trim() || r.paused) return;
              setSending(true);
              if ((await update("send", { room: r.id, text, to })) !== undefined) setText("");
              setSending(false);
            }}
          >
            <input
              disabled={r.paused || sending}
              placeholder={r.paused ? "Sharing paused" : "Write a message"}
              maxLength={1500}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <button className="primary" disabled={r.paused || sending || missing || !text.trim()}>
              Send
            </button>
          </form>
          <button
            className="comms-delete"
            onClick={async () => {
              if (
                confirm("Delete this room and its messages? Agents will keep running.") &&
                (await update("delete", { room: r.id })) !== undefined
              )
                show();
            }}
          >
            Delete room
          </button>
        </>
      )}
    </aside>
  );
}
