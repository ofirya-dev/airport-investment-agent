import type * as React from "react";
import { cn } from "@/lib/utils";

/** Outer radius 20px with 6px padding, so the inner panel uses 20 - 6 = 14px. */
export function Card({ className, ...props }: React.ComponentProps<"section">) {
  return (
    <section
      className={cn(
        "rounded-[20px] border border-border bg-card/70 p-1.5 shadow-[0_1px_2px_rgb(15_23_42/0.04)] backdrop-blur",
        className,
      )}
      {...props}
    />
  );
}

export function CardInner({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      className={cn("rounded-[14px] border border-border bg-card px-4 py-3.5", className)}
      {...props}
    />
  );
}

export function CardHeader({ className, ...props }: React.ComponentProps<"header">) {
  return (
    <header
      className={cn("flex items-start justify-between gap-3 px-3 pt-2 pb-2.5", className)}
      {...props}
    />
  );
}

export function CardTitle({ className, ...props }: React.ComponentProps<"h3">) {
  return <h3 className={cn("text-sm font-semibold tracking-tight", className)} {...props} />;
}

export function CardDescription({ className, ...props }: React.ComponentProps<"p">) {
  return <p className={cn("text-xs text-muted-foreground", className)} {...props} />;
}
