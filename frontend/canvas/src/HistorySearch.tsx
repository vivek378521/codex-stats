import {useEffect, useState} from "react";
import {api} from "./Terminals";
import type {Projects} from "./SearchResults";

type Results = {hits:{id:string;role:string;text:string;position?:number}[];total:number;indexed:number;skipped:number};

export function HistorySearch({query,projects,inspect}:{query:string;projects:Projects;inspect:(key:string,position?:number)=>void}) {
  const [enabled, enable]=useState(false);
  const [excluded, exclude]=useState<string[]>(()=>{
    try {return JSON.parse(localStorage.getItem("workspace.excluded") || "[]");} catch {return [];}
  });
  const [result, update]=useState<Results>();
  const [error, fail]=useState("");
  useEffect(()=>{
    let active=true;
    let timer:number;
    update(undefined);
    fail("");
    async function run(){
      try {
        const page=await api<Results>("history-search",{query,exclude:excluded});
        if (!active) return;
        update(page);
        if (page.indexed<page.total) timer=window.setTimeout(run,80);
      } catch(e){if(active) fail((e as Error).message);}
    }
    if (enabled && query.trim()) timer=window.setTimeout(run,300);
    return ()=>{active=false;clearTimeout(timer);};
  },[enabled,query,excluded]);
  const byId=new Map(projects.flatMap(([,rows])=>rows.map(s=>[s.id,s] as const)));
  return <div className="history-search">
    <label><input type="checkbox" checked={enabled} onChange={e=>enable(e.target.checked)}/> Search inside conversations, files and tools</label>
    <details><summary>Local search settings</summary>
      <p>Search builds an in-memory index of visible messages and recorded tool details. Exclude projects below. Closing the worker clears the index.</p>
      <button onClick={async()=>{
        enable(false);
        try {await api("history-clear");fail("Index cleared.");} catch(e){fail((e as Error).message);}
      }}>Clear index</button>
      {projects.map(([key,rows])=><label key={key}><input type="checkbox" checked={excluded.includes(key)}
        onChange={e=>{
          const next=e.target.checked ? [...excluded,key] : excluded.filter(k=>k!==key);
          exclude(next);
          void api("history-clear").catch(()=>fail("Could not clear the index."));
          try {window.savePreference("workspace.excluded",JSON.stringify(next));} catch {fail("Exclusions apply to this search only.");}
        }}/> Exclude {rows[0].project_name}</label>)}
    </details>
    {error && <p role="status">{error}</p>}
    {enabled && query.trim() && !error && <small role="status">{result ?
      result.indexed<result.total ? "Searching "+result.indexed+" of "+result.total :
      (result.hits.length===30 ? "Top 30" : result.hits.length)+" matching sessions"+(result.skipped ? " · "+result.skipped+" unavailable":"")
      : "Searching local history…"}</small>}
    {result?.hits.map(hit=>{
      const s=byId.get(hit.id);
      return s && <button className="history-hit" key={hit.id} onClick={()=>inspect(hit.id,hit.position || undefined)}>
        <b>{s.project_name} · {s.source_label} · {hit.role}</b>
        <span>{hit.text}</span>
      </button>;
    })}
  </div>;
}
