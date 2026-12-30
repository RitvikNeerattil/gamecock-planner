import type { ReactNode } from "react";

/** Drawn on a 16 by 16 grid with one stroke width. Always decorative: the text says it too. */
const shapes = {
  check: <path d="M3 8.5 6.5 12 13 4.5" />,
  clock: <><circle cx="8" cy="8" r="6" /><path d="M8 4.5V8l2.5 1.5" /></>,
  open: <circle cx="8" cy="8" r="6" strokeDasharray="2.6 2.1" />,
  advisor: <><circle cx="8" cy="5" r="2.75" /><path d="M2.5 14c.4-3 2.6-4.5 5.5-4.5s5.1 1.5 5.5 4.5" /></>,
  swap: <path d="M2.5 5.5h10m-3-3 3 3-3 3M13.5 10.5h-10m3-3-3 3 3 3" />,
  warning: <path d="M8 2 1.8 13.5h12.4zM8 6.5v3.2M8 11.6v.1" />,
  info: <><circle cx="8" cy="8" r="6" /><path d="M8 7.4v3.6M8 5v.1" /></>,
  slash: <><circle cx="8" cy="8" r="6" /><path d="m3.8 3.8 8.4 8.4" /></>,
  shield: <path d="M8 1.8 13 3.6v4c0 3.2-2 5.4-5 6.6-3-1.2-5-3.4-5-6.6v-4zM5.6 8l1.8 1.8 3.2-3.4" />,
  lock: <><rect x="3" y="7" width="10" height="7" rx="1" /><path d="M5.2 7V5a2.8 2.8 0 0 1 5.6 0v2" /></>,
  arrow: <path d="M2.5 8h11m-4.2-4.2L13.5 8l-4.2 4.2" />,
  hourglass: <path d="M4 2h8M4 14h8M5 2c0 3.5 6 4 6 6s-6 2.5-6 6M11 2c0 3.5-6 4-6 6s6 2.5 6 6" />,
  external: <path d="M6.5 3H3v10h10V9.5M9 2.5h4.5V7M13.2 2.8 7.5 8.5" />,
  chevron: <path d="m5.5 3 5 5-5 5" />,
  choice: <><circle cx="8" cy="8" r="6" /><circle cx="8" cy="8" r="2" fill="currentColor" /></>,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof shapes;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"
      focusable="false">
      {shapes[name]}
    </svg>
  );
}
