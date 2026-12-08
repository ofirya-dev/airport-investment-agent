# 0011. Conversation threads: SQLite behind the existing session seam, no LangGraph

Date: 2026-12-07. Status: accepted; storage on hosts without a persistent disk is in
[ADR 0012](0012-conversation-storage-dynamodb.md).

## Context

Refreshing the page lost the conversation. Analysts want a list of past conversations, several
questions answering at once, and to come back to a thread later and ask a follow-up with full
context. The agent already kept each conversation's model context in a `SessionStore`, in memory.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **SQLite thread store + a SQLite backend for `SessionStore`** | ~2 h | No new dependency; the agent loop is unchanged; one file to back up or inspect | One process writes it; not shared between instances |
| LangGraph with a checkpointer (`SqliteSaver`) | ~5 h | Thread persistence and resumable state come with the framework | Rewrites the agent loop as a graph for a storage need; a heavy dependency; our trace and grounding steps move into nodes |
| Browser storage only (localStorage) | ~1 h | No server state | Lost when the browser is cleared; the model context would have to be sent back by the client, which then controls what the model believes was said |
| Postgres or DynamoDB | ~3 h + infra | Shared by many instances; managed backups | A database to run and pay for, for a single-instance demo |

LangGraph's value is orchestration: long flows that pause for a human, branch, and resume
(ADR 0002). Keeping a conversation is a storage problem, and the `SessionStore` seam already
isolates it, so a backend class is enough.

## Decision

- `api.threads.ThreadStore` keeps threads and their turns in SQLite (`THREADS_DB`, default
  `.cache/threads.sqlite`). A turn stores the user's message and its events except text deltas,
  so a reopened thread renders as it did live.
- `agent.session.SqliteSessionBackend` saves each thread's model context (history items and
  grounding evidence) after every turn and loads it on first use, so a follow-up after a restart
  has full context.
- Thread ids are issued by the server (192 random bits) and are the only key; there is no list
  endpoint. The browser keeps the list of its own thread ids and titles.
- Threads answer independently: the browser keeps one stream per thread, and switching threads
  does not stop an answer. The server already refused overlapping turns only within one thread.
- Deleting a thread hides it from the user and from the API. Its rows are kept, like every
  thread, until 30 days after its last activity, for reviewing answer quality, then purged. The
  remove prompt asks only "Remove from your list?"; the retention is stated in [docs/data.md](../data.md#conversations-and-data-kept).
- Follow-up suggestions come from the last answer's tool results by fixed rules (no model call),
  so they are free and always answerable by the tools.
- Progress while answering comes from the tool calls in plain words, plus the model's reasoning
  summary when it sends one (it often does not on short questions).

## Data kept

| What | Where | Kept for | Who can read it |
|---|---|---|---|
| Questions, answers, tool results per thread | `threads`, `turns` tables | 30 days after last activity, deleted threads included | The client holding the thread id, through the API; operators with access to the file |
| Model context (history, evidence numbers) | `agent_sessions` table | Same | Operators only |
| Thread ids and titles | The user's browser (localStorage) | Until the user removes them or clears the browser | That browser |

No account, name or email is collected; questions can still contain personal data if a user
types it. Logs carry counts and timings only.

## Consequences

- One server process owns the file. More instances need a shared store (Postgres or DynamoDB)
  behind the same two classes.
- On the Lightsail demo the container's disk is replaced on every deployment, so threads lasted
  only until the next deployment there; ADR 0012 moves them to DynamoDB.
- Reviewing kept threads means reading the SQLite file on the server; there is no admin UI.

## What would change it

Multiple instances or a retention policy set by the client (then a managed database and an
export to the client's analytics store), or long multi-step flows that need to pause and resume
(then LangGraph or an orchestrator for those flows, keeping this store for chat history).
