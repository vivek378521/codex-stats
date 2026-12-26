import { useEffect, useMemo, useState } from "react";
import type { CanvasSession as Session, CanvasSnapshot } from "./types";

type Props = { rows: Session[]; inspect: (id: string) => void; now: string };
const fmt = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const tokens = (list: Session[]) => list.reduce((n, s) => n + s.total_tokens, 0);
const spend = (list: Session[]) => list.reduce((n, s) => n + (s.cost_usd ?? 0), 0);
const priced = (list: Session[]) => list.length > 0 && list.every((s) => s.cost_usd != null);
function since(date: Date, days: number) {
  const d = new Date(date);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - days);
  return +d;
}
function between(rows: Session[], start: number, end: number) {
  return rows.filter((s) => {
    const t = Date.parse(s.created_at || "");
    return t >= start && t < end;
  });
}
function leaders(rows: Session[], key: (s: Session) => string, value: (s: Session) => number) {
  const map = new Map<string, number>();
  for (const s of rows) map.set(key(s), (map.get(key(s)) || 0) + value(s));
  return [...map].sort((a, b) => b[1] - a[1]);
}

export function dailySummary(rows: Session[], now: string) {
  const end = new Date(now);
  const start = since(end, 0);
  const today = between(rows, start, since(end, -1));
  if (!today.length) return "";
  const prior = between(rows, since(end, 1), start);
  const count = new Set(today.map((s) => s.project_key)).size;
  const text = [
    `Today's sessions used ${tokens(today).toLocaleString()} tokens across ${count} project${
      count === 1 ? "" : "s"
    }.`,
  ];
  if (priced(today) && priced(prior) && spend(prior) > 0) {
    const change = Math.round(100 * (spend(today) / spend(prior) - 1));
    if (change)
      text.push(
        `Estimated spend is ${Math.abs(change)}% ${change > 0 ? "above" : "below"} yesterday’s total.`,
      );
  }
  if (count > 1 && tokens(today) > 0)
    text.push(
      leaders(
        today,
        (s) => s.project_name,
        (s) => s.total_tokens,
      )[0][0] + " used the most tokens.",
    );
  return text.join(" ");
}

export function ContextMeter({ session: s }: { session: Session }) {
  if (!s.compactions && !(s.context_limit && s.context_used)) return null;
  return (
    <small className="context-meter">
      {s.context_limit && s.context_used ? (
        <span
          title={
            s.context_used.toLocaleString() +
            " / " +
            s.context_limit.toLocaleString() +
            " input tokens at the last measurement"
          }
        >
          Last context · {Math.round((s.context_used * 100) / s.context_limit)}%{" "}
          <meter min={0} max={s.context_limit} value={s.context_used} />
        </span>
      ) : null}
      {!!s.compactions && (
        <span>
          {" "}
          · {s.compactions} compaction{s.compactions === 1 ? "" : "s"}
        </span>
      )}
    </small>
  );
}

export function Recommendations({ rows, inspect, now }: Props) {
  const week = between(rows, since(new Date(now), 6), since(new Date(now), -1));
  const heavy = week.reduce<Session | undefined>(
    (a, b) => (!a || a.total_tokens < b.total_tokens ? b : a),
    undefined,
  );
  const errors = week.filter((s) => s.tool_errors >= 3).sort((a, b) => b.tool_errors - a.tool_errors)[0];
  const full = rows.find(
    (s) =>
      s.status.state === "working" &&
      s.context_used &&
      s.context_limit &&
      s.context_used / s.context_limit >= 0.85,
  );
  const advice: [Session, string][] = [];
  const highest = week.reduce<Session | undefined>(
    (a,b) => !a || (b.cost_usd ?? 0) > (a.cost_usd ?? 0) ? b : a, undefined,
  );
  if (highest?.cost_usd && week.length > 1 && priced(week) && highest.cost_usd >= spend(week) * 0.25) {
    advice.push([highest, `One session accounted for ${Math.round(100 * highest.cost_usd / spend(week))}% of estimated spend (${fmt.format(highest.cost_usd)}). Inspect session.`]);
  }
  if (full) advice.push([full, "Context above 85%. Review before starting another task."]);
  if (errors) advice.push([errors, `${errors.tool_errors} tool errors. Check for repeated failures.`]);
  if (heavy && week.length >= 3 && heavy.total_tokens > (3 * tokens(week)) / week.length)
    advice.push([heavy, "Over 3× the seven-day average tokens per session. Inspect usage."]);
  const models = leaders(
    week,
    (s) => s.model || s.source_label,
    (s) => s.cost_usd || 0,
  );
  const reuse = new Map<string, { read: number; total: number; sample: Session }>();
  for (const s of week) {
    if (!s.input_tokens || s.cached_input_tokens == null) continue;
    const r = reuse.get(s.project_key) ?? { read: 0, total: 0, sample: s };
    r.read += s.cached_input_tokens;
    r.total += s.input_tokens;
    if (s.input_tokens > (r.sample.input_tokens ?? 0)) r.sample = s;
    reuse.set(s.project_key, r);
  }
  const low = [...reuse.values()]
    .filter((r) => r.total >= 100000 && r.read / r.total < 0.2)
    .sort((a, b) => b.total - a.total)[0];
  if (low)
    advice.push([
      low.sample,
      `${Math.round((low.read * 100) / low.total)}% cache reuse. Review repeated inputs.`,
    ]);
  const model = models.length > 1 && priced(week) && models[0][1] > 0 ? models[0] : null;
  if (!advice.length && !model) return null;
  return (
    <details>
      <summary>Usage recommendations · last 7 days</summary>
      {advice.map(([s, label]) => (
        <button className="ws-row" key={label} onClick={() => inspect(s.id)}>
          {s.project_name} · {label} ›
        </button>
      ))}
      {model && (
        <button
          className="ws-row"
          onClick={() => {
            document.querySelector<HTMLButtonElement>('[data-view-button="visual"]')?.click();
            document.querySelector<HTMLButtonElement>("[data-insights]")?.click();
            for (const [id, value] of [
              ["period", "7"],
              ["group", "model"],
              ["workspace", ""],
            ]) {
              const item = document.getElementById(id) as HTMLSelectElement | null;
              if (item) {
                item.value = value;
                item.dispatchEvent(new Event("change"));
              }
            }
          }}
        >
          {model[0]} leads estimated spend at {fmt.format(model[1])}. Compare models ›
        </button>
      )}
    </details>
  );
}

// Bucket only observed requests. Session lifetimes may include idle periods.
function timeline(rows: Session[], date: Date) {
  const start = since(date, 0),
    end = since(date, -1);
  const lanes = new Map<string, Map<number, Session[]>>();
  for (const s of rows) {
    for (const stamp of s.request_times || []) {
      if (stamp === null || stamp * 1000 < start || stamp * 1000 >= end) continue;
      const d = new Date(stamp * 1000);
      const bucket = d.getHours() * 4 + Math.floor(d.getMinutes() / 15);
      const lane = lanes.get(s.source_label) ?? new Map<number, Session[]>();
      lanes.set(s.source_label, lane);
      const list = lane.get(bucket) ?? [];
      list.push(s);
      lane.set(bucket, list);
    }
  }
  return lanes;
}
const dayLabel = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const dayKey = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
function reportSelection() {
  const active = document.querySelector<HTMLElement>(".window.is-active");
  return { scope: active?.dataset.scope, period: active?.dataset.window };
}
export function ActivityReport({ rows, inspect, now }: Props) {
  const [{ scope, period }, select] = useState(reportSelection);
  useEffect(() => {
    const update = () => select(reportSelection());
    window.addEventListener("stats-period", update);
    return () => window.removeEventListener("stats-period", update);
  }, []);
  const filtered = useMemo(
    () => (scope === "overview" ? rows : rows.filter((s) => s.source === scope)),
    [scope, rows],
  );
  const days = period === "day" ? 1 : period === "week" ? 7 : period === "month" ? 30 : 90;
  return <DayExplorer key={scope + "/" + period} rows={filtered} now={now} inspect={inspect} days={days} />;
}

function DayExplorer({ rows, inspect, now, days }: Props & { days: number }) {
  const [expanded, setExpanded] = useState(false);
  const [picked, pick] = useState<number | null>(null);
  const today = dayKey(new Date(now));
  const series = useMemo(() => {
    const buckets = new Map<number, Session[]>();
    for (let i = days - 1; i >= 0; i--) buckets.set(since(new Date(today), i), []);
    const first = since(new Date(today), days - 1);
    for (const row of rows) {
      const t = Date.parse(row.created_at || "");
      if (t >= first) buckets.get(dayKey(new Date(t)))?.push(row);
    }
    return Array.from(buckets, ([stamp, list]) => ({
      stamp,
      list,
      total: tokens(list),
      label: dayLabel.format(stamp),
    }));
  }, [today, days, rows]);
  const latest = series.reduce((n, s, i) => (s.list.length ? i : n), days - 1);
  const selected = picked === null ? latest : series.findIndex((s) => s.stamp === picked);
  const index = selected < 0 ? latest : selected;
  const current = series[index];
  const date = new Date(current.stamp);

  const peak = Math.max(...series.map((s) => s.total), 1);
  const top = current.list.reduce<Session | undefined>(
    (best, s) => (!best || s.total_tokens > best.total_tokens ? s : best),
    undefined,
  );
  const projects = useMemo(() => {
    const grouped = new Map<string, { session: Session; total: number }>();
    for (const { list } of series)
      for (const s of list) {
        const entry = grouped.get(s.project_key) ?? { session: s, total: 0 };
        entry.total += s.total_tokens;
        grouped.set(s.project_key, entry);
      }
    return [...grouped.values()].sort((a, b) => b.total - a.total).slice(0, 4);
  }, [series]);
  const hasTimes = useMemo(() => rows.some((s) => s.request_times?.some((t) => t != null)), [rows]);
  if (!projects.length && !hasTimes) return null;
  return (
    <section className="ws-panel ws-activity">
      {projects.length > 0 && (
        <div className="day-layout">
          <div>
            <div className="day-head">
              <h2>Daily tokens</h2>
              <div>
                <button
                  disabled={!index}
                  onClick={() => pick(series[index - 1].stamp)}
                  aria-label="Previous activity day"
                >
                  ‹
                </button>
                <b>{dayLabel.format(date)}</b>
                <button
                  disabled={index === days - 1}
                  onClick={() => pick(series[index + 1].stamp)}
                  aria-label="Next activity day"
                >
                  ›
                </button>
              </div>
            </div>
            <div className="day-total" aria-live="polite">
              <strong>{current.total.toLocaleString()}</strong>
              <span>
                {current.list.length} {current.list.length === 1 ? "session" : "sessions"}{" "}
                {priced(current.list) && " · " + fmt.format(spend(current.list)) + " est."}
              </span>
            </div>
            {days > 1 && (
              <>
                <div className="day-bars" role="group" aria-label="Choose an activity day">
                  {series.map(({ stamp, total, label }, i) => {
                    const description = label + " · " + total.toLocaleString() + " tokens";
                    return (
                      <button
                        key={stamp}
                        title={description}
                        aria-label={description}
                        aria-pressed={index === i}
                        tabIndex={i === index ? 0 : -1}
                        onClick={() => pick(stamp)}
                        onKeyDown={(e) => {
                          const target = (
                            { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: days - 1 } as Record<
                              string,
                              number
                            >
                          )[e.key];
                          if (target == null) return;
                          e.preventDefault();
                          if (!series[target]) return;
                          pick(series[target].stamp);
                          e.currentTarget.parentElement?.querySelectorAll("button")[target]?.focus();
                        }}
                      >
                        <span
                          style={{
                            height: Math.max(4, (total / peak) * 100) + "%",
                            opacity: total ? 1 : 0.35,
                          }}
                        />
                      </button>
                    );
                  })}
                </div>
                <div className="day-axis">
                  <small>{series[0].label}</small>
                  <small>{days === 90 ? "Last 90 days" : "Select a day"}</small>
                  <small>{series[days - 1].label}</small>
                </div>
              </>
            )}
            {top ? (
              <button className="day-inspect" onClick={() => inspect(top.id)}>
                Largest session · {top.title} ↗
              </button>
            ) : (
              <small>No sessions started on this day.</small>
            )}
          </div>
          <div className="day-projects">
            <h3>
              Top projects <small>{days === 1 ? "Today" : "Last " + days + " days"}</small>
            </h3>
            {projects.map(({ session, total }) => (
              <button
                key={session.project_key}
                onClick={() =>
                  window.dispatchEvent(new CustomEvent("stats-project", { detail: session.project_key }))
                }
              >
                <span>{session.project_name}</span>
                <b>{total.toLocaleString()}</b>
                <i>
                  <i style={{ width: (total / Math.max(1, projects[0].total)) * 100 + "%" }} />
                </i>
              </button>
            ))}
          </div>
        </div>
      )}
      {hasTimes && (
        <RequestTimeline
          key={current.stamp}
          rows={rows}
          inspect={inspect}
          now={now}
          selected={current.stamp}
        />
      )}
      <details className="month-report" onToggle={(e) => setExpanded(e.currentTarget.open)}>
        <summary>30-day activity summary</summary>
        {expanded && <MonthStats rows={rows} now={now} />}
      </details>
    </section>
  );
}

function localInputDate(date: Date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
}

// A long session can have requests outside its start date or the chart's 90-day limit.
function RequestTimeline({ rows, inspect, now, selected }: Props & { selected: number }) {
  const [date, setDate] = useState(() => localInputDate(new Date(selected)));
  const lanes = useMemo(() => timeline(rows, new Date(date + "T00:00:00")), [rows, date]);
  const used = new Map<number, Set<string>>();
  for (const lane of lanes.values())
    for (const [bucket, list] of lane) {
      const sessions = used.get(bucket) ?? new Set<string>();
      for (const session of list) sessions.add(session.id);
      used.set(bucket, sessions);
    }
  return (
    <>
      <div className="day-head timeline-heading">
        <h3>Request timeline</h3>
        <input
          type="date"
          aria-label="Request timeline date"
          value={date}
          max={localInputDate(new Date(now))}
          onChange={(e) => {
            if (e.target.value && e.target.validity.valid) setDate(e.target.value);
          }}
        />
      </div>
      {!lanes.size && <small>No requests recorded on this date.</small>}
      {lanes.size > 0 && (
        <>
          <div className="activity-scroll">
            <div className="activity-lane">
              <span>Local time</span>
              <div>
                {[0, 4, 8, 12, 16, 20].map((h) => (
                  <small key={h}>{String(h).padStart(2, "0")}:00</small>
                ))}
              </div>
            </div>
            {[...lanes].map(([key, lane]) => (
              <div className="activity-lane" key={key}>
                <b>{key}</b>
                <div>
                  {[...lane].map(([bucket, list]) => {
                    const title =
                      String(Math.floor(bucket / 4)).padStart(2, "0") +
                      ":" +
                      String((bucket % 4) * 15).padStart(2, "0") +
                      " · " +
                      list.length +
                      " requests · inspect " +
                      list[0].project_name;
                    return (
                      <button
                        title={title}
                        aria-label={title}
                        key={bucket}
                        style={{
                          left: (bucket * 100) / 96 + "%",
                          opacity: Math.min(1, 0.6 + list.length * 0.1),
                        }}
                        onClick={() => inspect(list[0].id)}
                      />
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
          <small>
            Each mark covers 15 minutes with recorded requests. Peak overlap ·{" "}
            {Math.max(...[...used.values()].map((ids) => ids.size))} distinct sessions in one interval.
          </small>
        </>
      )}
    </>
  );
}

function MonthStats({ rows, now }: Pick<Props, "rows" | "now">) {
  const end = new Date(now);
  const month = between(rows, since(end, 29), since(end, -1));
  const previous = between(rows, since(end, 59), since(end, 29));
  const measured = month.filter((s) => s.duration_seconds != null);
  const done = month.filter((s) => s.status.state === "done");
  const hours = new Array<number>(24).fill(0);
  for (const s of month)
    for (const t of s.request_times || []) if (t != null) hours[new Date(t * 1000).getHours()]++;
  const peak = Math.max(...hours);
  const tools = month.reduce((n, s) => n + s.tool_count, 0);
  const errors = month.reduce((n, s) => n + s.tool_errors, 0);
  if (!month.length) return <p>No sessions started in the last 30 days.</p>;
  return (
    <div className="activity-stats">
      <div>
        <b>{month.length} sessions</b>
        <small>Previous 30 days · {previous.length}</small>
      </div>
      {!!peak && (
        <div>
          <b>{hours.indexOf(peak)}:00 local</b>
          <small>Busiest request hour</small>
        </div>
      )}
      {!!measured.length && (
        <div>
          <b>
            {Math.round(measured.reduce((n, s) => n + s.duration_seconds!, 0) / measured.length / 60)} min
          </b>
          <small>Mean session span including idle time</small>
        </div>
      )}
      {priced(done) && (
        <div>
          <b>{fmt.format(spend(done) / done.length)}</b>
          <small>Mean cost per ended session</small>
        </div>
      )}
      {!!tools && (
        <div>
          <b>{((errors * 100) / tools).toFixed(1)}%</b>
          <small>Tool error rate</small>
        </div>
      )}
      {leaders(
        month,
        (s) => s.project_name,
        () => 1,
      )
        .slice(0, 3)
        .map(([name, count]) => (
          <div key={name}>
            <b>{name}</b>
            <small>{count} sessions</small>
          </div>
        ))}
    </div>
  );
}

export function useLiveTotals(snapshot: CanvasSnapshot) {
  useEffect(() => {
    if (snapshot.mode !== "live" || snapshot.coverage_note) return;
    const update = () => {
      const panel = document.querySelector<HTMLElement>(".window.is-active");
      if (!panel) return;
      const days = ({ day: 1, week: 7, month: 30 } as Record<string, number>)[panel.dataset.window || ""];
      const now = new Date(snapshot.generated_at);
      const all = snapshot.sessions.filter(
        (s) => panel.dataset.scope === "overview" || s.source === panel.dataset.scope,
      );
      const start = days ? since(now, days - 1) : 0;
      const current = between(all, start, since(now, -1));
      const prior = days ? between(all, since(now, days * 2 - 1), start) : [];
      const totals = (list: Session[]) => [
        tokens(list),
        spend(list),
        list.length,
        list.reduce((n, s) => n + s.requests, 0),
      ];
      const before = totals(prior);
      const values = totals(current);
      const chart = panel.querySelector<HTMLElement>(".trend");
      if (chart && chart.dataset.series) {
        const points = JSON.parse(chart.dataset.series) as {
          day: string;
          total_tokens: number;
          estimated_cost_usd: number;
          requests: number;
          sessions: number;
        }[];
        const localDay = (d: Date) =>
          [
            d.getFullYear(),
            String(d.getMonth() + 1).padStart(2, "0"),
            String(d.getDate()).padStart(2, "0"),
          ].join("-");
        const daily = new Map(
          points.map((p, i) => {
            const day = localDay(new Date(since(now, points.length - 1 - i)));
            return [day, { ...p, day, total_tokens: 0, requests: 0, sessions: 0, estimated_cost_usd: 0 }];
          }),
        );
        for (const row of current) {
          const point = daily.get(localDay(new Date(row.created_at!)));
          if (!point) continue;
          point.sessions++;
          point.total_tokens += row.total_tokens;
          point.requests += row.requests;
          point.estimated_cost_usd += row.cost_usd ?? 0;
        }
        const next = JSON.stringify([...daily.values()]);
        if (next !== chart.dataset.series) {
          chart.dataset.series = next;
          chart.dispatchEvent(new Event("stats-redraw"));
        }
        const option = chart.querySelector<HTMLOptionElement>('option[value="estimated_cost_usd"]');
        if (option)
          option.textContent = current.some((s) => s.cost_usd == null) ? "Cost (partial)" : "Est. cost";
      }
      panel.querySelectorAll<HTMLElement>(".readout").forEach((card, i) => {
        const value = card.querySelector("strong"),
          note = card.querySelector("small");
        if (!value || !note) return;
        if (i === 1)
          card.title =
            "Recorded costs where available, otherwise estimated from model rates. Actual billing can differ.";
        const missing = i === 1 && !priced(current) && current.length > 0;
        value.textContent =
          i === 1
            ? missing && !current.some((s) => s.cost_usd != null)
              ? "—"
              : fmt.format(values[i])
            : values[i].toLocaleString();
        note.textContent = missing
          ? "Incomplete pricing"
          : before[i] && (i !== 1 || priced(prior))
          ? ((values[i] / before[i] - 1) * 100).toFixed(1) + "% vs previous period"
          : "Live";
      });
    };
    update();
    window.addEventListener("stats-period", update);
    return () => window.removeEventListener("stats-period", update);
  }, [snapshot]);
}
