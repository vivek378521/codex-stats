import {useState} from "react";
import {api} from "./api";

export function loadLocal<T>(key:string,fallback:T):T {
  try {return JSON.parse(localStorage.getItem(key)||"null") ?? fallback;} catch {return fallback;}
}

export async function allowShared(directory:string, isolate:boolean, resume=false) {
  if (isolate || resume || !directory.trim()) return true;
  const {agents,git}=await api<{agents:string[];git:boolean}>("conflicts",{directory});
  if (!agents.length) return true;
  return confirm(agents.join(", ")+" may still be working in this "+(git?"checkout":"folder")+
    ". Changes could overlap. "+(git?"Cancel and choose a separate worktree for an isolated task, or continue here.":"Continue in the same folder?"));
}

export function OpenProject({directory,file=""}:{directory:string;file?:string}) {
  const [error,fail]=useState("");
  return <>
    <select aria-label={file ? "Open "+file : "Open project"} value="" onChange={async e=>{
      const editor=e.target.value;
      fail("");
      try {await api("open-project",{directory,file,editor});}
      catch(e){fail((e as Error).message);}
    }}>
      <option value="" disabled>{file?"Open file…":"Open project…"}</option>
      {!file && <option value="folder">File manager</option>}
      <option value="code">VS Code</option><option value="cursor">Cursor</option>
    </select>
    {error && <small role="alert">{error}</small>}
  </>;
}

type Workflow={directory:string;name:string;brief:string};
export function Workflows({directory,brief,apply}:{directory:string;brief:string;apply:(text:string)=>void}) {
  const [list,update]=useState(()=>loadLocal<Workflow[]>("workspace.workflows",[]));
  const [error,fail]=useState("");
  function save(next:Workflow[]){
    try {
      window.savePreference("workspace.workflows",JSON.stringify(next));
      update(next);
      fail("");
    } catch {fail("Unable to save templates in local preferences.");}
  }
  return <div className="desk-templates">
    <button type="button" disabled={!brief.trim()} onClick={()=>{
      const name=prompt("Name this reusable prompt. Its text will be stored in local preferences. Keep secrets out.")?.trim();
      if (!name) return;
      if(list.some(t=>t.name===name && t.directory===directory) && !confirm("Replace this template?")) return;
      save([{directory,name:name.slice(0,60),brief},...list.filter(t=>t.name!==name || t.directory!==directory)].slice(0,20));
    }}>Save as template</button>
    {list.filter(t=>t.directory===directory).map(t=><span key={t.name}>
      <button type="button" onClick={()=>{if (!brief || confirm("Replace the draft with this template?")) apply(t.brief);}}>{t.name}</button>
      <button type="button" aria-label={"Remove "+t.name} onClick={()=>save(list.filter(x=>x!==t))}>×</button>
    </span>)}
    {error && <small role="alert">{error}</small>}
  </div>;
}

export async function attachFiles(files:FileList) {
  const paths=[];
  for (const file of Array.from(files).slice(0,5)) {
    if(!file.size || file.size>5*1024*1024) throw Error("Choose a file up to 5 MB.");
    const data=await new Promise<string>((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(String(reader.result).split(",")[1]);
      reader.onerror=()=>reject(Error("Could not read attachment."));
      reader.readAsDataURL(file);
    });
    const result=await api<{path:string}>("attachment",{name:file.name,data});
    paths.push(result.path);
  }
  return paths.join("\n");
}
