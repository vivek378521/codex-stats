import type { ComponentPropsWithoutRef } from "react";

const paths = {
  close: "M6 6l12 12M18 6 6 18",
  expand: "M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5",
  open: "M5 19 19 5M6 5h13v13",
  plus: "M5 12h14M12 5v14",
  minus: "M5 12h14",
  previous: "M15.5 5l-7 7 7 7",
  next: "M8.5 5l7 7-7 7",
  down: "M5 8.5l7 7 7-7",
  focus: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  more: "M5 12h.01M12 12h.01M19 12h.01",
};

type Props = Omit<ComponentPropsWithoutRef<"button">, "children"> & { icon: keyof typeof paths };

export function IconButton({ icon, className = "", ...props }: Props) {
  return (
    <button type="button" className={`icon-button ${className}`.trim()} {...props}>
      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" strokeWidth={icon === "more" ? 3.5 : 2} strokeLinecap="round" strokeLinejoin="round">
        <path d={paths[icon]} />
      </svg>
    </button>
  );
}
