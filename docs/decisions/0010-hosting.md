# 0010. Hosting: a container on AWS ECS Fargate (planned, not deployed)

Date: 2026-12-06. Status: proposed. Nothing is deployed.

## Context

Reviewers may not have an OpenAI key, so a hosted demo would help. Keys must stay on the server,
and a public URL that calls paid APIs needs protection against abuse and runaway cost.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **Container on ECS Fargate behind an ALB** | ~4 h | No servers to patch; secrets from SSM Parameter Store; logs in CloudWatch; same image runs locally | More setup than a PaaS; ALB has a fixed monthly cost |
| AWS App Runner | ~2 h | Simplest AWS path for one container, HTTPS included | Fewer networking and scaling controls |
| Lambda + API Gateway | ~5 h | Pay per request | SSE streaming and the DuckDB file need workarounds; cold starts |
| PaaS (Render, Fly.io, Railway) | ~1 h | Fastest | Another vendor to approve; keys stored outside the main cloud account |

## Decision

Ship a multi-stage `Dockerfile` (non-root, frontend built in, snapshot baked in) and an example
task definition in `deploy/`. If a demo is approved, run it on ECS Fargate with:

- an access code (`APP_ACCESS_CODE`, sent as `X-Access-Code`) on every route except health;
- a per-client rate limit (`RATE_LIMIT_PER_MINUTE`, default 20) that runs before the access-code
  check, with a stricter limit on wrong codes (5 a minute) and a minimum code length of 12;
- session ids issued by the server (192 random bits, returned in `X-Session-Id`); ids the server
  did not issue are rejected, so one client cannot read or reset another's conversation;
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
    "healthCheck": { "command": ["CMD-SHELL", "curl -f http://localhost:8000/api/health || exit 1"] },
    "logConfiguration": { "logDriver": "awslogs", "options": {
      "awslogs-group": "/ecs/airport-agent", "awslogs-region": "<region>", "awslogs-stream-prefix": "app" } }
  }]
}
```

## Consequences

- The same image runs on a laptop and in AWS, so the demo matches what reviewers can run.
- The in-memory rate limit is per task; with more than one task it would move to the ALB/WAF or
  a shared store.
- Conversation history is in memory, so one task (or sticky sessions) until it moves to a store.

## What would change it

Approval to host, and a client's own cloud. On Azure the equivalent is Azure Container Apps with
Key Vault and Azure OpenAI.
