import { Database } from "lucide-react";
import { Popover } from "radix-ui";
import type { SnapshotManifest } from "@/lib/types";
import { STROKE } from "@/lib/utils";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2019-01 to 2026-08 (monthly)" -> "Aug 2026"; quarterly "2025-Q2 to 2026-Q1" -> "2026 Q1". */
function coverageEnd(coverage: string): string | null {
  const end = /to (\d{4})-(\d{2}|Q\d)/.exec(coverage);
  if (!end) return null;
  const [, year, part] = end;
  if (part?.startsWith("Q")) return `${year} ${part}`;
  return `${MONTHS[Number(part) - 1] ?? part} ${year}`;
}

export function FreshnessBadge({ manifest }: { manifest: SnapshotManifest | null }) {
  if (!manifest) return null;
  const core = manifest.tables.find((t) => t.table === "t100_airport_month");
  const through = core ? coverageEnd(core.coverage) : null;
  const built = new Date(manifest.built_at).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });

  return (
    <Popover.Root>
      <Popover.Trigger
        className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-border bg-card/80 px-3 text-xs font-medium text-muted-foreground shadow-xs transition-colors outline-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/40"
        aria-label={`Data sources: data through ${through ?? "unknown"}, snapshot built ${built}`}
      >
        <span className="size-1.5 rounded-full bg-success" aria-hidden="true" />
        <Database className="size-3.5" strokeWidth={STROKE.medium} aria-hidden="true" />
        <span>
          <span className="hidden sm:inline">Data through </span>
          {through ?? "n/a"}
        </span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          sideOffset={8}
          className="z-50 w-[min(92vw,24rem)] rounded-[16px] border border-border bg-popover p-1.5 shadow-lg outline-none"
        >
          <div className="rounded-[10px] px-3 py-2.5">
            <p className="text-sm font-semibold">Data snapshot</p>
            <p className="text-xs text-muted-foreground">
              Built {built}. Every number comes from these public sources.
            </p>
          </div>
          <ul className="space-y-1">
            {manifest.tables.map((t) => (
              <li key={t.table} className="rounded-[10px] bg-muted/60 px-3 py-2">
                <a
                  href={t.url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-[0.8125rem] font-medium hover:underline"
                >
                  {t.title}
                </a>
                <p className="text-xs text-muted-foreground">
                  {t.coverage} · {t.kind === "api" ? "REST API" : "published file"}
                </p>
              </li>
            ))}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
