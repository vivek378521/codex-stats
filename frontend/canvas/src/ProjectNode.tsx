import { memo } from "react";
import type { NodeProps } from "@xyflow/react";
import type { ProjectFlowNode } from "./layout";

function ProjectNodeComponent({ data }: NodeProps<ProjectFlowNode>) {
  const { label, key, working, waiting, done, total, collapsed, onToggle } = data;
  return (
    <div className="project-group">
      <div className="project-group-head">
        <button
          type="button"
          className="project-toggle"
          aria-expanded={!collapsed}
          aria-label={`${collapsed ? "Expand" : "Collapse"} ${label}`}
          onClick={(event) => {
            event.stopPropagation();
            onToggle(key);
          }}
        >
          {collapsed ? "▸" : "▾"}
        </button>
        <strong className="project-label">{label}</strong>
        <span className="project-counts">
          {working > 0 && <span>{working} working</span>}
          {waiting > 0 && <span className="is-attention">{waiting} waiting</span>}
          {done > 0 && <span>{done} done</span>}
          <span>{total} {total === 1 ? "session" : "sessions"}</span>
        </span>
      </div>
    </div>
  );
}

export const ProjectNode = memo(ProjectNodeComponent);
