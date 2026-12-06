import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";
import { IconSwap } from "@/components/IconSwap";
import { Button } from "@/components/ui/button";
import { STROKE } from "@/lib/utils";

/** Copies an answer (as Markdown, so tables and bold survive a paste) and confirms with a tick. */
export function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!copied && !failed) return;
    const timer = window.setTimeout(() => {
      setCopied(false);
      setFailed(false);
    }, 2000);
    return () => window.clearTimeout(timer);
  }, [copied, failed]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      return;
    } catch {
      // The Clipboard API is blocked (permission, embedded frame or plain http): fall back below.
    }
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    const ok = document.execCommand("copy"); // deprecated, but the one path left when the API is blocked
    area.remove();
    if (ok) setCopied(true);
    else setFailed(true);
  };

  return (
    <Button
      variant="ghost"
      size="icon-sm"
      className="size-8 rounded-full border border-border bg-card/80 text-muted-foreground shadow-xs hover:text-foreground"
      onClick={() => void copy()}
      aria-label={copied ? "Answer copied" : failed ? "Copying was blocked by the browser" : "Copy the answer"}
      title={copied ? "Copied" : failed ? "The browser blocked copying; select the text instead" : "Copy the answer"}
    >
      <IconSwap
        on={copied}
        onIcon={<Check className="size-3.5 text-success" strokeWidth={STROKE.semibold} />}
        offIcon={<Copy className="size-3.5" strokeWidth={STROKE.medium} />}
      />
      <span className="sr-only" aria-live="polite">
        {copied ? "Copied" : failed ? "Copying was blocked by the browser" : ""}
      </span>
    </Button>
  );
}
