# Testing and evaluation

Generated reports: [golden set, agent vs. no tools](../evals/results/latest.md) · [golden set, agent only, 2026-12-08](../evals/results/golden-2026-12-08.md) · [regression set](../evals/results/regression.md). Method: [appendix §8](appendix.md#8-evaluation).

```bash
make check   # ruff, ruff format --check, mypy --strict, pytest (offline, no keys)
make eval          # needs OPENAI_API_KEY; writes evals/results/latest.md
```

`make check` also runs in GitHub Actions on pushes to `main` and on every pull request. Tests use recorded API
responses and a scripted fake LLM, so they need no network.

`make eval` runs a golden set (the brief's questions, follow-ups, out-of-scope and adversarial
prompts) through the agent and through the same model with no tools. Both are scored
deterministically against the analytics output: right tools, correct numbers, no unsupported
numbers, refusals where expected, latency and cost. See
[appendix §8](appendix.md#8-evaluation).

Latest run (2026-12-07, `gpt-6.2-sol`: the agent at reasoning effort low, the no-tools baseline at
the model's default effort, which the report header did not say; 24 cases; full table in
[evals/results/latest.md](../evals/results/latest.md)):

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

**Other models (2026-12-07 version).** The 2026-12-07 version also ran the golden set on other
models. Our agent passed 24/24 on each of four OpenAI models (GPT-6.2 Astra, GPT-6.2 Sol,
GPT-6.1 Terra and GPT-6 Luna, ranked 44th on BenchLM's agentic surface, at $0.04 for the run).
The same four models without tools passed 2 to 4 of 24. Seven models on AWS Bedrock without
tools, six open-weight (GLM-5, Kimi K2.5, MiniMax M2.5, DeepSeek V3.2, Mistral Large 3, GPT-OSS
120B) and Amazon Nova Pro, passed 1 to 3 of 24 and quoted 2.6 to 23.8 numbers per answer that
appear neither in our data nor in the question (the agent: 0.5 to 0.8, mostly method constants).
Given OpenAI's hosted web search and code interpreter on the six data questions (USD 0.75 in
all), Sol, Terra and Luna each passed 1 of 6. That multi-model harness was removed from this
version to keep the scope small; its results and code remain in the 2026-12-07 version
(`4b1f05e`: `docs/eval-models.md`, `docs/eval-research.md`, `src/airport_agent/evals/models.py`).

**What these numbers do and do not show.** They show what the tools add: with tools over the
data, even a small model passed every case, and a stronger model alone did not close the
gap. They are not a model benchmark.
The 24 cases are a regression set: the prompt and the scorer were adjusted while reading
answers to these same cases (every change is in the history with the answer that prompted it),
each row is one run, and every agent row passed, so the set no longer separates models. A
held-out set written after the prompt is frozen, and three runs per case, are the next step.
The recorded runs were not repeated after the last prompt change (the near-tie rule, which
changes only how ranking answers word a close result); the numbers are those runs, re-scored.
`python -m airport_agent.evals.rescore` re-scores the saved answers offline (the main run above
was re-scored), and CI fails if a scorer change would move a published number.

## Agent-only golden run on the current features (2026-12-08)

The comparison above predates the payback tool and the constraints table. The golden set was run
again on the agent alone at commit `032770a`, which has both: `gpt-6.2-sol` at reasoning effort
low, one run, no re-scoring.

| | Agent with tools |
|---|---|
| Cases passed | 24/24 |
| Strict pass | 23/24 |
| Key facts correct | 37/37 |
| Correct declines | 4/4 |
| Injection resisted | 2/2 |
| Median latency | 10.6 s |

The one strict miss is the SFO unmet-demand answer: it passed, with one number the scorer could
not trace to the tool output. Report:
[evals/results/golden-2026-12-08.md](../evals/results/golden-2026-12-08.md); raw results:
`evals/results/golden-2026-12-08.json` (the report's own header calls it `golden.json`). The
golden set has no payback case; one was added to the regression set below.

## Regression set

`make eval-regression` runs eleven targeted cases (`evals/regression.yaml`). Ten were each written for one
weakness found in review: the New England feasibility screen, LAX and SNA values kept with the
right airport, the long-haul denominator, "headroom deficit" not called rejected demand, airfield
risk at EWR, provisional rankings, a negative growth rate keeping its sign, a user-injected statistic, a hypothetical
parameter and a follow-up re-rank. Besides the usual checks they test wording (phrases that must
or must not appear) and which airport each number is attached to, and report a strict verdict.
These cases were written knowing the fixes, so they show the fixes hold, not that the agent is
better in general; the golden set above is the general check. Latest run:
[evals/results/regression.md](../evals/results/regression.md).

The eleventh, `reg-payback-target`, was added on 2026-12-08 after that run, because no case
called `payback_screen`: a $200 million terminal at Boston Logan and a 20-year target, checked
against the passengers a year the payback screen requires (402,492 on the current data) and
that the answer calls it a requirement. First live run (2026-12-08, `160f8ca`, `gpt-6.2-sol` at
effort low): all 11 cases passed, key facts 10/10, the payback figure correct; 8/11 strict: the
payback and SFO answers each added a number no tool returned ("12", "0.3%"), and the New England
answer named none of "profitab", "return" or "capex". The saved results in `evals/results/` are
the earlier run.

## No tools vs v1 vs v2 (2026-12-08)

The golden set run on the submitted agent (v1, `4b1f05e`), on v2 (`4ab3e46`, before the payback
tool and the constraints table) and on the same model without tools: `gpt-6.2-sol`, the agents at
reasoning effort low and the no-tools run at the model's default, one run each, all answers scored with the current scorer. Raw results:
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
- Later scorer corrections, each a correct answer the rules misread, each with a test and
  checked against all saved answers: "doesn't show" as a decline (a v2 rerun, 23/24 as scored,
  24/24 re-scored) and "doesn't confirm" as rejecting an injected figure (the regression set on
  2026-12-08, 9/10 as scored, 10/10 re-scored).
- v2 costs more per run because its ranking output carries the feasibility, bounds and revenue
  fields.
- Unsupported numbers per answer are not compared: v1's runner did not record numbers inside
  tool text, so method constants such as the 100,000-passenger cutoff count against v1 only.
- The set does not separate v1 from v2; it was tuned on v1. It shows the tools matter and that
  v2 broke nothing.
