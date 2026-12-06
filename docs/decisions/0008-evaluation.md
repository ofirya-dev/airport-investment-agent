# 0008. Evaluation: own deterministic harness with a no-tools baseline

Date: 2026-12-06. Status: accepted.

## Context

The agent's value claim is that its numbers are right and grounded, and better than asking a
general LLM. That needs to be measured, cheaply and repeatably. The analytics already give exact
ground truth for each question, so most checks can be deterministic.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **Own harness, golden YAML, deterministic checks, no-tools baseline** | ~4 h | Ground truth comes from the same analytics code; checks are exact (right tools, numbers within tolerance, no unsupported numbers, refusals); no extra dependency | We write the reporting ourselves |
| BenchLLM | ~3 h | Simple test format | Less widely used; adds little over pytest-style checks |
| promptfoo | ~3 h | Good for prompt comparisons and model matrices; CI-friendly | Node tool; our checks need Python ground truth, so custom assertions anyway |
| OpenAI Evals | ~4 h | Hosted runs and dashboards | Ties evaluation to one vendor; ground truth must be uploaded |
| DeepEval | ~3 h | Many ready metrics | Most metrics are LLM-judged; heavier dependency |
| LLM-as-judge | ~2 h | Scores free-text quality | Non-deterministic, costs tokens, can be fooled by confident text; not needed when the truth is a number |

## Decision

Cases live in `evals/golden.yaml`: the brief's four questions, follow-ups, out-of-scope and
adversarial prompts. `uv run python -m airport_agent.evals.run` (or `make eval`) runs each case
through the agent and through the same OpenAI model with no tools, scores both, and writes
`docs/eval-results.md`. Expected values are computed by the analytics functions at run time,
never typed by hand.

## Consequences

- The baseline shows what tools add: a plain model has no access to the snapshot, so it must guess or decline.
- Runs need an API key, so they are run manually; results are committed with their date.
- Free-text quality (tone, clarity) is not scored. That is reviewed by reading answers.

## What would change it

Many prompt or model variants to compare (then promptfoo as a runner over the same checks), or
open-ended qualitative answers where a judged rubric is the only option.
