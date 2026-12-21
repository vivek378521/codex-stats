import { useEffect, useState } from "react";

type Connection = { state: string; turn?: string; error?: string };

async function request(id: string, turn?: string, text?: string): Promise<Connection> {
  const response = await fetch("codex-control", {
    method: "POST",
    headers: { "X-Canvas": "codex-control" },
    body: JSON.stringify({ id, action: turn ? "steer" : "status", turn, text }),
  });
  if (!response.ok) throw new Error();
  return response.json();
}

export function CodexControl({ id }: { id: string }) {
  const [connection, setConnection] = useState<Connection>({ state: "checking" });
  const [draft, setDraft] = useState({ text: "", turn: "" });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function refresh() {
      const result = await request(id).catch(() => ({state:"external"}));
      if (stopped) return;
      setConnection(result);
      timer = window.setTimeout(refresh, result.state === "active" ? 4000 : 10000);
    }
    refresh();
    return () => { stopped = true; clearTimeout(timer); };
  }, [id]);

  const active = connection.state === "active" && !!connection.turn;
  const stale = !!draft.text && draft.turn !== connection.turn;
  const labels: Record<string,string> = {
    checking: "Checking local Codex connection…",
    active: "Connected · Turn in progress",
    idle: "Connected · Idle. Steering is available during a turn.",
  };
  return <form className="codex-control" onSubmit={async event => {
    event.preventDefault();
    if (!active || stale || busy || !draft.text.trim()) return;
    setBusy(true);
    try {
      const result = await request(id, draft.turn, draft.text.trim());
      if (result.state === "accepted") {
        setDraft({text:"",turn:""});
        setNotice("Instruction accepted by Codex.");
      } else setNotice(result.error || "Check the conversation before retrying.");
    } catch {
      setNotice("Delivery unconfirmed. Check the conversation before retrying.");
    } finally { setBusy(false); }
  }}>
    <strong>{labels[connection.state] || "Read-only · No connection to this Codex thread"}</strong>
    {(active || draft.text) && <>
      <textarea aria-label="Steer Codex" placeholder="Add an instruction to this turn…" rows={2}
        maxLength={16000} readOnly={busy || stale} value={draft.text}
        onChange={event => {setDraft({text:event.target.value,turn:connection.turn || ""});setNotice("");}} />
      {stale ? <div>Turn changed. Your draft wasn’t sent to the new turn.{" "}
        <button type="button" disabled={busy} onClick={()=>setDraft({text:"",turn:""})}>Clear draft</button>
      </div> : <button disabled={busy || !active || !draft.text.trim()}>{busy ? "Sending…" : "Send instruction"}</button>}
    </>}
    {notice && <span role="status">{notice}</span>}
  </form>;
}
