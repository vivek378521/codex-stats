import { useEffect, useState } from "react";
import { savedTeams } from "./TeamSetup";
import { api } from "./Terminals";

type Options = { directory:string; projects:string[]; tools:{name:string;label:string}[] };

function defaults() {
  try { return JSON.parse(localStorage.getItem("workspace.quick") || "{}") || {}; }
  catch { return {}; }
}

export function QuickTask({started}: {started:(id:string)=>void}) {
  const [options, setOptions] = useState<Options>();
  const [brief, write] = useState("");
  const [directory, setDirectory] = useState("");
  const [agent, setAgent] = useState("");
  const [team, setTeam] = useState("");
  const [isolate, setIsolate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState("");
  const teams = savedTeams();
  const preset = teams.find(p=>p.title===team);
  useEffect(()=>{
    api<Options>("quick-options").then(o=>{
      const d=defaults();
      setOptions(o);
      setAgent(o.tools.find(t=>t.name===d.agent)?.name || o.tools[0]?.name || "");
      setDirectory(typeof d.directory==="string" ? d.directory : o.directory);
      setIsolate(d.isolate===true);
    }).catch(e=>fail(e.message));
  },[]);
  async function launch(backlog:boolean) {
    const text=brief.trim();
    if(!text || busy || (!backlog && (!agent || !directory.trim()))) return;
    setBusy(true);
    fail("");
    let saved = false;
    try {
      const {id}=await api<{id:string}>("task-save",{brief:text});
      saved=true;
      write("");
      if (!backlog) {
        await api("start",{name:agent,directory:directory.trim(),model:"",task:id,brief:text,team:preset?.roles,isolate});
        try {window.savePreference("workspace.quick",JSON.stringify({agent,directory:directory.trim(),isolate}));}
        catch { /* Launch succeeded even when settings are unavailable. */ }
        started(id);
      }
    } catch(e) {
      fail((saved ? "Task saved. Check its card before retrying. " : "")+(e as Error).message);
    } finally {
      window.dispatchEvent(new Event("tasks-updated"));
      setBusy(false);
    }
  }
  return <form className="quick-task" onSubmit={e=>{e.preventDefault();void launch(false);}}>
    <textarea aria-label="Quick task" maxLength={8000} rows={2} readOnly={busy}
      placeholder="What should the agent work on?   Enter to start · Shift + Enter for a new line"
      value={brief} onChange={e=>write(e.target.value)}
      onKeyDown={e=>{
        if(e.key==="Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
          e.preventDefault();
          if(!e.repeat) void launch(false);
        }
      }}/>
    <fieldset disabled={busy || !options}>
      <input aria-label="Quick project directory" list="quick-projects" value={directory}
        placeholder="Project directory" onChange={e=>setDirectory(e.target.value)}/>
      <datalist id="quick-projects">{options?.projects.map(p=><option value={p} key={p}/>)}</datalist>
      <select aria-label="Quick harness" value={agent} onChange={e=>{setAgent(e.target.value);setTeam("");}}>
        {!options?.tools.length && <option value="">No harness available</option>}
        {options?.tools.map(t=><option key={t.name} value={t.name}>{t.label}</option>)}
      </select>
      <select aria-label="Quick team" value={team} onChange={e=>{
        const value=e.target.value;
        setTeam(value);
        const next=teams.find(t=>t.title===value);
        if(next){setAgent(next.lead);setIsolate(true);}
      }}>
        <option value="">Solo</option>
        {teams.map(p=><option key={p.title} value={p.title} disabled={
          [p.lead,...p.roles.map(r=>r.agent)].some(a=>!options?.tools.some(t=>t.name===a))
        }>{p.title}</option>)}
      </select>
      <label title="Start a separate Git branch at HEAD"><input type="checkbox" checked={isolate}
        onChange={e=>setIsolate(e.target.checked)}/> Worktree</label>
      <button type="button" disabled={!brief.trim()} onClick={()=>launch(true)}>Save for later</button>
      <button className="task-primary" disabled={!agent || !brief.trim() || !directory.trim()}>
        {busy?"Starting…":preset?"Start team ↵":"Start ↵"}
      </button>
    </fieldset>
    {error && <span role="alert">{error}</span>}
  </form>;
}
