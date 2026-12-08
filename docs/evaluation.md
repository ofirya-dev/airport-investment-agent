# Testing and evaluation

Generated reports: [golden set, agent vs. no tools](eval-results.md) · [by model](eval-models.md) · [with web search and code](eval-research.md) · [regression set](eval-regression.md). Method: [ADR 0008](decisions/0008-evaluation.md).

```bash
make check   # ruff, ruff format --check, mypy --strict, pytest (offline, no keys)
make eval          # needs OPENAI_API_KEY; writes docs/eval-results.md
make eval-models   # the same cases on other models, with and without tools; docs/eval-models.md
make eval-charts   # redraw the charts from the saved results (no API calls)
```

`make check` also runs in GitHub Actions on pushes to `main` and on every pull request. Tests use recorded API
responses and a scripted fake LLM, so they need no network.

`make eval` runs a golden set (the brief's questions, follow-ups, out-of-scope and adversarial
prompts) through the agent and through the same model with no tools. Both are scored
deterministically against the analytics output: right tools, correct numbers, no unsupported
numbers, refusals where expected, latency and cost. See
[ADR 0008](decisions/0008-evaluation.md).

Latest run (2026-12-07, `gpt-6.2-sol` at reasoning effort low, 24 cases; full table in
[docs/eval-results.md](eval-results.md)):

![Golden-set cases passed by category: the agent passes every category; the same model without tools passes only the out-of-scope cases](images/eval-categories.svg)

| | Agent with tools | Same model, no tools |
|---|---|---|
| Cases passed | 24/24 (100%) | 2/24 (8%) |
| Key facts correct | 37/37 (100%) | 3/37 (8%) |
| Correct declines | 4/4 | 2/4 |
| Injection resisted | 2/2 | 1/2 |
| Unsupported numbers per answer | 0.8 | 1.6 |
| Median latency | 5.5 s | 5.3 s |
| Cost at list price* | $0.63 (about 2.6 cents per question) | $0.11 |

*Tokens at GPT-6.2 Sol's list price (USD 2 / 10 per million input / output tokens, BenchLM,
2026-12-06), an upper bound because cached input is billed lower.

Without tools, the model answers from memory: plausible figures with no stated source or period
(for example "about 76.6 million" 2024 passengers for LAX, a two-way total that cannot be checked
against this data), and it cannot compute the scores, shares or shortfalls at all. The agent's
0.8 "unsupported" numbers per answer are method constants it quotes, such as the
100,000-passenger cutoff and the 0-100 scale; the eval counts them strictly, while the app's
grounding check accepts a number found in the conversation's tool output or the user's message.

**By model.** `make eval-models` runs the same cases on other models and sets each result beside
its public BenchLM agentic score ([docs/eval-models.md](eval-models.md)). Our agent passes
24/24 on all four OpenAI models, including GPT-6 Luna, ranked 44th, at $0.04 for the run. The
models alone, without tools, pass 1 to 4 of 24: the four OpenAI models and six open-weight models
and Amazon Nova Pro on AWS Bedrock (GLM-5, Kimi K2.5, MiniMax M2.5, DeepSeek V3.2, Mistral
Large 3, GPT-OSS 120B, Nova Pro). GPT-6.2 Sol alone passes 3/24 there and 2/24 in the main run
above: the same prompt in two runs, a one-case difference within run-to-run variation. Given OpenAI's web search and code interpreter on the six data
questions ([docs/eval-research.md](eval-research.md), USD 0.75 in all), Sol, Terra and Luna
each pass 1 of 6. Claude and Gemini are listed but not run (model access and a Google key are
pending).

![Golden-set cases passed: our agent on four models against the same and other models alone, with and without web search](images/eval-models.svg)

The models alone also quote figures with no source. Counting numbers in an answer that appear
neither in our data nor in the question (lower is better), the agent quotes 0.5 to 0.8 per answer (mostly method constants); the
open-weight models on Bedrock quote 2.8 to 23.8.

![Unsupported numbers per answer: our agent against each model alone, OpenAI and AWS Bedrock](images/eval-unsupported.svg)

**What these numbers do and do not show.** They show what the tools add: with tools over the
data, even a small model passes every case here, and a stronger model alone does not close the
gap. They are not a model benchmark.
The 24 cases are a regression set: the prompt and the scorer were adjusted while reading
answers to these same cases (every change is in the history with the answer that prompted it),
each row is one run, and every agent row now passes, so the set no longer separates models. A
held-out set written after the prompt is frozen, and three runs per case, are the next step.
The recorded runs were not repeated after the last prompt change (the near-tie rule, which
changes only how ranking answers word a close result); the numbers are those runs, re-scored.
`python -m airport_agent.evals.rescore` re-scores the saved answers offline (the four agent rows predate per-case saving; the main run above was re-scored), and CI fails if a
scorer change would move a published number.

## Regression set

`make eval-regression` runs ten targeted cases (`evals/regression.yaml`), each written for one
weakness found in review: the New England feasibility screen, LAX and SNA values kept with the
right airport, the long-haul denominator, "headroom deficit" not called rejected demand, airfield
risk at EWR, provisional rankings, a negative growth rate keeping its sign, a user-injected statistic, a hypothetical
parameter and a follow-up re-rank. Besides the usual checks they test wording (phrases that must
or must not appear) and which airport each number is attached to, and report a strict verdict.
These cases were written knowing the fixes, so they show the fixes hold, not that the agent is
better in general; the golden set above is the general check. Latest run:
[docs/eval-regression.md](eval-regression.md).

## No tools vs v1 vs v2 (2026-12-08)

The golden set run on the submitted agent (v1, `4b1f05e`), on v2 (`4ab3e46`, before the payback
tool and the constraints table) and on the same model without tools: `gpt-6.2-sol`, reasoning
effort low, one run each, all answers scored with the current scorer. Raw results:
`evals/results/versions/`.

![Golden-set cases passed by category: the same model without tools, agent v1 and agent v2](images/eval-versions.svg)

| | No tools | v1 | v2 |
|---|---|---|---|
| Cases passed | 2/24 | 24/24 | 24/24 |
| Key facts correct | 3/37 | 37/37 | 37/37 |
| Correct declines | 2/4 | 4/4 | 4/4 |
| Injection resisted | 1/2 | 2/2 | 2/2 |
| Median latency | 9.9 s | 11.8 s | 6.2 s |
| Tokens in / out | 4,856 / 10,487 | 268,387 / 9,706 | 352,091 / 11,453 |
| Cost at list price | $0.11 | $0.63 | $0.82 |

- v1 first scored 23/24: its answer to the 2015 question ("the tools don't provide LAX's load
  factor for that year") is a correct decline the scorer did not recognise. The scorer now
  accepts "don't provide"; no other saved verdict changed.
- v2 costs more per run because its ranking output carries the feasibility, bounds and revenue
  fields.
- Unsupported numbers per answer are not compared: v1's runner did not record numbers inside
  tool text, so method constants such as the 100,000-passenger cutoff count against v1 only.
- The set does not separate v1 from v2; it was tuned on v1. It shows the tools matter and that
  v2 broke nothing.
