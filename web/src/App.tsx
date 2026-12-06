import { PanelLeft, SquarePen } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { AccessCodeDialog } from "@/components/AccessCodeDialog";
import { Composer } from "@/components/Composer";
import { CopyButton } from "@/components/CopyButton";
import { EmptyState, ExampleChips } from "@/components/EmptyState";
import { FreshnessBadge } from "@/components/FreshnessBadge";
import { TooltipProvider } from "@/components/InfoTip";
import { MessageList } from "@/components/MessageView";
import { ReadAloudBar } from "@/components/ReadAloudBar";
import { ResultCards } from "@/components/ResultCards";
import { GroundingNotice, TracePanel } from "@/components/TracePanel";
import { MicButton, SpeakerToggle } from "@/components/VoiceControls";
import { Button } from "@/components/ui/button";
import { ThreadSidebar } from "@/components/ThreadSidebar";
import { useThreads } from "@/hooks/useThreads";
import { MAX_RECORDING_S, useMicrophone, useReader } from "@/hooks/useVoice";
import { ApiError, getHealth, getSnapshot } from "@/lib/api";
import { followUps } from "@/lib/suggestions";
import type { Health, SnapshotManifest } from "@/lib/types";
import { STROKE, cn } from "@/lib/utils";

const formatClock = (s: number): string => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const reader = useReader(health?.voice.speak ?? false, setNotice);
  const readerRef = useRef(reader);
  readerRef.current = reader;
  const activeKeyRef = useRef("");
  const onAnswer = useCallback((text: string, messageId: string, threadKey: string) => {
    // Auto-read only the conversation on screen; answers in other threads wait for a click.
    if (readerRef.current.auto && threadKey === activeKeyRef.current) void readerRef.current.play(messageId, text);
  }, []);
  const threads = useThreads(onAnswer);
  const chat = threads.active;
  activeKeyRef.current = chat.key;
  const [sidebarOpen, setSidebarOpen] = useState(false);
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
  }, [chat.key, chat.messages.length, last?.role === "assistant" ? last.text.length : 0]);

  /** Ask in the open conversation (a follow-up, or the first question of a new one). */
  const send = (text: string, key?: string) => {
    reader.stop();
    setDraft("");
    setNotice(null);
    void threads.send(text, key);
  };

  /** A new question from the examples: it gets its own conversation. */
  const ask = (text: string) => send(text, chat.messages.length ? threads.startNew() : chat.key);

  const open = (key: string) => {
    reader.stop();
    setNotice(null);
    setSidebarOpen(false);
    threads.select(key);
  };

  const startNew = () => {
    reader.stop();
    setNotice(null);
    setSidebarOpen(false);
    threads.startNew();
  };

  const suggestions = last?.role === "assistant" && last.status === "done" ? followUps(last) : [];

  const sendRef = useRef(send);
  sendRef.current = send;
  const mic = useMicrophone(
    useCallback((text: string) => sendRef.current(text), []),
    useCallback((message: string) => setNotice(message), []),
  );
  const micAvailable = mic.supported && (health?.voice.transcribe ?? false);

  return (
    <TooltipProvider>
      <div className="app-backdrop flex h-dvh">
        <aside className="hidden w-72 shrink-0 border-r border-border bg-background/60 backdrop-blur-md lg:block">
          <ThreadSidebar
            threads={threads.threads}
            activeKey={chat.key}
            onSelect={open}
            onNew={startNew}
            onRemove={threads.remove}
          />
        </aside>
        {sidebarOpen && (
          <div className="fixed inset-0 z-30 lg:hidden" role="dialog" aria-modal="true" aria-label="Conversations">
            <button
              type="button"
              className="absolute inset-0 bg-foreground/20 backdrop-blur-[2px]"
              onClick={() => setSidebarOpen(false)}
              aria-label="Close the conversation list"
            />
            <div className="absolute inset-y-0 left-0 w-80 max-w-[85%] border-r border-border bg-background shadow-xl">
              <ThreadSidebar
                threads={threads.threads}
                activeKey={chat.key}
                onSelect={open}
                onNew={startNew}
                onRemove={threads.remove}
              />
            </div>
          </div>
        )}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-10 border-b border-border bg-background/70 backdrop-blur-md">
            <div className="mx-auto flex h-14 max-w-4xl items-center justify-between gap-3 px-4">
              <div className="flex min-w-0 items-center gap-2.5">
                <Button
                  variant="ghost"
                  size="icon-sm"
                  className="-ml-1.5 lg:hidden"
                  onClick={() => setSidebarOpen(true)}
                  aria-label="Show conversations"
                  title="Conversations"
                >
                  <PanelLeft className="size-4" strokeWidth={STROKE.medium} aria-hidden="true" />
                </Button>
                <button
                  type="button"
                  onClick={startNew}
                  className="-m-1 flex min-w-0 items-center gap-2.5 rounded-[12px] p-1 text-left outline-none focus-visible:ring-[3px] focus-visible:ring-ring/40"
                  aria-label="Airport Investment Analyst: start a new conversation"
                  title="Start a new conversation"
                >
                  <img src="/art/logo.png" alt="" width={32} height={32} className="size-8 shrink-0" />
                  <div className="min-w-0 leading-tight">
                    <p className="truncate text-sm font-semibold tracking-tight">Airport Investment Analyst</p>
                    <p className="truncate text-xs text-muted-foreground">US airports · terminal expansion signals</p>
                  </div>
                </button>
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
                  onClick={startNew}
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
            {chat.messages.length === 0 && !chat.loaded ? (
              <p className="flex h-full items-center justify-center text-sm text-muted-foreground">Opening the conversation…</p>
            ) : chat.messages.length === 0 ? (
              <EmptyState onPick={send} />
            ) : (
              <div className="mx-auto max-w-4xl px-4 pt-8 pb-10">
                <MessageList
                  messages={chat.messages}
                  renderExtras={(m) => (
                    <>
                      {m.status === "done" && m.text && (
                        <div className="flex items-center gap-2">
                          <ReadAloudBar reader={reader} messageId={m.id} text={m.text} />
                          <CopyButton text={m.text} />
                        </div>
                      )}
                      <ResultCards tools={m.tools} />
                      <GroundingNotice message={m} />
                      <TracePanel message={m} />
                    </>
                  )}
                />
                {!chat.busy && (
                  <div className="mt-10 border-t border-border pt-6">
                    {suggestions.length > 0 && (
                      <>
                        <p className="mb-3 text-center text-xs font-medium text-muted-foreground">Follow up</p>
                        <ExampleChips onPick={send} questions={suggestions} label="Follow-up questions" />
                      </>
                    )}
                    <p className={cn("mb-3 text-center text-xs font-medium text-muted-foreground", suggestions.length > 0 && "mt-6")}>
                      New question
                    </p>
                    <ExampleChips onPick={ask} />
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
                onStop={() => threads.stop()}
                busy={chat.busy}
                tools={
                  micAvailable ? <MicButton state={mic.state} onToggle={mic.toggle} disabled={chat.busy} /> : undefined
                }
              />
            </div>
          </footer>
        </div>

        <AccessCodeDialog
          open={threads.needsAccessCode || snapshotNeedsCode}
          onSubmit={() => {
            loadSnapshot();
            if (threads.needsAccessCode) threads.retryWithCode();
          }}
        />
      </div>
    </TooltipProvider>
  );
}
