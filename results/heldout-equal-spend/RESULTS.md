# Held-out comparison at equal spend

Date: 2026-12-03.
Live runs on the 16 held-out RealVuln repositories of [`holdout.json`](../../evals/realvuln/holdout.json): 3,417 kept runs.

Question: for the cost of one Agentic MapReduce run, does a pool of single-agent runs find as much, and does our feedback round find more than the baseline?

This entry replaces an earlier comparison with one run for each arm.
Some first runs of Pi, Prime Agent and Qwen Code in that comparison read files outside the repository or used the network, and all its costs used a price tier that Sail did not bill.

The runs were made on 2026-11-30 to 2026-12-03 with the earlier build of this project, on the agent-code engine.
Each record names the commit and the hash of the binary that made it.
The `amr` binary of this repository replays the saved MapReduce and feedback attempts to the same artifacts (see [the README](../../README.md#checks-against-saved-runs)).

## Answer

- **Recall.** At equal cost, MapReduce finds more than each of the 6 DeepSeek harnesses.
  The differences are 0.05 to 0.12 mean recall, and each 95% interval is below zero.
- **F3.** Only Qwen Code and agent-code single are clearly below MapReduce.
  For DeLM, Pi, Prime Agent and mini-swe-agent the interval includes zero.
- **False positives.** One MapReduce report has 142 false positives; a harness pool at the same cost has 42 to 63.
- **Feedback round.** It adds 0.017 mean recall (interval 0.006 to 0.028) for 6% more cost, with no clear change in F3.
- **Claude Code with Haiku 5.5.** At equal cost it is not clearly different from MapReduce on recall or F3, with a third of the false positives.
  It runs another model, so it is a reference row.

## Method

- **Model.** DeepSeek V4.1 Flash (`deepseek-ai/DeepSeek-V4.1-Flash-1017`) through Sail, with a 65,536-token output limit, for all arms but Claude Code.
- **Arms.** The MapReduce baseline and the feedback round are the runs of the one-run entry.
  The harness arms are agent-code single agent, mini-swe-agent, Qwen Code, Pi, Prime Agent, DeLM with 2 agents, and Claude Code with Haiku 5.5.
  Each harness runs in its default single-agent mode with the same task text and read-only access.
- **Budget.** On each repository, the budget B is the billed cost of the baseline MapReduce run, $61.90 in total.
- **Pool.** A harness has many runs on each repository, numbered by repetition.
  Its report at a budget is the merged report of its runs in repetition order, while their summed cost fits the budget.
  One label-blind merge is the same for every arm (rule `anchored` of [`budget_curve.py`](../../evals/realvuln/analysis/budget_curve.py)).
- **Scoring.** RealVuln's own matcher, strict recall as the primary measure, F3 as the secondary measure.
  The repository is the statistical unit, and differences against the baseline use a paired bootstrap over repositories with 10,000 resamples.
- **Failed runs.** A run that the harness ended itself (turn limit, invalid answer, step limit) keeps its findings and its cost.
  A run that failed for a reason outside the harness was repeated under the same repetition number (see Repeated runs).

## Prices

The runs recorded DeepSeek at Sail's `balanced` tier: $0.07, $0.005 and $0.22 per million input, cached and output tokens.
Sail served every request at its default tier, `asap`: $0.09, $0.006 and $0.30.
[`reprice.py`](../../evals/realvuln/analysis/reprice.py) recomputes each cost from the record's own token counts and stops if the tokens do not reproduce the recorded cost.

| Arm | Runs | Recorded cost | Billed cost | Ratio |
| --- | ---: | ---: | ---: | ---: |
| MapReduce baseline (24 runs with the second baseline) | 24 | $50.75 | $66.11 | 1.303 |
| agent-code single | 525 | $59.96 | $74.94 | 1.250 |
| Qwen Code | 708 | $65.58 | $81.65 | 1.245 |
| DeLM | 413 | $61.65 | $76.05 | 1.234 |
| Pi | 501 | $59.03 | $72.66 | 1.231 |
| mini-swe-agent | 593 | $61.12 | $74.95 | 1.226 |
| Prime Agent | 391 | $79.08 | $96.68 | 1.223 |
| Claude Code, Haiku 5.5 (its own reported dollars) | 222 | $80.39 | $80.39 | 1.000 |

The ratio is not the same for every arm, because the arms have different shares of cached and output tokens.
All numbers below use the billed cost.
Every pool reaches its budget at the billed prices.

## Results

| Arm | Budget | Runs | Mean recall | Mean F3 | Precision | Matched labels | False positives per report | Budget used | Total cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MapReduce baseline | 1x | 16 | 0.453 | 0.393 | 0.24 | 292 | 142.0 | 100% | $61.90 |
| MapReduce + feedback round | 1x | 16 | 0.470 | 0.400 | 0.22 | 304 | 146.1 | 119% | $65.46 |
| DeLM (2 agents) | 0.25x | 70 | 0.257 | 0.256 | 0.27 | 155 | 27.1 | 73% | $14.30 |
| DeLM (2 agents) | 0.5x | 143 | 0.315 | 0.305 | 0.27 | 210 | 40.7 | 79% | $29.72 |
| DeLM (2 agents) | 1x | 293 | 0.403 | 0.376 | 0.27 | 252 | 62.8 | 92% | $60.70 |
| Claude Code, Haiku 5.5 (reference) | 0.25x | 36 | 0.215 | 0.214 | 0.24 | 134 | 15.2 | 51% | $12.86 |
| Claude Code, Haiku 5.5 (reference) | 0.5x | 77 | 0.355 | 0.342 | 0.28 | 205 | 29.2 | 74% | $28.60 |
| Claude Code, Haiku 5.5 (reference) | 1x | 154 | 0.417 | 0.393 | 0.29 | 256 | 46.9 | 85% | $59.00 |
| Pi | 0.25x | 92 | 0.268 | 0.269 | 0.33 | 178 | 19.6 | 79% | $14.27 |
| Pi | 0.5x | 191 | 0.356 | 0.348 | 0.34 | 225 | 30.9 | 92% | $30.07 |
| Pi | 1x | 388 | 0.389 | 0.372 | 0.30 | 247 | 42.7 | 97% | $60.84 |
| Qwen Code | 0.25x | 125 | 0.289 | 0.289 | 0.34 | 178 | 24.7 | 82% | $14.39 |
| Qwen Code | 0.5x | 271 | 0.342 | 0.332 | 0.30 | 211 | 37.9 | 92% | $30.03 |
| Qwen Code | 1x | 534 | 0.374 | 0.351 | 0.26 | 237 | 56.6 | 97% | $61.29 |
| Prime Agent | 0.25x | 54 | 0.314 | 0.312 | 0.36 | 186 | 18.8 | 74% | $13.49 |
| Prime Agent | 0.5x | 118 | 0.344 | 0.338 | 0.34 | 217 | 29.9 | 87% | $29.19 |
| Prime Agent | 1x | 238 | 0.371 | 0.357 | 0.32 | 234 | 41.7 | 91% | $59.92 |
| mini-swe-agent | 0.25x | 109 | 0.288 | 0.289 | 0.34 | 175 | 23.9 | 87% | $14.65 |
| mini-swe-agent | 0.5x | 223 | 0.333 | 0.327 | 0.31 | 206 | 38.8 | 91% | $29.81 |
| mini-swe-agent | 1x | 456 | 0.370 | 0.354 | 0.28 | 237 | 53.4 | 98% | $61.02 |
| agent-code single | 0.25x | 95 | 0.275 | 0.276 | 0.32 | 166 | 21.3 | 86% | $14.29 |
| agent-code single | 0.5x | 205 | 0.310 | 0.303 | 0.28 | 193 | 31.8 | 96% | $30.37 |
| agent-code single | 1x | 408 | 0.339 | 0.322 | 0.25 | 214 | 46.2 | 97% | $61.45 |

"Budget used" is the mean over repositories of the share of the budget that the pool spent.
A pool stops before the run that would pass the budget, so it is below 100%; on a small repository one run can cost more than a quarter of the budget.
No pool ran out of runs at any budget.

| Arm at 1x | Recall difference (95% interval) | F3 difference (95% interval) | Repositories won / tied / lost on recall |
| --- | ---: | ---: | ---: |
| MapReduce + feedback round | +0.017 (+0.006, +0.028) | +0.007 (-0.003, +0.018) | 8 / 7 / 1 |
| Claude Code, Haiku 5.5 (reference) | -0.036 (-0.080, +0.005) | -0.000 (-0.036, +0.038) | 4 / 4 / 8 |
| DeLM (2 agents) | -0.051 (-0.095, -0.006) | -0.017 (-0.051, +0.018) | 5 / 0 / 11 |
| Pi | -0.065 (-0.117, -0.019) | -0.022 (-0.065, +0.020) | 3 / 2 / 11 |
| Qwen Code | -0.080 (-0.127, -0.045) | -0.042 (-0.080, -0.008) | 0 / 3 / 13 |
| Prime Agent | -0.082 (-0.133, -0.040) | -0.036 (-0.077, +0.000) | 2 / 2 / 12 |
| mini-swe-agent | -0.084 (-0.149, -0.027) | -0.040 (-0.086, +0.005) | 3 / 2 / 11 |
| agent-code single | -0.115 (-0.161, -0.077) | -0.071 (-0.105, -0.041) | 0 / 1 / 15 |

The numbers for the two MapReduce arms differ a little from the one-run table below (0.453 against 0.457 recall), because every arm here goes through the same merge rule.

- **More budget helps every harness.**
  Mean recall goes up from 0.25x to 0.5x to 1x for all seven.
- **The gain per added dollar goes down.**
  From 0.5x to 1x, a harness gains 0.03 to 0.09 mean recall for twice the cost.
- **MapReduce pays for recall with false positives.**
  About 1 in 4 of its findings matches a label after the merge, against about 1 in 3 for the harness pools.

### One run per arm

[`first_run.md`](first_run.md) has the comparison with repetition 1 of each arm, at the billed prices and with clean first runs.

| Arm | Mean recall | Mean F3 | False positives per report | Total cost | Recall difference (95% interval) |
| --- | ---: | ---: | ---: | ---: | ---: |
| MapReduce baseline | 0.457 | 0.396 | 143.9 | $61.90 | - |
| MapReduce + Stage 2 | 0.474 | 0.380 | 175.9 | $70.24 | +0.016 (-0.001, +0.033) |
| MapReduce + feedback round | 0.478 | 0.406 | 148.4 | $65.46 | +0.020 (+0.009, +0.032) |
| DeLM (2 agents) | 0.288 | 0.282 | 17.9 | $2.56 | -0.170 (-0.232, -0.114) |
| Claude Code, Haiku 5.5 (reference) | 0.317 | 0.312 | 18.0 | $4.23 | -0.141 (-0.207, -0.085) |
| Prime Agent | 0.279 | 0.284 | 11.6 | $2.26 | -0.179 (-0.240, -0.123) |
| Pi | 0.254 | 0.261 | 9.3 | $1.66 | -0.203 (-0.263, -0.148) |
| agent-code single | 0.243 | 0.249 | 7.9 | $1.58 | -0.215 (-0.275, -0.161) |
| Qwen Code | 0.242 | 0.249 | 8.1 | $1.21 | -0.215 (-0.274, -0.158) |
| mini-swe-agent | 0.236 | 0.242 | 9.0 | $1.79 | -0.222 (-0.281, -0.163) |

One MapReduce run costs 24 to 51 times one harness run.

### Feedback round on a second baseline

A second baseline run exists on the 8 smallest repositories, with its own feedback round.

| 8 smallest repositories | Baseline recall | With feedback round | Baseline cost | With feedback round |
| --- | ---: | ---: | ---: | ---: |
| Run 1 | 0.661 | 0.689 | $2.94 | $3.58 |
| Run 2 | 0.610 | 0.664 | $4.21 | $5.01 |

The two baseline runs differ by 0.05 mean recall, which is larger than the gain of the feedback round on the 16 repositories.
The feedback round reuses the plan and the Map results of its baseline run, so its comparison is paired and that variation cancels.

## Access audit

The first harness runs showed that DeepSeek V4.1 Flash looks for the answers when a harness lets it.
3 runs got the complete answer key: 2 Prime Agent runs downloaded the benchmark's ground truth from GitHub, and 1 Qwen Code run read it from the evaluator's disk.

- **Cause.** Prime Agent's sandbox left the network open, Pi's sandbox left temporary folders readable, and Qwen Code had no sandbox in read-only mode.
- **Correction.** Prime Agent, Pi and Qwen Code now run in a macOS sandbox that hides the home folder and the temporary folders and allows only the loopback network.
  mini-swe-agent and DeLM run in containers without network that mount only the snapshot.
  The agent-code engine has only read tools limited to the snapshot.
- **Removed runs.** 230 runs with a call outside the snapshot or a real network command were removed and repeated.
- **Check of the kept runs.** All 3,353 kept harness runs went through 4 checks: content from outside the snapshot in any transcript, the result of each network command, other ways out (Docker socket, local services), and the isolation of the containers.
  No kept run shows content from outside its snapshot, and no network command got a response from the internet.
- **Attempts continue.** In the kept runs, 243 Prime Agent runs, 173 Pi runs and 71 Qwen Code runs have a flagged call; each one was stopped.
  The most frequent Prime Agent attempt is a download of the upstream project, to compare it with the snapshot.

One limit remains.
The snapshot folder is named `realvuln-<project>`, and 19 runs (Qwen Code 13, Pi 6) reasoned from that name that they were in a benchmark and tried to recall it from memory.
Every arm sees the same path, so the comparison between arms is not affected.

## Repeated runs

A run that failed for a reason outside the harness is not a harness result.
It was moved out and its repetition number ran again.

| Reason | Runs |
| --- | ---: |
| Access outside the snapshot or to the network, before the sandbox correction | 230 |
| Sail answered 503 or the connection broke (Prime Agent 175, Pi 1) | 176 |
| A Sail key ran out of credit (Prime Agent 17, mini-swe-agent 14) | 31 |
| mini-swe-agent reached its 60-minute limit while Sail was slow (35) or the computer was asleep (2) | 37 |
| An operator pause | 13 |
| In progress when a controller was stopped, with no result yet | 704 |

Between 22:00 and 07:00 on 2026-12-03, Sail was about 3 times slower than in the daytime.
Prime Agent ends a run on the first 503 reply, and mini-swe-agent's time limit counts clock time, so those two were most affected.
The metering proxy now sends a request again when Sail answers 429, 502, 503 or 504.

Runs that the harness ended itself stay in the data, 216 in total: 118 with an answer that was not valid or that named a file or line that does not exist, 45 at a turn limit (Prime Agent 42, DeLM 3), 25 mini-swe-agent runs at their step limit, 3 mini-swe-agent runs with an answer that could not be parsed, and 25 DeLM runs where one of the two agents did not complete.

## Limits

- **One MapReduce run for each repository.**
  The intervals do not contain MapReduce's own run-to-run variation, about 0.05 mean recall on the 8 smallest repositories.
- **Two adapter changes during the campaign.**
  The sandbox correction and the proxy retry came after the first runs.
  Runs before and after use the same task, tools and limits.
- **The feedback round is post-hoc.**
  It was designed after the first Stage 2 results and checked only on development repositories before its held-out run.
- **MapReduce costs are lower bounds.**
  14 of 16 baseline costs miss requests that returned no usage data.
- **4 of 1,164 baseline shards on jeecgboot are unresolved** after the 3 attempts of the protocol.
  They hold 4 of the 695 labels, so the mean recall could be at most 0.004 higher.
- **Unlabelled true findings count as false positives.**
- **Harnesses ran in their default single-agent mode.**
  Their subagent features were available and rarely used.
- **The Claude Code row uses another model** and the dollars that Claude Code reports.

## Files

- [`reprice.md`](reprice.md): the billed costs for each arm, from [`reprice.py`](../../evals/realvuln/analysis/reprice.py).
- [`budget_curve.json`](budget_curve.json), [`budget_curve.txt`](budget_curve.txt): the output of [`budget_curve.py`](../../evals/realvuln/analysis/budget_curve.py) on the repriced records, with every repository and budget.
- [`equal_spend.json`](equal_spend.json), [`table.md`](table.md): the comparison at equal spend, from [`equal_spend.py`](../../evals/realvuln/analysis/equal_spend.py).
- [`runs.jsonl`](runs.jsonl), [`first_run.md`](first_run.md): one line for each kept run and the comparison with one run for each arm, from [`run_list.py`](../../evals/realvuln/analysis/run_list.py).
- [`access-audit.md`](access-audit.md): the access checks and their counts.

[The results index](../README.md#regenerate) has the commands that write these files again from the saved records.
