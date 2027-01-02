import { useEffect, useState } from "react";
import { api } from "./api";

type Preview = { directory: string; status: string; diff: string };

export function SessionChanges({id}: {id: string}) {
  const [revision, refresh] = useState(0);
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setPreview(undefined);
    setError("");
    api<Preview>("session-changes", {id})
      .then(data => { if (current) setPreview(data); })
      .catch(e => { if (current) setError(e.message); });
    return () => { current = false; };
  }, [id, revision]);

  return <section className="session-changes" aria-label="Repository changes">
    <header><strong>Repository changes</strong>
      <button disabled={!preview && !error} onClick={() => refresh(revision + 1)}>Refresh diff</button>
    </header>
    <small>Current uncommitted edits from all sessions. Untracked files are listed only.</small>
    {preview ? <>
      <p>{preview.directory}</p>
      {preview.status || preview.diff ? <pre>{preview.status}
        {preview.diff.split("\n").map((line, i) =>
          <span key={i} className={line.startsWith("diff --git ") ? "file" :
            line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" :
            line.startsWith("@@") ? "hunk" : ""}>{line}{"\n"}</span>)}
      </pre> : <p>Clean working tree</p>}
    </> : <p role="status">{error || "Reading Git changes…"}</p>}
  </section>;
}
