import { KeyRound } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { accessCode } from "@/lib/api";
import { STROKE } from "@/lib/utils";

export function AccessCodeDialog({ open, onSubmit }: { open: boolean; onSubmit: () => void }) {
  const [code, setCode] = useState("");

  return (
    <Dialog open={open}>
      <DialogContent onEscapeKeyDown={(e) => e.preventDefault()}>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!code.trim()) return;
            accessCode.set(code.trim());
            setCode("");
            onSubmit();
          }}
        >
          <div className="flex items-center gap-3">
            <span className="grid size-10 place-items-center rounded-[12px] bg-accent text-accent-foreground">
              <KeyRound className="size-5" strokeWidth={STROKE.medium} aria-hidden="true" />
            </span>
            <div>
              <DialogTitle className="text-base font-semibold">Access code</DialogTitle>
              <DialogDescription className="text-sm text-muted-foreground">
                This demo is private. Enter the code you were given.
              </DialogDescription>
            </div>
          </div>
          <div className="space-y-1.5">
            <label htmlFor="access-code" className="text-sm font-medium">
              Code
            </label>
            <Input
              id="access-code"
              type="password"
              autoComplete="off"
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </div>
          <Button type="submit" className="w-full" disabled={!code.trim()}>
            Continue
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
