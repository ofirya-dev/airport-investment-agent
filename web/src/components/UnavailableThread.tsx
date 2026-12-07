import { CloudOff, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { STROKE } from "@/lib/utils";

interface UnavailableThreadProps {
  title: string;
  reason: "gone" | "error";
  /** Put the conversation's first question back in the composer. */
  onAskAgain: (question: string) => void;
  onRetry: () => void;
  onRemove: () => void;
}

/** A listed conversation that could not be opened, said plainly, with what can be done next. */
export function UnavailableThread({ title, reason, onAskAgain, onRetry, onRemove }: UnavailableThreadProps) {
  const question = title.replace(/…$/, "");
  return (
    <div className="mx-auto flex h-full max-w-md flex-col items-center justify-center gap-3 px-6 text-center">
      <span className="grid size-10 place-items-center rounded-full bg-muted text-muted-foreground">
        <CloudOff className="size-5" strokeWidth={STROKE.regular} aria-hidden="true" />
      </span>
      <h2 className="text-base font-semibold tracking-tight">
        {reason === "gone" ? "This conversation is no longer stored" : "This conversation could not be opened"}
      </h2>
      <p className="text-sm text-muted-foreground">
        {reason === "gone"
          ? "Conversations are kept for 30 days. Earlier versions of this demo also lost them when it was updated. Its title is all that is left in this browser."
          : "The server did not answer. Check the connection and try again."}
      </p>
      <p className="w-full rounded-[12px] bg-muted/60 px-3 py-2 text-sm">{title}</p>
      <div className="flex flex-wrap justify-center gap-2">
        {reason === "gone" ? (
          <Button size="sm" onClick={() => onAskAgain(question)}>
            Ask it again
          </Button>
        ) : (
          <Button size="sm" onClick={onRetry}>
            <RotateCw className="size-3.5" strokeWidth={STROKE.medium} aria-hidden="true" />
            Try again
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={onRemove}>
          Remove from the list
        </Button>
      </div>
    </div>
  );
}
