import { useLayoutEffect, useRef, useState } from "react";
import { api } from "./Terminals";

type Folder = {directory:string; parent:string; folders:string[]};

function basename(path:string) {
  return path.replace(/\/+$/, "").split("/").pop() || path;
}

export function ProjectPicker({directory, projects, choose}: {
  directory:string; projects:string[]; choose:(path:string)=>void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  useLayoutEffect(()=>{
    if (open) {
      dialog.current?.showModal();
      input.current?.focus();
    }
  },[open]);
  const [query, search] = useState("");
  const [folder, show] = useState<Folder>();
  const [error, fail] = useState("");
  const [loading, load] = useState(false);
  const version = useRef(0);
  const term = query.trim();
  const absolute = term.startsWith("/") || term.startsWith("~/") || term==="~";
  const paths = folder ? folder.folders.map(name=>folder.directory.replace(/\/$/,"")+"/"+name)
    : [...new Set([directory,...projects].filter(Boolean))];
  const matches = paths.filter(path=>(folder ? basename(path) : path).toLowerCase().includes(term.toLowerCase()));

  function reset() {
    version.current++;
    show(undefined);
    search("");
    fail("");
    load(false);
  }
  function select(path:string) {
    dialog.current?.close();
    choose(path);
  }
  async function browse(path:string, accept=false) {
    const request = ++version.current;
    load(true);
    fail("");
    try {
      const next = await api<Folder>("folders",{directory:path});
      if (request!==version.current) return;
      if (accept) select(next.directory);
      else {
        show(next);
        search("");
        input.current?.focus();
        dialog.current?.querySelector(".project-results")?.scrollTo(0,0);
      }
    } catch(e) {
      if (request===version.current) fail((e as Error).message);
    } finally {
      if (request===version.current) load(false);
    }
  }
  return <>
    <button type="button" className="desk-project" aria-haspopup="dialog" aria-label={"Choose project · "+directory}
      title={directory} onClick={()=>setOpen(true)}>
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
        <path d="M3 5h7l2 3h9v12H3z"/>
      </svg>
      <b>{basename(directory) || "Choose project"}</b>
      <small>{directory}</small><span aria-hidden="true">⌄</span>
    </button>
    {open && <dialog ref={dialog} className="project-picker" aria-label="Choose project" onClose={()=>{reset();setOpen(false);}}>
      <header><h2>Choose project</h2>
        <button type="button" onClick={()=>dialog.current?.close()}>Cancel</button>
      </header>
      <input ref={input} type="search" aria-label="Quick project directory" value={query} readOnly={loading}
        placeholder={folder ? "Find a folder or paste a path" : "Search projects or paste a folder path"}
        onChange={e=>{search(e.target.value);fail("");}}
        onKeyDown={e=>{
          if(e.key!=="Enter" || e.nativeEvent.isComposing) return;
          e.preventDefault();
          if(loading || e.repeat) return;
          if(absolute) void browse(term,true);
          else if(matches.length===1) folder ? void browse(matches[0]) : select(matches[0]);
        }}/>
      <div className="project-tools">
        {folder ? <>
          <button type="button" onClick={reset}>Projects</button>
          <button type="button" disabled={loading || folder.parent===folder.directory}
            onClick={()=>browse(folder.parent)}>↑ Up one level</button>
        </> : <button type="button" disabled={loading} onClick={()=>browse(absolute ? term : directory || "~")}>Browse folders</button>}
        <button type="button" disabled={loading} onClick={()=>browse("~")}>Home folder</button>
      </div>
      {loading ? <p role="status">Opening folder…</p> : absolute ?
        <button type="button" className="task-primary" onClick={()=>browse(term,true)}>Use {term}</button> :
        <>
          {folder && <p>{folder.directory}</p>}
          <div className="project-results">
            {matches.map(path=><button type="button" key={path} onClick={()=>folder ? browse(path) : select(path)}>
              <b>{basename(path)}</b>
              <span>{folder ? "→" : directory===path ? "Selected" : ""}</span>
              {!folder && <small>{path}</small>}
            </button>)}
            {!matches.length && <p>{term ? "No matches. Try another name or paste a full path." : "No subfolders here."}</p>}
          </div>
          {folder && <button className="task-primary" type="button" onClick={()=>select(folder.directory)}>Use this folder</button>}
        </>}
      {error && <p role="alert">{error}</p>}
    </dialog>}
  </>;
}
