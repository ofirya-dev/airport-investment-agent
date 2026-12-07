# 0010. Hosting: one container image; Lightsail for the demo, ECS Fargate for production

Date: 2026-12-06, updated 2026-12-07. Status: accepted. The demo runs on Lightsail; the ECS design
below is not deployed.

## Context

Reviewers may not have an OpenAI key, so a hosted demo would help. Keys must stay on the server,
and a public URL that calls paid APIs needs protection against abuse and runaway cost.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **Container on ECS Fargate behind an ALB** | ~4 h | No servers to patch; secrets from SSM Parameter Store; logs in CloudWatch; same image runs locally | More setup than a PaaS; ALB has a fixed monthly cost |
| AWS App Runner | ~2 h | Simplest AWS path for one container, HTTPS included | Closed to new customers since 2026-04-30 |
| Lightsail Container Service (nano) | ~1 h | About USD 7 a month, billed by the hour; HTTPS URL included; pulls from private ECR | Keys are plain environment variables in the deployment; no WAF; one small node |
| Lambda + API Gateway | ~5 h | Pay per request | SSE streaming and the DuckDB file need workarounds; cold starts |
| PaaS (Render, Fly.io, Railway) | ~1 h | Fastest | Another vendor to approve; keys stored outside the main cloud account |

## Decision

Ship a multi-stage `Dockerfile` (non-root, frontend built in, snapshot baked in) and an example
task definition in `deploy/` for production on ECS Fargate (not deployed; the demo runs on
Lightsail, below). Both apply the same app-level controls:

- an access code (`APP_ACCESS_CODE`, sent as `X-Access-Code`) on every route except health;
- per-client limits keyed on the load balancer's `X-Forwarded-For` entry (`TRUST_PROXY`), security
  headers on every response, and no public API docs while an access code is set;
- an optional second code (`REVIEWER_ACCESS_CODE`) for reviewers: each code sees only the
  conversations it started, and removing it ends their access without changing the main code;
- a per-client rate limit (`RATE_LIMIT_PER_MINUTE`, default 20) that runs before the access-code
  check, with a stricter limit on wrong codes (5 a minute) and a minimum code length of 12;
- conversation (thread) ids issued by the server (192 random bits, returned in `X-Session-Id`);
  ids the server did not issue are rejected, so one client cannot read or continue another's
  conversation (ADR 0011);
- spend caps: a monthly budget on the OpenAI project and an AWS Budgets alert;
- keys injected from SSM Parameter Store (SecureString), never in the image or the task definition.

Example task definition (condensed; the full file is in `deploy/`):

```json
{
  "family": "airport-agent",
  "requiresCompatibilities": ["FARGATE"],
  "networkMode": "awsvpc",
  "cpu": "512",
  "memory": "1024",
  "containerDefinitions": [{
    "name": "app",
    "image": "<account>.dkr.ecr.<region>.amazonaws.com/airport-agent:<git-sha>",
    "portMappings": [{ "containerPort": 8000 }],
    "environment": [{ "name": "RATE_LIMIT_PER_MINUTE", "value": "20" }],
    "secrets": [
      { "name": "OPENAI_API_KEY", "valueFrom": "<ssm-parameter-arn>" },
      { "name": "APP_ACCESS_CODE", "valueFrom": "<ssm-parameter-arn>" }
    ],
    "healthCheck": { "command": ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"] },
    "logConfiguration": { "logDriver": "awslogs", "options": {
      "awslogs-group": "/ecs/airport-agent", "awslogs-region": "<region>", "awslogs-stream-prefix": "app" } }
  }]
}
```

## Consequences

- The same image runs on a laptop and in AWS, so the demo matches what reviewers can run.
- The in-memory rate limit is per task; with more than one task it would move to the ALB/WAF or
  a shared store.
- Conversations are in a SQLite file on the task's disk (ADR 0011) unless `THREADS_TABLE` points
  to DynamoDB (ADR 0012), which also allows more than one task.

## The demo deployment (2026-12-06)

The demo runs the same image on a Lightsail Container Service (nano: 0.25 vCPU, 512 MB) in
eu-central-1, about USD 7 a month billed by the hour. The app measured about 63 MB of memory idle
and about 200 MB at peak, so nano is enough for a few reviewers. It was chosen over ECS Fargate
for cost (no ALB or NAT gateway, about USD 25-30 a month for ECS Express Mode) and setup time.

- The image is in a private ECR repository. Lightsail pulls it with its own ECR puller role, and
  the repository policy allows only that role to read images.
- The access code, rate limits and voice budget above are on. The OpenAI and ElevenLabs keys are
  separate demo keys with spend limits, because Lightsail keeps environment variables in the
  deployment rather than in a secret store.
- Conversations are in DynamoDB (ADR 0012, from 2026-12-07; before that they were on the
  container's disk and lost on each new deployment). The container reaches the table with the
  access key of an IAM user limited to that table, passed like the other keys.
- Teardown, which stops all billing: `aws lightsail delete-container-service --service-name
  airport-agent --region eu-central-1`; delete the IAM user's access key, then `aws
  cloudformation delete-stack --stack-name airport-agent-threads --region eu-central-1` (the
  table and the user); then delete the ECR repository and revoke the demo keys.

## What would change it

Approval to host, and a client's own cloud. On Azure the equivalent is Azure Container Apps with
Key Vault and Azure OpenAI.
