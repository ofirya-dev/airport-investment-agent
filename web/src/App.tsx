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
import { LevelMeter } from "@/components/LevelMeter";
import { ThreadSidebar } from "@/components/ThreadSidebar";
import { UnavailableThread } from "@/components/UnavailableThread";
import { useThreads } from "@/hooks/useThreads";
import { MAX_RECORDING_S, type TranscriptMeta, useMicrophone, useReader } from "@/hooks/useVoice";
import { ApiError, getHealth, getSnapshot } from "@/lib/api";
import { followUps } from "@/lib/suggestions";
import type { Health, SnapshotManifest } from "@/lib/types";
import { STROKE, cn } from "@/lib/utils";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const reader = useReader(health?.voice.speak ?? false, setNotice);
  const readerRef = useRef(reader);
  readerRef.current = reader;
  const activeKeyRef = useRef("");
  // One audio activity at a time: while the microphone is in use nothing is read aloud, so the
  // recording never picks up the speaker.
  const micBusyRef = useRef(false);
  const onAnswer = useCallback((text: string, messageId: string, threadKey: string) => {
    // Auto-read only the conversation on screen; answers in other threads wait for a click.
    if (micBusyRef.current) return;
    if (readerRef.current.auto && threadKey === activeKeyRef.current) void readerRef.current.play(messageId, text);
  }, []);
  const threads = useThreads(onAnswer);
  const chat = threads.active;
  activeKeyRef.current = chat.key;
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [draft, setDraft] = useState("");
  // The draft came from a recording ("cut": the recording reached its time limit).
  const [fromVoice, setFromVoice] = useState<false | "full" | "cut">(false);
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
  // Answers still being worked on or printed, and answers whose printing the reader skipped.
  const [working, setWorking] = useState<Readonly<Record<string, boolean>>>({});
  const onWorking = useCallback(
    (id: string, on: boolean) => setWorking((w) => (Boolean(w[id]) === on ? w : { ...w, [id]: on })),
    [],
  );
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set());
  // The next question waits until the answer on screen has finished printing.
  const answering = chat.busy || (last?.role === "assistant" && working[last.id] === true);
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [chat.key, chat.messages.length, last?.role === "assistant" ? last.text.length : 0]);

  /** Ask in the open conversation (a follow-up, or the first question of a new one). */
  const send = (text: string, key?: string) => {
    if (micBusyRef.current) {
      setNotice(
        mic.state === "transcribing"
          ? "Wait for the recording to become text, check it, then send."
          : "Finish the recording first: tap the microphone to stop, check the text, then send.",
      );
      return;
    }
    if (answering && key === undefined) {
      setNotice("Wait for the answer to finish, or press stop to show it all now.");
      return;
    }
    reader.stop();
    setDraft("");
    setFromVoice(false);
    setNotice(null);
    void threads.send(text, key);
  };

  /** A new question from the examples: it gets its own conversation. */
  const ask = (text: string) => send(text, chat.messages.length ? threads.startNew() : chat.key);

  const open = (key: string) => {
    reader.stop();
    if (mic.state === "recording") mic.toggle(); // its text still lands in the composer
    setNotice(null);
    setSidebarOpen(false);
    threads.select(key);
  };

  const startNew = () => {
    reader.stop();
    if (mic.state === "recording") mic.toggle();
    setNotice(null);
    setSidebarOpen(false);
    threads.startNew();
  };

  /** Stop: end the answer if it is still coming, else show the rest of it at once. */
  const stop = () => {
    if (chat.busy) threads.stop();
    else if (last?.role === "assistant") setSkipped((s) => new Set(s).add(last.id));
  };

  const previousQuestion = chat.messages.findLast((m) => m.role === "user")?.text;
  const suggestions =
    last?.role !== "assistant"
      ? []
      : last.status === "done"
        ? followUps(last)
        : last.status === "error" && previousQuestion
          ? [previousQuestion]
          : [];

  // A recording becomes text in the composer, added to anything already typed, to check and send.
  const mic = useMicrophone(
    useCallback((text: string, meta: TranscriptMeta) => {
      setDraft((current) => (current.trim() ? `${current.trimEnd()} ${text}` : text));
      setFromVoice(meta.cutAtLimit ? "cut" : "full");
      setNotice(null);
      requestAnimationFrame(() => {
        const field = document.getElementById("chat-input") as HTMLTextAreaElement | null;
        field?.focus();
        field?.setSelectionRange(field.value.length, field.value.length);
      });
    }, []),
    useCallback((message: string) => setNotice(message), []),
  );
  const micAvailable = mic.supported && (health?.voice.transcribe ?? false);
  const micBusy = mic.state !== "idle";
  micBusyRef.current = micBusy;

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
            {chat.messages.length === 0 && chat.unavailable ? (
              <UnavailableThread
                title={chat.title}
                reason={chat.unavailable}
                onAskAgain={setDraft}
                onRetry={() => threads.retryLoad(chat.key)}
                onRemove={() => threads.remove(chat.key)}
              />
            ) : chat.messages.length === 0 && !chat.loaded ? (
              <p className="flex h-full items-center justify-center text-sm text-muted-foreground">Opening the conversation…</p>
            ) : chat.messages.length === 0 ? (
              <EmptyState onPick={send} />
            ) : (
              <div className="mx-auto max-w-4xl px-4 pt-8 pb-10">
                <MessageList
                  messages={chat.messages}
                  skipped={skipped}
                  onWorking={onWorking}
                  renderExtras={(m) => (
                    <>
                      {m.status === "done" && m.text && (
                        <div className="flex items-center gap-2">
                          <ReadAloudBar
                            reader={reader}
                            messageId={m.id}
                            text={m.text}
                            blocked={micBusy ? "Finish the recording first" : undefined}
                          />
                          <CopyButton text={m.text} />
                        </div>
                      )}
                      <ResultCards tools={m.tools} />
                      <GroundingNotice message={m} />
                      <TracePanel message={m} />
                    </>
                  )}
                />
                {!answering && (
                  <div className="mt-10 border-t border-border pt-6">
                    {suggestions.length > 0 && (
                      <>
                        <p className="mb-3 text-center text-xs font-medium text-muted-foreground">
                          {last?.role === "assistant" && last.status === "error" ? "Try again" : "Follow up"}
                        </p>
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
                    : mic.state !== "idle" || (fromVoice && draft)
                      ? "mb-2 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 px-3 text-xs text-muted-foreground tabular-nums"
                      : "sr-only"
                }
              >
                {notice ??
                  (mic.state === "recording" ? (
                    <>
                      <span>Listening… tap the mic to stop</span>
                      {mic.analyser && <LevelMeter analyser={mic.analyser} />}
                    </>
                  ) : mic.state === "starting" ? (
                    "Starting the microphone…"
                  ) : mic.state === "transcribing" ? (
                    "Turning your recording into text…"
                  ) : fromVoice && draft ? (
                    fromVoice === "cut" ? (
                      `The recording stopped at the ${MAX_RECORDING_S}-second limit. Check the text, add what is missing, then send.`
                    ) : (
                      "From your recording: check the text, edit it if needed, then send."
                    )
                  ) : answering
                      ? "Answering"
                      : last?.role === "assistant" && last.status === "done"
                        ? "Answer ready"
                        : "")}
              </p>
              <Composer
                value={draft}
                onChange={setDraft}
                onSend={() => send(draft)}
                onStop={stop}
                busy={answering}
                tools={
                  micAvailable ? (
                    <MicButton
                      state={mic.state}
                      onToggle={() => {
                        if (mic.state === "idle") {
                          setNotice(null); // a new try clears the last error
                          reader.stop(); // the microphone must not record the answer being read
                        }
                        mic.toggle();
                      }}
                    />
                  ) : undefined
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
