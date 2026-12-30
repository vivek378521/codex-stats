import { IconButton } from "./IconButton";
import { useState } from "react";

export type Role = {role:string; agent:string};
type Preset = {title:string; lead:string; roles:Role[]};
const templates = {
  Feature: ["Backend", "Frontend", "Tests", "Review"],
  Debug: ["Investigate and fix", "Regression tests", "Review"],
  Review: ["Inspect changes", "Verify tests", "Independent review"],
  Release: ["Check release readiness", "Documentation", "Release review"],
};

export function savedTeams():Preset[] {
  try {
    return JSON.parse(localStorage.getItem("workspace.teams") || "[]").filter((p:Preset) =>
      typeof p?.title==="string" && Array.isArray(p.roles) && p.roles.length>=2 && p.roles.length<=4 &&
      p.roles.every(r => typeof r?.role==="string" && typeof r?.agent==="string"));
  } catch { return []; }
}

export function TeamSetup({lead, setLead, roles, setRoles, tools, isolate, setIsolate}:{
  lead:string; setLead:(name:string)=>void; roles:Role[]; setRoles:(r:Role[])=>void;
  tools:{name:string;label:string;installed:boolean}[]; isolate:boolean; setIsolate:(v:boolean)=>void;
}) {
  const [presets,setPresets] = useState(savedTeams);
  const [notice,notify] = useState("");
  function persist(next:Preset[]) {
    try {
      window.savePreference("workspace.teams",JSON.stringify(next));
      setPresets(next);
      notify("");
    } catch {notify("Could not save teams in this browser.");}
  }
  const available = (name:string) => tools.some(t=>t.installed && t.name===name);
  function template(names:string[]) {
    setRoles(names.map(role=>({role,agent:lead})));
    setIsolate(true);
  }
  return <div className="team-setup">
    <div className="team-switch">
      <button type="button" aria-pressed={!roles.length} onClick={()=>{setRoles([]);setIsolate(false);}}>Solo</button>
      <button type="button" aria-pressed={!!roles.length} onClick={()=>template(templates.Feature)}>Team</button>
    </div>
    {!!roles.length && <>
      <small>The selected harness leads planning. Each handoff starts the next roles automatically in one saved task room. Teammates share the checkout and use their default models.</small>
      <div>{Object.entries(templates).map(([title,names])=>
        <button key={title} type="button" onClick={()=>template(names)}>{title}</button>)}</div>
      {presets.map(p=><div className="preset-row" key={p.title}>
        <button type="button" disabled={!available(p.lead)||p.roles.some(r=>!available(r.agent))}
          onClick={()=>{setLead(p.lead);setRoles(p.roles);}}>{p.title}</button>
        <IconButton icon="close" aria-label={"Remove team "+p.title} onClick={()=>persist(presets.filter(x=>x!==p))} />
      </div>)}
      {roles.map((role,i)=>{
        const label=i===roles.length-1 ? "Reviewer" : "Worker "+(i+1);
        function patch(fields:Partial<Role>){setRoles(roles.map((r,j)=>j===i ? {...r,...fields}:r));}
        return <label key={i}>{label}
          <div>
            <input aria-label={label+" role"} value={role.role} required maxLength={100} onChange={e=>patch({role:e.target.value})}/>
            <select aria-label={label+" harness"} value={role.agent} onChange={e=>patch({agent:e.target.value})}>
              {tools.map(t=><option key={t.name} disabled={!t.installed} value={t.name}>{t.label}</option>)}
            </select>
            {i<roles.length-1 && roles.length>2 && <IconButton icon="close" aria-label={"Remove "+label} onClick={()=>setRoles(roles.filter((_,j)=>i!==j))} />}
          </div>
        </label>;
      })}
      <div>
        {roles.length<4 && <button type="button" onClick={()=>setRoles([...roles.slice(0,-1),{role:"Tests",agent:lead},roles.at(-1)!])}>＋ Worker</button>}
        <button type="button" onClick={()=>{
          const title=prompt("Save team as")?.trim();
          if(title) persist([{title,lead,roles},...presets.filter(p=>p.title!==title)].slice(0,12));
        }}>Save team</button>
      </div>
      {notice && <small>{notice}</small>}
    </>}
    <label><span><input type="checkbox" checked={isolate} onChange={e=>setIsolate(e.target.checked)}/> Create Git worktree</span>
      <small>{isolate?"Starts at HEAD without local edits. The branch and folder remain after review.":"Uses your current checkout, including local changes."}</small>
    </label>
  </div>;
}
