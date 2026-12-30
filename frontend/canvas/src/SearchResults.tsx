import { HistorySearch } from "./HistorySearch";
import { useState } from "react";
import { firstMatches, matchesSession, searchTerms } from "./search";
import { RowButtons, type RowsProps } from "./SessionRows";
import type { CanvasSession as Session } from "./types";

export type Projects = [string, Session[]][];
export type Command = [string, () => void];

export function SearchResults({
  rows,
  projects,
  actions,
  openHit,
  openProject,
  inspect,
  close,
}: RowsProps & {
  projects: Projects;
  actions: Command[];
  openHit:(id:string,position?:number)=>void;
  openProject: (key: string) => void;
  close: () => void;
}) {
  const [query, search] = useState("");
  const terms = searchTerms(query);
  const matches = (text: string) => terms.every((term) => text.toLowerCase().includes(term));
  const commands = actions.filter(([label]) => matches(label));
  const found = firstMatches(projects, 6, ([, list]) => matches(list[0].project_name));
  const sessions = firstMatches(rows, 30, (row) => matchesSession(row, terms));
  return (
    <div
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          close();
          return;
        }
        const target = event.target;
        if ((target as Element).closest(".history-search details") || (target instanceof HTMLInputElement && target.type==="checkbox")) return;
        const buttons = Array.from(
          event.currentTarget.querySelectorAll<HTMLButtonElement>(".ws-results button:not(details button)"),
        );
        if (!buttons.length) return;
        if (event.key === "Enter" && target instanceof HTMLInputElement) {
          event.preventDefault();
          buttons[0].click();
        }
        if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
        event.preventDefault();
        const i = buttons.indexOf(target as HTMLButtonElement);
        if (event.key === "ArrowUp" && i === 0) event.currentTarget.querySelector("input")?.focus();
        else if (event.key === "ArrowUp") buttons[i < 0 ? buttons.length - 1 : i - 1].focus();
        else buttons[(i + 1) % buttons.length].focus();
      }}
    >
      <div className="ws-head">
        <input
          type="search"
          autoFocus
          placeholder="Search everything"
          aria-label="Global search"
          value={query}
          onChange={(e) => {
            search(e.target.value);
            e.target.closest("dialog")?.querySelector(".ws-results")?.scrollTo(0, 0);
          }}
        />
        <button onClick={close}>Close</button>
      </div>
      <div className="ws-results">
        {document.querySelector("[data-canvas-mount][data-live]") && !document.body.classList.contains("presenting") &&
          <HistorySearch query={query} projects={projects} inspect={(key,position)=>{close();openHit(key,position);}}/>}
        {!!commands.length && <h3>Commands</h3>}
        {commands.map(([label, fn]) => (
          <button
            key={label}
            onClick={() => {
              close();
              fn();
            }}
          >
            {label}
          </button>
        ))}
        {!!found.length && <h3>Projects</h3>}
        {found.map(([key, list]) => (
          <button
            key={key}
            onClick={() => {
              close();
              openProject(key);
            }}
          >
            {list[0].project_name} · {list.length} sessions
          </button>
        ))}
        {!!sessions.length && <h3>{terms.length ? "Sessions" : "Recent sessions"}</h3>}
        <RowButtons
          rows={sessions}
          inspect={(key) => {
            close();
            inspect(key);
          }}
        />
        {!commands.length && !found.length && !sessions.length && (
          <p role="status">No matches. Try another title, project or command.</p>
        )}
      </div>
      <small className="ws-keys">↑ ↓ Navigate　 Enter Open　 Esc Close</small>
    </div>
  );
}
