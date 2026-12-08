# Deployment example: AWS ECS Fargate

> Optional deployment material for the hosted demo; not needed for the assignment.

**This ECS design has not been deployed**, and the commands below have not been run. The live demo
runs the same image on a Lightsail container service, with conversations in DynamoDB
([decisions §10](../docs/decisions.md#10-hosting), [§12](../docs/decisions.md#12-conversation-storage-dynamodb)).
Replace `<ACCOUNT_ID>`, `<REGION>` and `<IMAGE_TAG>` before using anything.

| File | What it is |
|---|---|
| `ecs-task-definition.json` | Fargate task: 0.5 vCPU, 1 GB, port 8000, health check on `/api/health`, `awslogs` logging, secrets from SSM Parameter Store, read-only root filesystem with a writable `/tmp` |
| `iam-execution-role-policy.json` | Policy for the execution role: read the three parameters, pull the image, write logs. Nothing else |
| `iam-task-role-policy.json` | Policy for the task role: read and write the conversations table. Nothing else |
| `dynamodb-threads.yaml` | CloudFormation for the conversations table (the stack the demo uses) |

The **task role** (`airport-agent-task`) has one policy: `GetItem`, `PutItem`, `UpdateItem` and `Query` on the
conversations table named in `THREADS_TABLE`, so conversations survive deployments. No scan, no delete. Everything
else the app calls (OpenAI, ElevenLabs, the FAA status API) is over the internet with keys from SSM. The **execution role** is used only
by ECS to start the task. If the parameters are encrypted with a customer-managed KMS key rather than the
default `aws/ssm` key, add `kms:Decrypt` on that one key.

## 1. Store the secrets

Three `SecureString` parameters, entered by hand, never committed:

```bash
aws ssm put-parameter --type SecureString --name /airport-agent/OPENAI_API_KEY     --value '...'
aws ssm put-parameter --type SecureString --name /airport-agent/ELEVENLABS_API_KEY --value '...'
aws ssm put-parameter --type SecureString --name /airport-agent/APP_ACCESS_CODE    --value '...'
```

ECS injects them as environment variables when the task starts; they are not in the image or the task
definition. Rotating one means updating the parameter and starting a new deployment.

## 2. Build and push the image to ECR

```bash
aws ecr create-repository --repository-name airport-agent --image-scanning-configuration scanOnPush=true
aws ecr get-login-password | docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com
docker build --platform linux/amd64 -t <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/airport-agent:<IMAGE_TAG> .
docker push <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/airport-agent:<IMAGE_TAG>
```

Use the git commit SHA as `<IMAGE_TAG>` so each running task maps to a commit.

## 3. Run on Fargate behind an ALB with HTTPS

1. Log group `/ecs/airport-agent` with a retention period (for example 30 days).
2. The conversations table: `aws cloudformation deploy --template-file deploy/dynamodb-threads.yaml
   --stack-name airport-agent-threads` (its IAM user is for Lightsail, which cannot assume a role; on ECS the task role below replaces it).
3. IAM roles `airport-agent-execution` (policy above, trust `ecs-tasks.amazonaws.com`) and `airport-agent-task`
   (same trust, `iam-task-role-policy.json`).
4. `aws ecs register-task-definition --cli-input-json file://deploy/ecs-task-definition.json`
5. An Application Load Balancer in public subnets with an HTTPS listener (ACM certificate for the demo
   domain) and an HTTP listener that only redirects to HTTPS. The target group uses target type `ip`,
   port 8000, health check path `/api/health`.
6. An ECS service with desired count 1, tasks in private subnets (outbound through a NAT gateway), and a
   security group that accepts port 8000 only from the ALB's security group.
7. Raise the ALB idle timeout (for example to 120 seconds) so streamed chat answers are not cut off.

## Protecting a public demo

- **Access code.** With `APP_ACCESS_CODE` set, every `/api` route except `/api/health` requires the
  `X-Access-Code` header. Share the code only with the people who should use the demo, and change it afterwards.
  An optional `REVIEWER_ACCESS_CODE` gives reviewers their own code: each code sees only the conversations it
  started, and removing the variable ends the reviewers' access without changing the main code.
- **Behind a load balancer** set `TRUST_PROXY=1`, so limits key on the address the balancer appends to
  `X-Forwarded-For` (otherwise every user shares the balancer's address). Responses carry security headers
  (CSP, frame denial, nosniff, HSTS), and the API docs are not served while an access code is set.
- **Rate limiting.** The app limits requests per client in memory (`RATE_LIMIT_PER_MINUTE`, default 20). That
  limit is per task, so it holds while the service runs one task. For more tasks, or as a second layer, attach an
  AWS WAF web ACL to the ALB with a rate-based rule.
- **Voice budget.** Voice routes have a tighter per-client limit and a daily budget for the whole service
  (`VOICE_RATE_LIMIT_PER_MINUTE`, `VOICE_DAILY_CHARS`, `VOICE_DAILY_TRANSCRIPTIONS`; see
  [decisions §7](../docs/decisions.md#7-voice)). Set them to match the plan's quota; 0 turns a limit off.
- **Spend caps.** Use a separate OpenAI project for the demo with its own API key and a monthly budget limit set
  in the OpenAI dashboard, and a separate ElevenLabs key with a character quota on the plan. If voice is not
  needed, leave `ELEVENLABS_API_KEY` out: the app returns 501 for speech and the browser speaks instead. Add an
  AWS Budgets alert for the account's own costs (Fargate, ALB, NAT gateway).
- **Logs.** The app is designed to log counts and timings, not user messages. Check the logs before opening the demo to others.

## Teardown

Delete in this order, so nothing keeps billing:

2. Scale the ECS service to 0 and delete it; delete the cluster if it was created for this.
3. Delete the ALB, its listeners and target group, and the ACM certificate if it was only for this.
4. Delete the NAT gateway and release its Elastic IP (they bill by the hour).
5. Deregister the task definition revisions, delete the ECR repository and its images.
6. Delete the three SSM parameters, the log group and the two IAM roles.
7. Revoke the demo's OpenAI and ElevenLabs keys.
