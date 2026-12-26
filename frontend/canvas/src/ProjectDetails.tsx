import { useMemo, useState } from "react";
import { matchesSession, searchTerms } from "./search";
import { Rows, cost, pricing, group, type RowsProps } from "./SessionRows";
import type { CanvasSession as Session } from "./types";

const monthFormat = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short" });

export function MonthlySpending({ rows }: { rows: Session[] }) {
  const [open, setOpen] = useState(false);
  const months = useMemo(() => {
    if (!open) return [];
    const groups = group(rows, (s) => {
      const d = new Date(s.created_at || "");
      return Number.isFinite(+d) ? String(d.getFullYear() * 12 + d.getMonth()) : "";
    });
    return groups.sort(([a], [b]) => Number(b) - Number(a));
  }, [open, rows]);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Monthly spending by session start</summary>
      {months.map(([k, list]) => (
        <p key={k}>
          {k ? monthFormat.format(new Date(list[0].created_at!)) : "Undated"} · {cost(list)}
        </p>
      ))}
    </details>
  );
}

export function ProjectOverview({ rows }: { rows: Session[] }) {
  const { tokens, requests, models, price } = useMemo(() => {
    const volume = (list: Session[]) => list.reduce((n, s) => n + s.total_tokens, 0);
    const models = group(rows, (s) => s.model || s.source_label)
      .map(([name, list]) => ({ name, list, tokens: volume(list) }))
      .sort((a, b) => b.tokens - a.tokens);
    return {
      tokens: volume(rows),
      requests: rows.reduce((n, s) => n + s.requests, 0),
      models,
      price: pricing(rows),
    };
  }, [rows]);
  const display = models.slice(0, 4).map(({ name, tokens }) => ({ name, tokens }));
  if (models.length > 4) {
    display.push({
      name: "Other models",
      tokens: tokens - display.reduce((n, m) => n + m.tokens, 0),
    });
  }
  return (
    <>
      <dl className="ws-metrics">
        <div>
          <dt>Sessions</dt>
          <dd>{rows.length.toLocaleString()}</dd>
        </div>
        <div>
          <dt>Requests</dt>
          <dd>{requests.toLocaleString()}</dd>
        </div>
        <div>
          <dt>Tokens</dt>
          <dd>{tokens.toLocaleString()}</dd>
        </div>
        <div>
          <dt>{price.basis === "Est." ? "Estimated cost" : price.basis ? "Recorded cost" : "Cost"}</dt>
          <dd>
            {price.value}
            {price.partial && <small>Partial pricing</small>}
          </dd>
        </div>
      </dl>
      {tokens > 0 && (
        <div className="ws-mix">
          <h3>Tokens by model</h3>
          <div className="ws-stack" aria-hidden="true">
            {display.map((item, i) => (
              <span key={i} style={{ flex: item.tokens }} />
            ))}
          </div>
          <div className="ws-legend">
            {display.map((item, i) => (
              <span key={i} title={item.tokens.toLocaleString() + " tokens"}>
                {item.name}{" "}
                <b>
                  {((item.tokens / tokens) * 100).toLocaleString(undefined, { maximumFractionDigits: 1 })}%
                </b>
              </span>
            ))}
          </div>
        </div>
      )}
      <details>
        <summary>Model costs</summary>
        {models.map(({ name, list }) => (
          <p key={name}>
            {name} · {list.length} sessions · {cost(list)}
          </p>
        ))}
      </details>
    </>
  );
}

export function ProjectHistory({ rows, inspect }: RowsProps) {
  const [query, search] = useState("");
  const [sort, order] = useState("recent");
  const [limit, more] = useState(20);
  const matches = useMemo(() => {
    const terms = searchTerms(query);
    const items = terms.length ? rows.filter((s) => matchesSession(s, terms)) : rows;
    if (sort === "recent") return items;
    return [...items].sort((a, b) =>
      sort === "tokens" ? b.total_tokens - a.total_tokens : (b.cost_usd ?? -1) - (a.cost_usd ?? -1),
    );
  }, [rows, query, sort]);
  return (
    <div className="ws-history">
      <h3>
        Sessions <small>{matches.length.toLocaleString()}</small>
      </h3>
      <div className="ws-head">
        <input
          type="search"
          value={query}
          aria-label="Search project sessions"
          placeholder="Search by title, agent, model or status"
          onChange={(e) => {
            search(e.target.value);
            more(20);
          }}
        />
        <select
          aria-label="Sort project sessions"
          value={sort}
          onChange={(e) => {
            order(e.target.value);
            more(20);
          }}
        >
          <option value="recent">Most recent</option>
          <option value="cost">Highest cost</option>
          <option value="tokens">Most tokens</option>
        </select>
      </div>
      {matches.length === 0 && (
        <p>
          No matching sessions. <button onClick={() => search("")}>Clear search</button>
        </p>
      )}
      <Rows key={query + sort} rows={matches.slice(0, limit)} inspect={inspect} showTokens />
      {matches.length > limit && <button onClick={() => more(limit + 20)}>Show more sessions</button>}
    </div>
  );
}
