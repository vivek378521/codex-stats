import { memo } from "react";

function hash(value: string): number {
  let result = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    result ^= value.charCodeAt(index);
    result = Math.imul(result, 16777619);
  }
  return result >>> 0;
}

interface AvatarProps {
  id: string;
  plain: boolean;
  label: string;
}

function AvatarComponent({ id, plain, label }: AvatarProps) {
  if (plain) {
    return (
      <span className="canvas-avatar canvas-avatar-plain" role="img" aria-label={`${label} identity`}>
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <circle cx="12" cy="8" r="3.5" fill="currentColor" />
          <path d="M4.5 20c1.4-4 4-6 7.5-6s6.1 2 7.5 6" fill="currentColor" />
        </svg>
      </span>
    );
  }
  const seed = hash(id);
  const color = ["#7267ec", "#1da591", "#c77639", "#be649d", "#448ad9"][seed % 5];
  const ears = ["M2 6V2h2v2h2v2h4V4h2V2h2v4", "M4 7V1h3v6h2V1h3v6", "M7 6V3H6V1h4v2H9v3"];
  return (
    <span className="canvas-avatar" style={{ color }} role="img" aria-label={label}>
      <svg viewBox="0 0 16 16" width="30" height="30" shapeRendering="crispEdges" aria-hidden="true">
        <path fill="currentColor" d={ears[(seed >>> 4) % ears.length]} />
        <path fill="currentColor" d="M2 5h12v2h2v5h-2v2h-2v2h-2v-2H6v2H4v-2H2v-2H0V7h2Z"/>
        <path fill="#171b35" d="M3 7h10v5H3Z"/>
        <path fill="#fff" d="M5 8h2v3H5zm4 0h2v3H9z"/>
      </svg>
    </span>
  );
}

export const Avatar = memo(AvatarComponent);
