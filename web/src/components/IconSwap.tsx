import type { ReactNode } from "react";

/** Cross-fades between two icons; the outgoing one blurs as it fades (see .icon-swap). */
export function IconSwap({ on, onIcon, offIcon }: { on: boolean; onIcon: ReactNode; offIcon: ReactNode }) {
  return (
    <span className="icon-swap" aria-hidden="true">
      <span data-hidden={!on}>{onIcon}</span>
      <span data-hidden={on}>{offIcon}</span>
    </span>
  );
}
