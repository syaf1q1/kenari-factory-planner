# Kenari Factory Planner evaluation

## How the runs were tested

`python -B evaluation/evaluate.py` runs the original baseline and our planner on fresh copies of each scenario using the simulator's Flask API handlers. Both sides see the same starting stock and announced events. The practice scores below use the offline message rules so the comparison is repeatable. The separate Granite run tests the real model. Before giving credit for an extracted fact, the evaluator checks its fields against the scenario's grading data. A live HTTP smoke test also verified Windows launcher startup, a new event changing the draft, explicit submission and the simulator advancing one day.

## Score and order outcomes

Lower simulator cost is better. On-time percentage is the simulator's measure across all non-cancelled orders.

| Scenario | Baseline cost | Planner cost | Cost reduction | On time, baseline → planner | Completed, baseline → planner |
| --- | ---: | ---: | ---: | ---: | ---: |
| Practice 1 | RM 60,669.20 | RM 50,368.96 | 17.0% | 32.8% → 53.1% | 41 → 48 |
| Practice 2 | RM 63,309.82 | RM 58,894.16 | 7.0% | 61.3% → 56.5% | 48 → 41 |
| Custom demo | RM 1,510.37 | RM 1,027.63 | 32.0% | 50.0% → 50.0% | 2 → 2 |

In Practice 2 the planner reduced late penalties by RM 6,800 while completing fewer jobs. Its schedule prioritises due-date risk and the daily penalty, which can favour expensive orders over a greater number of cheaper ones. An early experiment with a more aggressive expedite rule increased costs on both practice cases. The current rule requires a rush job that appears ready to run and a higher estimated return on the premium.

## Shortages, parsing and speed

| Scenario | Execution shortage events, baseline → planner | Projected same-day material shortages | Correct applied message facts | Median / max draft build |
| --- | ---: | ---: | ---: | ---: |
| Practice 1 | 18 → 0 | 83 material-days | 14/14 | 11.1 / 23.3 ms |
| Practice 2 | 2 → 0 | 96 material-days | 19/19 | 11.6 / 18.5 ms |
| Custom demo | 0 → 0 | 2 material-days | 3/3 | 2.3 / 3.8 ms |

An execution shortage means the simulator cut a submitted run for material. The planner avoids submitting infeasible runs. Its projected shortage counts show deficits in the material forecast and explain why the execution counter can be zero even when jobs are waiting for parts.

The offline parser produced zero unsupported or incorrect applied facts in the 36 labelled messages. The six-day live model evaluation used installed `granite4.2:3b` through Ollama. Three calls returned successfully. Two messages yielded valid model candidates that agreed with the rules. The remaining message relied on the rules. The combined result was 3/3 correct, with zero unsupported applied facts. A separate hostile-message test checked that an obvious prompt injection produced a review item without calling the model or changing the plan.

The table measures draft construction and simulator dry runs in-process. It excludes browser refresh and event transport. The target for a visible rules draft is eight seconds under normal local load. In a live HTTP test the new draft reached the dashboard API 0.24 seconds after an injected S2 breakdown. The browser checks for updates every two seconds. In a synchronous model-backed evaluation, the median was 198.2 ms and the slowest draft was 3.45 seconds. The live dashboard shows its draft first and receives model findings asynchronously. A cold model can take longer.

## Model cost estimate

The measured custom run used **2,418 input tokens** and **154 output tokens** across six simulated working days. The estimates below use that message volume. Days with more or longer messages will use more tokens.

| Workload | Input tokens | Output tokens | Local model API fees |
| --- | ---: | ---: | ---: |
| One working day | 403 | 26 | RM 0 |
| 25-day scenario | 10,075 | 642 | RM 0 |
| Production month, 22 working days | 8,866 | 565 | RM 0 |

Local inference uses the existing machine and has no per-token fee. An illustrative electricity estimate at 50 watts incremental draw, 10 seconds of inference per day, and RM 0.50 per kWh is about RM 0.00007 a day, RM 0.0017 for 25 days, and RM 0.0015 for 22 working days. Those are assumptions for inference only. They exclude idle system power and hardware. For a hosted provider, multiply each input and output token count divided by one million by the matching per-million-token rate, then add the two amounts.

### Hosted model: gpt-6-luna (measured, 9 Dec 2026)

All three scenarios were re-run with the OpenAI API key and `LLM_MODEL=gpt-6-luna` from `.env` (`python -B evaluation/evaluate.py --model`). Simulator cost does not change because the rules and the model agreed on every applied fact.

| Scenario | Model calls (ok) | Valid candidates | Agreed with rules | Applied facts correct | Unsupported facts applied | Input tokens | Output tokens | Median / max draft build |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Custom demo (6 days) | 3 (3) | 3 | 3 | 3/3 | 0 | 2,213 | 326 | 904.6 / 3,137 ms |
| Practice 1 (25 days) | 10 (10) | 11 | 11 | 14/14 | 0 | 9,109 | 1,364 | 13.0 / 2,953 ms |
| Practice 2 (25 days) | 13 (13) | 16 | 15 | 19/19 | 0 | 11,758 | 2,018 | 1,226.1 / 3,223 ms |

In Practice 2 one model candidate disagreed with the rules. It was not applied: it went to a planner review item, which is the intended guardrail. The slowest model-backed draft was 3.2 seconds, inside the eight-second target. A live dashboard check injected an S2 breakdown; the model call returned `ok` in 1.6 seconds (734 input, 141 output tokens).

Price used: USD 0.10 per million input tokens and USD 0.50 per million output tokens, the Standard-tier gpt-6-luna rate on OpenAI's model page (checked 9 Dec 2026), converted at an assumed RM 4.20 per USD. Our prompts are under 1,000 tokens, far below the 272K-token threshold where a higher rate applies. Reasoning tokens are billed as output and are already included in the measured output counts. Batch or Flex processing would halve these costs; this planner uses Standard because it replans live.

| Workload | Input tokens | Output tokens | Cost (USD) | Cost (RM) |
| --- | ---: | ---: | ---: | ---: |
| One working day (Practice 2 average) | 470 | 81 | 0.00009 | 0.0004 |
| 25-day scenario, Practice 1 (measured) | 9,109 | 1,364 | 0.0016 | 0.0067 |
| 25-day scenario, Practice 2 (measured) | 11,758 | 2,018 | 0.0022 | 0.0092 |
| Production month, 22 working days (Practice 2 rate) | 10,347 | 1,776 | 0.0019 | 0.0081 |
| Production month, 10× busier inbox | 103,470 | 17,760 | 0.019 | 0.081 |

Each message is sent to the model once and cached, so more planners viewing the dashboard do not add model calls. Cost grows with the number of messages, not the number of users or refreshes.

## Error analysis

- **Practice 2, fewer orders on time (61.3% → 56.5%).** The scheduler ranks by due date and daily penalty, so it protects expensive orders and lets several cheap ones slip. Total cost still fell 7%. A fix would be to weigh the number of orders at risk, not only the penalty.
- **Projected shortages stay high (83 and 96 material-days).** Long overseas lead times and ECN parts cannot arrive in time in the first days; the planner avoids submitting infeasible runs (zero execution shortages) but jobs still wait for parts.
- **Expedite rule.** A more aggressive expedite rule raised cost on both practice scenarios, so expediting is now limited to rush jobs that are otherwise ready.
- **Small model.** `granite4.2:3b` returned valid facts for two of three messages; the third fell back to rules. `gpt-6-luna` returned valid facts for all 26 calls, with one disagreement in Practice 2 held for review. No hallucinated (unsupported) fact was applied because every model fact needs a matching quote and validated IDs, and disagreements go to a planner.
- **API parameter bug (found and fixed).** The first hosted run failed with HTTP 400 because current OpenAI models reject `max_tokens` and require `max_completion_tokens`. The planner fell back to rules silently, which hid the failure. The adapter now sends `max_completion_tokens` to OpenAI, and the model trace shows the error code (for example `fallback (HTTP 400)`) so a planner can see when the AI is not working.
- **Vague messages.** The rule parser takes the first stated repair duration (for "2-3 days" it reads 2 days) and the estimate is flagged for planner review; wording it cannot parse becomes a review item instead of a guessed fact. A known limitation: a range should use the upper bound to plan conservatively.

The instructor's unseen scenario remains to be demonstrated live. The same launcher and dashboard can use its JSON file or connect to the instructor's simulator.
