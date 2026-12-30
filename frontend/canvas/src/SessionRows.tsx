import { useState } from "react";
import { ContextMeter } from "./ActivityReport";
import { attention } from "./tree";
import type { CanvasSession as Session } from "./types";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export const running = (s: Session) => ["working", "repeating"].includes(s.status.state);
const stamp = (s: Session) => s.updated_at || s.created_at || "";
export const recent = (a: Session, b: Session) => stamp(b).localeCompare(stamp(a));
export function pricing(rows: Session[]) {
  let recorded = true,
    priced = 0,
    total = 0;
  for (const row of rows) {
    if (row.cost_usd == null) continue;
    total += row.cost_usd;
    priced++;
    if (row.cost_basis !== "recorded") recorded = false;
  }
  return {
    basis: !priced ? "" : recorded ? "Recorded" : "Est.",
    value: priced ? money.format(total) : rows.length ? "Unpriced" : "—",
    partial: priced > 0 && priced < rows.length,
  };
}
export function cost(rows: Session[]) {
  const { basis, value, partial } = pricing(rows);
  return (basis ? basis + " " : "") + value + (partial ? " (partial)" : "");
}
export function group(rows: Session[], key: (s: Session) => string) {
  const groups = new Map<string, Session[]>();
  for (const row of rows) {
    const k = key(row);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k)!.push(row);
  }
  return [...groups];
}
export type RowsProps = { rows: Session[]; showTokens?: boolean; inspect: (id: string) => void };
export function Rows({ rows, inspect, showTokens }: RowsProps) {
  const [top, setTop] = useState(0);
  if (rows.length <= 40) return <RowButtons showTokens={showTokens} rows={rows} inspect={inspect} />;
  const start = Math.max(0, Math.min(rows.length - 12, Math.floor(top / 76) - 3));
  return (
    <div
      className="ws-virtual"
      role="region"
      aria-label="Scrollable sessions"
      tabIndex={0}
      onScroll={(event) => setTop(event.currentTarget.scrollTop)}
    >
      <div style={{ height: rows.length * 76, paddingTop: start * 76 }}>
        <RowButtons showTokens={showTokens} rows={rows.slice(start, start + 12)} inspect={inspect} />
      </div>
    </div>
  );
}
export function RowButtons({ rows, inspect, showTokens }: RowsProps) {
  return (
    <>
      {rows.map((s) => (
        <button className="ws-row" key={s.id} onClick={() => inspect(s.id)}>
          <span>
            <b>{s.title}</b>
            <ContextMeter session={s} />
            <small>
              {showTokens ? s.total_tokens.toLocaleString() + " tokens" : s.project_name} ·{" "}
              {s.source_label}{s.model && s.model !== s.source_label && " · " + s.model} {stamp(s) && " · " + new Date(stamp(s)).toLocaleString()}
            </small>
          </span>
          <span>
            {cost([s])}
            <small className={"ws-" + s.status.state}>{attention(s) || s.status.state}</small>
          </span>
        </button>
      ))}
    </>
  );
}
export function AgentRows({ rows, inspect, board }: RowsProps & { board: boolean }) {
  const sections = board
    ? ["waiting", "repeating", "failed", "working", "unknown", "done"].map(
        (k) => [k, rows.filter((s) => s.status.state === k)] as const,
      )
    : group(rows, (s) => s.project_key);
  return (
    <div className={"ws agent-rows " + (board ? "ws-board" : "")}>
      {sections.map(([key, list]) => {
        if (!list.length) return null;
        const done = board ? [] : list.filter((s) => s.status.state === "done");
        return (
          <section key={key}>
            <h3>
              <span>
                {board
                  ? key === "waiting"
                    ? "Needs input"
                    : key === "done"
                    ? "Turn ended"
                    : key
                  : list[0].project_name}
              </span>
              <small>{list.length}</small>
              <small>{cost(list)}</small>
            </h3>
            <Rows
              rows={done.length ? list.filter((s) => s.status.state !== "done") : list}
              inspect={inspect}
            />
            {!!done.length && (
              <details open>
                <summary>Completed ({done.length})</summary>
                <Rows rows={done} inspect={inspect} />
              </details>
            )}
          </section>
        );
      })}
    </div>
  );
}
