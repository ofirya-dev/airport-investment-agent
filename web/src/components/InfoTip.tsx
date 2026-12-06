import { Info } from "lucide-react";
import { Tooltip } from "radix-ui";
import type { ReactNode } from "react";
import { STROKE, cn } from "@/lib/utils";

/**
 * A small (i) that explains a technical term on hover or keyboard focus. It is its own button, so
 * it can sit next to a clickable card without nesting interactive elements.
 */
export function InfoTip({ term, children, className }: { term: string; children: ReactNode; className?: string }) {
  return (
    <Tooltip.Root delayDuration={120}>
      <Tooltip.Trigger asChild>
        <button
          type="button"
          aria-label={`What is ${term}?`}
          className={cn(
            "relative z-10 inline-grid size-5 shrink-0 place-items-center rounded-full text-muted-foreground outline-none transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:ring-[3px] focus-visible:ring-ring/40",
            className,
          )}
          onClick={(e) => e.preventDefault()}
        >
          <Info className="size-3.5" strokeWidth={STROKE.medium} aria-hidden="true" />
        </button>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side="top"
          sideOffset={6}
          collisionPadding={12}
          className="tooltip-content z-50 max-w-72 rounded-[12px] border border-border bg-popover px-3 py-2.5 text-left text-xs leading-5 text-popover-foreground shadow-lg"
        >
          <p className="mb-0.5 font-semibold text-foreground">{term}</p>
          {children}
          <Tooltip.Arrow className="fill-popover" width={10} height={5} />
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export const TooltipProvider = Tooltip.Provider;
