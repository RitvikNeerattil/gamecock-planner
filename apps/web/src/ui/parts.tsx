"use client";

import { useId, useRef, type ReactNode } from "react";

import { Icon, type IconName } from "./icons";

export type Tone = "accent" | "ok" | "progress" | "review" | "error" | "plain";

export function Badge({ tone, icon, children }: {
  tone: Tone; icon: IconName; children: ReactNode;
}) {
  return (
    <span className={`badge badge-${tone}`}>
      <Icon name={icon} />
      <span>{children}</span>
    </span>
  );
}

/** A message in the page. `alert` is for errors, which a screen reader reads at once. */
export function Notice({ tone, icon, title, alert = false, children }: {
  tone: Tone; icon: IconName; title?: ReactNode; alert?: boolean; children?: ReactNode;
}) {
  return (
    <div className={`notice notice-${tone}`} role={alert ? "alert" : undefined}>
      <Icon name={icon} />
      <div className="notice-body">
        {title && <p className="notice-title">{title}</p>}
        {children}
      </div>
    </div>
  );
}

export function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}{" "}<Icon name="external" /><span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

/** A real file input, so the keyboard and screen readers get the browser's own control. */
export function FileButton({ accept, className = "button", disabled, onFile, children }: {
  accept: string; className?: string; disabled?: boolean; onFile: (file: File) => void;
  children: ReactNode;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  return (
    <span className="file-button">
      <input ref={input} id={id} type="file" accept={accept} disabled={disabled}
        onChange={(event) => {
          const file = event.target.files?.[0];
          // Cleared so that picking the same file again still counts as a change.
          event.target.value = "";
          if (file) onFile(file);
        }} />
      <label htmlFor={id} className={className}>{children}</label>
    </span>
  );
}

/** Text that opens and closes more of the page. */
export function Disclosure({ summary, children, open }: {
  summary: ReactNode; children: ReactNode; open?: boolean;
}) {
  return (
    <details className="disclosure" open={open}>
      <summary><Icon name="chevron" /><span>{summary}</span></summary>
      <div className="disclosure-body">{children}</div>
    </details>
  );
}
