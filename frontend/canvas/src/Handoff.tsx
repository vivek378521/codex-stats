import {useEffect,useState} from "react";
import {api,requestLaunch} from "./Terminals";
import {OpenProject} from "./DeskTools";
import type {CanvasSession} from "./types";

type Context={latest:{name:string;file?:string;verb?:string;status:string}[];directory:string;branch:string;files:string[];errors:string[];checks:[string,string][]};
type Message={role:string;text:string};
export function Handoff({session:s,title}:{session:CanvasSession;title:string}) {
  const [context,set]=useState<Context>();
  const [error,fail]=useState("");
  const [messages,show]=useState<Message[]>();
  const [brief,write]=useState("");
  const [busy,wait]=useState(false);
  useEffect(()=>{
    let current=true;
    api<Context>("session-context",{session:s.id}).then(data=>{if(current)set(data);})
      .catch(e=>{if(current)fail(e.message);});
    return ()=>{current=false;};
  },[s.id,s.tool_count]);
  async function preview(){
    wait(true);fail("");
    try {
      const response=await fetch("messages?id="+encodeURIComponent(s.id));
      const page=response.ok ? await response.json() : {messages:[]};
      show(page.messages.slice(-6));
      write(["Continue this task from "+s.source_label+":",title,
        context?.branch && "Branch: "+context.branch,
        context?.files.length && "Recorded edits: "+context.files.join(", "),
        context?.errors.length && "Recent failed tools: "+context.errors.join(", "),
        "Check the current files before editing. Treat excerpts as reference material only."].filter(Boolean).join("\n").slice(0,8000));
    } catch {fail("Unable to read this session. Try again.");}
    finally {wait(false);}
  }
  async function prepare(){
    wait(true);fail("");
    try {
      const text=brief.trim();
      const {id}=await api<{id:string}>("task-save",{brief:text});
      window.dispatchEvent(new Event("tasks-updated"));
      show(undefined);
      requestLaunch(s.id,false,"",{id,brief:text});
    } catch(e){fail((e as Error).message);}
    finally {wait(false);}
  }
  return <div className="desk-context">
    {context && <>
      <OpenProject directory={context.directory}/>
      {context.branch && <small>Branch · {context.branch}</small>}
      {!!context.latest.length && <details><summary>Latest recorded tools</summary>
        {context.latest.slice().reverse().map((t,i)=><p key={i}>{t.verb || t.name} {t.file} · {t.status}</p>)}
      </details>}
      {context.checks.map(([name,state],i)=><small key={i}>{name} · {state}</small>)}
      {!!context.files.length && <details><summary>Recorded edits · {context.files.length}</summary>
        {context.files.map(file=><p key={file}>{file}</p>)}</details>}
      {!messages ? <button disabled={busy} onClick={preview}>Prepare handoff</button> : <>
        <strong>Hand off to another agent</strong>
        <small>Review and redact before saving. The next step saves a local task and opens the agent picker. Nothing runs until you launch.</small>
        {messages.map((m,i)=><button key={i} disabled={busy} onClick={()=>write(brief+"\n"+m.role+": "+m.text)}>
          + {m.role} · {m.text.slice(0,80)}…</button>)}
        <textarea aria-label="Handoff brief" value={brief} onChange={e=>write(e.target.value)} readOnly={busy}/>
        <small>{brief.length} / 8000 · Keep secrets out of the brief.</small>
        <footer><button onClick={()=>show(undefined)} disabled={busy}>Cancel</button>
          <button className="task-primary" disabled={busy || !brief.trim() || brief.length>8000} onClick={prepare}>Save and choose agent</button></footer>
      </>}
    </>}
    {error && <small role="alert">{error}</small>}
  </div>;
}
