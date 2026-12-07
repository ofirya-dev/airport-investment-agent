# 0012. Conversation storage on the hosted demo: DynamoDB

Date: 2026-12-07. Status: accepted and deployed on the demo, 2026-12-07.

Approved-by: owner, 2026-12-07: "מאשר (מומלץ)" (approve, recommended), answering the request to
create the stack (table and IAM user), create the user's access key and pass it to Lightsail.

## Context

ADR 0011 stores threads and the agent's model context in SQLite. The Lightsail container has no
persistent disk, so every deployment (three on 2026-12-07) erased all conversations on the demo.
The browser still listed them; opening one returned 404 and it vanished from the list. The
README promised 30-day retention, which the demo did not keep.

## Options

| Option | Pros | Cons |
|---|---|---|
| **DynamoDB, one table, TTL for retention** | No server; pay per request (cents a month here); TTL does the 30-day purge; encryption at rest and point-in-time recovery; IAM can limit access to the one table | Needs credentials in the container; a second store implementation to test |
| Postgres (RDS or Lightsail database) | Familiar SQL; one store for everything | About USD 15 a month and a server to run, for one small table |
| SQLite replicated to S3 (Litestream) | Code unchanged | Still one writer; a sidecar process in the container; restore on every start |
| Keep SQLite, say "until the next deployment" | No work | The demo loses every conversation on each update |

## Decision

- `airport_agent.dynamo` implements the same thread store and session backend over one table
  (`pk` = thread id; `sk` = `thread`, `turn#000001`..., `session`). The app uses it when
  `THREADS_TABLE` is set; SQLite stays the default for local runs and tests.
- Retention: every item carries `expires_at` = last write + 30 days and DynamoDB TTL deletes it.
  Reads treat expired items as gone, since TTL deletes within days, not to the second. A thread
  active for more than 30 days loses its oldest turns first.
- Items are compressed (a DynamoDB item holds at most 400 KB); an oversized turn drops its tool
  results, as the SQLite store does.
- Access: an IAM user that may only `GetItem`, `PutItem`, `UpdateItem` and `Query` on this
  table (no scan, no delete). Lightsail containers cannot assume an IAM role, so its access key
  is passed like the other keys: in the deployment's environment, never in the image or the
  repository. On ECS Fargate (ADR 0010) a task role would replace the key.
- `deploy/dynamodb-threads.yaml` (CloudFormation) creates the table and the user; the access
  key is created separately so it never appears in stack outputs.

## Data kept

| What | Where | Kept for | Who can read it |
|---|---|---|---|
| Questions, answers, tool results per thread | Table items `thread`, `turn#…` | 30 days after the item was written; deleted threads included | The client holding the thread id, through the API; account operators |
| Model context (history, evidence numbers) | Table item `session` | Same | Account operators only |

Region eu-central-1, encrypted at rest with an AWS-owned key. Point-in-time recovery keeps 35
days of backups, so a removed item can still exist in a backup for up to 35 days after its
removal. No account, name or email is collected; questions can still contain personal data if a
user types it.

## Risk to users' data

- Confidentiality: the same as ADR 0011 (192-bit thread ids, no list endpoint), plus one
  long-lived access key in the Lightsail deployment. If it leaked, the holder could read and
  write conversations in this table only. Mitigation: least-privilege policy, key rotation by
  replacing it in the deployment, and deleting the user on teardown.
- Integrity: writes are conditional (a turn needs an existing thread); sequence numbers come
  from one atomic update.
- Availability: better than today; conversations survive deployments and restarts.

## Checks

`tests/test_dynamo.py` runs the store against moto (in-process DynamoDB): restart, unguessable
ids, delete keeps items, conditional writes, expiry, oversized turns, session restore, and the
setting that selects the store. After rollout: a conversation is created, the service is
redeployed, and the conversation reopens with a follow-up that keeps its context.

## Rollout and rollback

1. With approval: deploy the stack, create the user's access key, add `THREADS_TABLE`,
   `AWS_REGION` and the key to the Lightsail deployment.
2. Rollback: redeploy without `THREADS_TABLE` (back to SQLite in the container), then delete
   the access key and the stack (`aws cloudformation delete-stack --stack-name
   airport-agent-threads`), which deletes the table and the user.
