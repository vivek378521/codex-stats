import { allowShared, loadLocal, OpenProject, Workflows, attachFiles } from "./DeskTools";
import { ProjectPicker } from "./ProjectPicker";
import { useEffect, useRef, useState } from "react";
import { savedTeams } from "./TeamSetup";
import { api } from "./Terminals";

export type TaskDraft = {
  brief:string;
  settings?:{directory:string; agent:string; team:string; isolate:boolean;model?:string};
};
type Options = { directory:string; projects:string[]; tools:{name:string;label:string}[] };

function defaults() {
  try { return JSON.parse(localStorage.getItem("workspace.quick") || "{}") || {}; }
  catch { return {}; }
}

export function QuickTask({draft, home, saved:onSaved, started}: {draft:React.RefObject<TaskDraft>; home:boolean; saved:()=>void; started:(id:string)=>void}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const [ideas, showIdeas] = useState(false);
  const [advanced, toggle] = useState(false);
  const [options, setOptions] = useState<Options>();
  const [brief, write] = useState(draft.current.brief);
  const [directory, setDirectory] = useState("");
  const [model, setModel]=useState("");
  const [health, check]=useState("");
  const [agent, setAgent] = useState("");
  const [team, setTeam] = useState("");
  const [isolate, setIsolate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, notify] = useState("");
  const [error, fail] = useState("");
  const teams = savedTeams();
  const preset = teams.find(p=>p.title===team);
  useEffect(()=>{
    draft.current.brief = brief;
    if (options) draft.current.settings = {directory,agent,team,isolate,model};
  },[brief,directory,agent,team,isolate,model,options,draft]);
  useEffect(()=>{
    api<Options>("quick-options").then(o=>{
      const d=draft.current.settings || defaults();
      if (d.team && savedTeams().some(t=>t.title===d.team)) setTeam(d.team);
      setModel(d.model || "");
      setOptions(o);
      setAgent(o.tools.find(t=>t.name===d.agent)?.name || o.tools[0]?.name || "");
      setDirectory(typeof d.directory==="string" ? d.directory : o.directory);
      setIsolate(d.isolate===true);
    }).catch(e=>fail(e.message));
  },[draft]);
  function choose(path:string) {
    setDirectory(path);
    setTeam("");
    const settings=loadLocal<{directory:string;agent:string;model:string;isolate:boolean}[]>("workspace.projects",[]).find(s=>s.directory===path);
    if (settings && options?.tools.some(t=>t.name===settings.agent)) setAgent(settings.agent);
    setModel(settings?.model || "");
    setIsolate(settings?.isolate || false);
    input.current?.focus();
  }
  async function attach(files:FileList) {
    if (busy || !files.length) return;
    if (files.length>5) {fail("Attach up to five files at a time.");return;}
    setBusy(true);fail("");
    try {
      const paths=await attachFiles(files);
      write(text=>text+(text?"\n":"")+"Local attachments:\n"+paths);
      notify("Local copies saved in the attachments cache. Agent access depends on its permissions.");
    } catch(e){fail((e as Error).message);}
    finally {setBusy(false);}
  }
  async function launch(backlog:boolean) {
    const text=brief.trim();
    if(text.length>8000){fail("Shorten the task to 8,000 characters.");return;}
    if(!text || busy || (!backlog && (!agent || !directory.trim()))) return;
    setBusy(true);
    fail("");
    notify("");
    let saved = false;
    try {
      if(!backlog && !await allowShared(directory,isolate)) return;
      const {id}=await api<{id:string}>("task-save",{brief:text});
      saved=true;
      if (draft.current.brief.trim()===text) draft.current.brief="";
      write("");
      if (backlog) {
        onSaved();
        notify("Saved for later");
      }
      else {
        await api("start",{name:agent,directory:directory.trim(),model:model.trim(),task:id,brief:text,team:preset?.roles,isolate});
        try {
          const settings={agent,directory:directory.trim(),isolate,model:model.trim()};
          window.savePreference("workspace.quick",JSON.stringify(settings));
          const previous=loadLocal<{directory:string}[]>("workspace.projects",[]);
          window.savePreference("workspace.projects",JSON.stringify([settings,...previous.filter(p=>p.directory!==settings.directory)].slice(0,40)));
        }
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
  return <form className="quick-task" onSubmit={e=>{e.preventDefault();if(!e.currentTarget.querySelector("dialog[open]")) void launch(false);}}>
    {home && <span className="desk-spark" aria-hidden="true">✦</span>}
    <textarea ref={input} aria-label="Quick task" maxLength={8000} rows={2} readOnly={busy}
      placeholder="What would you like to work on?"
      onFocus={()=>showIdeas(true)}
      onDragOver={e=>e.preventDefault()}
      onDrop={e=>{if(e.dataTransfer.files.length){e.preventDefault();void attach(e.dataTransfer.files);}}}
      onPaste={e=>{if(e.clipboardData.files.length){e.preventDefault();void attach(e.clipboardData.files);}}}
      value={brief} onChange={e=>{write(e.target.value);notify("");}}
      onKeyDown={e=>{
        if(e.key==="Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
          e.preventDefault();
          if(!e.repeat) void launch(false);
        }
      }}/>
    {home && ideas && !brief && <div className="desk-ideas">
      {["Review my changes", "Explain this project", "Find a slow test"].map((idea,i)=>
        <button type="button" disabled={busy} key={idea} onClick={()=>{
          write(["Review my uncommitted changes and flag potential bugs.", "Explain how this project works and where to start.", "Find the slowest test and explain why it takes so long."][i]);
          input.current?.focus();
        }}>{idea}</button>)}
    </div>}
    <fieldset disabled={busy || !options}>
      <ProjectPicker directory={directory} projects={options?.projects || []}
        choose={choose}/>
      <select aria-label="Quick agent" value={agent} onChange={e=>{setAgent(e.target.value);setTeam("");setModel("");}}>
        {!options?.tools.length && <option value="">No agent available</option>}
        {options?.tools.map(t=><option key={t.name} value={t.name}>{t.label}</option>)}
      </select>
      <button type="button" aria-expanded={advanced} onClick={()=>toggle(!advanced)}>
        {advanced ? "Hide options" : [team, model, isolate && "Worktree"].filter(Boolean).join(" · ") || "Options"} {advanced ? "−" : "+"}
      </button>
      {advanced && <div className="desk-options"><select aria-label="Quick team" value={team} onChange={e=>{
        const value=e.target.value;
        setTeam(value);
        const next=teams.find(t=>t.title===value);
        if(next){setModel("");setAgent(next.lead);setIsolate(true);}
      }}>
        <option value="">Solo</option>
        {teams.map(p=><option key={p.title} value={p.title} disabled={
          [p.lead,...p.roles.map(r=>r.agent)].some(a=>!options?.tools.some(t=>t.name===a))
        }>{p.title}</option>)}
      </select>
      <label title="Start a separate Git branch at HEAD"><input type="checkbox" checked={isolate}
        onChange={e=>setIsolate(e.target.checked)}/> Worktree</label>
        <input aria-label="Task model" placeholder="Default model" value={model} onChange={e=>setModel(e.target.value)}/>
        <OpenProject directory={directory}/>
        <button type="button" onClick={async()=>{
          check("Checking installed agents…");
          try {
            const {tools}=await api<{tools:{label:string;status:string}[]}>("options");
            check(tools.map(t=>t.label+" · "+t.status).join(" / "));
          } catch(e){check((e as Error).message);}
        }}>Check agents</button>
        {health && <small role="status">{health}</small>}
        <Workflows directory={directory} brief={brief} apply={text=>{write(text);input.current?.focus();}}/>
        <small>Drop a file or paste an image in the task box to keep a local copy and attach its path. Up to 5 MB per file.</small>
      </div>}
      {(!home || !!brief.trim()) && <button type="button" onClick={()=>launch(true)} disabled={!brief.trim()}>Save for later</button>}
      <button className="task-primary" disabled={!agent || !brief.trim() || !directory.trim()}>
        {busy?"Starting…":preset?"Start team ↵":"Start task ↵"}
      </button>
    </fieldset>
    {home && !brief && <kbd className="desk-shortcut">/</kbd>}
    <small className="desk-help" role="status">{notice ? notice : !options || options.tools.length ?
      home ? brief ? "Shift + Enter for a new line · Keep secrets out of tasks." : "" : "Enter to start · Shift + Enter for a new line · Keep secrets out of task descriptions." :
      "No local agent found. Save your task for later or set up Codex, Claude Code or OpenCode."}</small>
    {error && <span role="alert">{error}</span>}
  </form>;
}
