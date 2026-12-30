import { IconButton } from "./IconButton";
import { RoomActions, roomStatus } from "./Comms";
import { requestLaunch } from "./Terminals";
import { memo, type CSSProperties } from "react";
import type { NodeProps } from "@xyflow/react";
import type { ProjectFlowNode } from "./layout";

function ProjectNodeComponent({ data }: NodeProps<ProjectFlowNode>) {
  const { label, key, working, waiting, done, total, collapsed, onToggle } = data;
  return (
    <div
      className={"project-group" + (data.room ? " comms-frame" : "")}
      style={{ "--project-hue": data.hue } as CSSProperties}
    >
      <div className="project-group-head">
        {data.room ? (
          <b>◉</b>
        ) : (
          <svg className="project-folder" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M2 6a3 3 0 0 1 3-3h4l3 3h7a3 3 0 0 1 3 3v1H2Z" opacity=".6" />
            <rect x="2" y="8" width="20" height="13" rx="3" />
          </svg>
        )}
        <strong className="project-label" title={label}>
          {label}
        </strong>
        {!data.room && <IconButton icon="expand" className="project-fit nodrag" title="Fit project"
          aria-label={`Fit project ${label}`} onClick={data.fit} />}
        <IconButton
          icon={collapsed ? "next" : "down"}
          className="project-toggle nodrag"
          aria-expanded={!collapsed}
          aria-label={`${collapsed ? "Expand" : "Collapse"} ${label}`}
          onClick={(event) => {
            event.stopPropagation();
            onToggle(key);
          }}
        />
        {data.room && <RoomActions room={data.room} />}
        {data.room ? (
          <div className="comms-line nodrag">
            <button
              onClick={() => window.dispatchEvent(new CustomEvent("open-comms", { detail: data.room!.id }))}
            >
              {data.room.members.length} {data.room.members.length === 1 ? "member" : "members"} ·{" "}
              {roomStatus(data.room)}
            </button>
            <button onClick={() => requestLaunch("", false, data.room!.id)}>+ Add agent</button>
          </div>
        ) : (
          <span className="project-counts">
            <span>
              {total} {total === 1 ? "session" : "sessions"}
            </span>
            {working > 0 && <span>{working} working</span>}
            {data.repeating > 0 && <span className="is-repeating">{data.repeating} repeating</span>}
            {waiting > 0 && <span className="is-attention">{waiting} waiting</span>}
            {done > 0 && (
              <span>
                {done} turn{done === 1 ? "" : "s"} ended
              </span>
            )}
          </span>
        )}
      </div>
      {data.room && !total && !collapsed && <p>Drop a session here to join</p>}
    </div>
  );
}

export const ProjectNode = memo(ProjectNodeComponent);
