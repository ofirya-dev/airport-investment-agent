import { Plane, SquarePen } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { AccessCodeDialog } from "@/components/AccessCodeDialog";
import { Composer } from "@/components/Composer";
import { EmptyState, ExampleChips } from "@/components/EmptyState";
import { FreshnessBadge } from "@/components/FreshnessBadge";
import { MessageList } from "@/components/MessageView";
import { ReadAloudBar } from "@/components/ReadAloudBar";
import { ResultCards } from "@/components/ResultCards";
import { GroundingNotice, TracePanel } from "@/components/TracePanel";
import { MicButton, SpeakerToggle } from "@/components/VoiceControls";
import { Button } from "@/components/ui/button";
import { useChat } from "@/hooks/useChat";
import { MAX_RECORDING_S, useMicrophone, useReader } from "@/hooks/useVoice";
import { ApiError, getHealth, getSnapshot } from "@/lib/api";
import type { Health, SnapshotManifest } from "@/lib/types";
import { STROKE } from "@/lib/utils";

const formatClock = (s: number): string => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const reader = useReader(health?.voice.speak ?? false, setNotice);
  const readerRef = useRef(reader);
  readerRef.current = reader;
  const onAnswer = useCallback((text: string, messageId: string) => {
    if (readerRef.current.auto) void readerRef.current.play(messageId, text);
  }, []);
  const chat = useChat(onAnswer);
  const [draft, setDraft] = useState("");
  const [manifest, setManifest] = useState<SnapshotManifest | null>(null);
  const [snapshotNeedsCode, setSnapshotNeedsCode] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);

  const loadSnapshot = useCallback(() => {
    getSnapshot()
      .then((m) => {
        setManifest(m);
        setSnapshotNeedsCode(false);
      })
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) setSnapshotNeedsCode(true);
      });
  }, []);

  useEffect(loadSnapshot, [loadSnapshot]);
  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const last = chat.messages.at(-1);
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [chat.messages.length, last?.role === "assistant" ? last.text.length : 0]);

  const send = (text: string) => {
    reader.stop();
    setDraft("");
    setNotice(null);
    void chat.send(text);
  };

  const sendRef = useRef(send);
  sendRef.current = send;
  const mic = useMicrophone(
    useCallback((text: string) => sendRef.current(text), []),
    useCallback((message: string) => setNotice(message), []),
  );
  const micAvailable = mic.supported && (health?.voice.transcribe ?? false);

  return (
    <div className="app-backdrop flex h-dvh flex-col">
      <header className="sticky top-0 z-10 border-b border-border bg-background/70 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-4xl items-center justify-between gap-3 px-4">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="brand-mark grid size-8 shrink-0 place-items-center rounded-[10px] text-white shadow-sm">
              <Plane className="size-4" strokeWidth={STROKE.semibold} aria-hidden="true" />
            </span>
            <div className="min-w-0 leading-tight">
              <p className="truncate text-sm font-semibold tracking-tight">Airport Investment Analyst</p>
              <p className="truncate text-xs text-muted-foreground">US airports · terminal expansion signals</p>
            </div>
          </div>
          <div className="flex items-center gap-1.5">
            <FreshnessBadge manifest={manifest} />
            <SpeakerToggle
              on={reader.auto}
              speaking={reader.state.status !== "idle"}
              onToggle={reader.toggleAuto}
              onStop={reader.stop}
            />
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => void chat.reset()}
              disabled={chat.messages.length === 0}
              aria-label="New conversation"
              title="New conversation"
            >
              <SquarePen className="size-4" strokeWidth={STROKE.medium} aria-hidden="true" />
            </Button>
          </div>
        </div>
      </header>

      <main className="relative flex-1 overflow-y-auto">
        {chat.messages.length === 0 ? (
          <EmptyState onPick={send} />
        ) : (
          <div className="mx-auto max-w-4xl px-4 pt-8 pb-10">
            <MessageList
              messages={chat.messages}
              reading={{
                messageId: reader.state.messageId,
                sentence: reader.state.sentences[reader.state.sentence] ?? null,
              }}
              renderExtras={(m) => (
                <>
                  {m.status === "done" && m.text && <ReadAloudBar reader={reader} messageId={m.id} text={m.text} />}
                  <ResultCards tools={m.tools} />
                  <GroundingNotice message={m} />
                  <TracePanel message={m} />
                </>
              )}
            />
            {!chat.busy && (
              <div className="mt-10 border-t border-border pt-6">
                <p className="mb-3 text-center text-xs font-medium text-muted-foreground">Try another</p>
                <ExampleChips onPick={send} />
              </div>
            )}
            <div ref={bottom} />
          </div>
        )}
      </main>

      <footer className="relative px-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
        <div className="mx-auto max-w-3xl">
          <p
            role="status"
            className={
              notice
                ? "mb-2 px-3 text-center text-xs text-destructive"
                : mic.state === "recording"
                  ? "mb-2 px-3 text-center text-xs text-muted-foreground tabular-nums"
                  : "sr-only"
            }
          >
            {notice ??
              (mic.state === "recording"
                ? `Listening… ${formatClock(mic.seconds)} / ${formatClock(MAX_RECORDING_S)} · tap the mic to send`
                : chat.busy
                  ? "Answering"
                  : last?.role === "assistant" && last.status === "done"
                    ? "Answer ready"
                    : "")}
          </p>
          <Composer
            value={draft}
            onChange={setDraft}
            onSend={() => send(draft)}
            onStop={chat.stop}
            busy={chat.busy}
            tools={
              micAvailable ? <MicButton state={mic.state} onToggle={mic.toggle} disabled={chat.busy} /> : undefined
            }
          />
        </div>
      </footer>

      <AccessCodeDialog
        open={chat.needsAccessCode || snapshotNeedsCode}
        onSubmit={() => {
          loadSnapshot();
          if (chat.needsAccessCode) chat.retryWithCode();
        }}
      />
    </div>
  );
}
