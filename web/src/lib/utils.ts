import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

/** Stroke widths matched to the text weight an icon sits next to. */
export const STROKE = { regular: 1.75, medium: 2, semibold: 2.25 } as const;

export function pct(value: number | null | undefined, digits = 1): string {
  return value == null ? "n/a" : `${(value * 100).toFixed(digits)}%`;
}

export function num(value: number | null | undefined, digits = 0): string {
  return value == null
    ? "n/a"
    : value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function compact(value: number | null | undefined): string {
  return value == null
    ? "n/a"
    : value.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 });
}
