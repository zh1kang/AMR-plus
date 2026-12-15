# Held-out comparison, one run per arm

Date: 2026-12-02.

**Corrected on 2026-12-03 by [the equal-spend entry](../../../../results/heldout-equal-spend/RESULTS.md).**
Two defects affect this entry.
Some first runs of Pi, Prime Agent and Qwen Code read files outside the repository or used the network, so those three rows are not valid here.
All DeepSeek costs use Sail's `balanced` price tier, and Sail billed the `asap` tier, about 1.3 times more.
The MapReduce rows and the other harness rows keep their scores.
The equal-spend entry has the one-run table with clean first runs and billed costs.
Live runs on the 16 held-out RealVuln repositories of [`holdout.json`](../../holdout.json).
Each of 10 arms has one run on each repository, 160 runs in total.

Question: with one run each, how much does Agentic MapReduce find against single-agent harnesses on the same model, and do our two additions find more than the baseline?

This entry does not compare the arms at equal spend.
One MapReduce run costs 23 to 56 times one single-agent run, so "the best method for the budget" is not answered here.

## Method

- **Model.** DeepSeek V4.1 Flash (`deepseek-ai/DeepSeek-V4.1-Flash-1017`) through Sail for 9 arms, with a 65,536-token output limit.
  Claude Code runs Claude Haiku 5.5 and is a reference row, not a same-model comparison.
- **Task.** The same task text for every arm, with read-only tools.
  No prompt contains a RealVuln label or a list of weakness classes.
- **Baseline (`mapreduce`).** The reproduction of Cognition's Agentic MapReduce under the fixed protocol: `--batch-size 10 --planner-turns 12 --map-turns 48 --map-wrap-up --reduce-turns 4`, Map concurrency 16.
- **Stage 2 (`mapreduce-pp`).** The registered contribution arm.
  It reuses the baseline run's plan and Map results, sends the 16 highest-ranked files to a second pass, and uses a Reduce that only removes duplicates.
- **Feedback round (`mapreduce-fb`).** A post-hoc arm, designed after the first Stage 2 results and checked only on development repositories before this run.
  It reuses the baseline run's plan and Map results.
  It builds a ledger of what Map read and reported, asks one planner for at most 6 investigation questions, runs one worker for each question, and then runs the baseline Reduce.
  The extra spend has a cap of 20% of the baseline run's cost.
- **Single-agent harnesses.** agent-code single agent, mini-swe-agent, Qwen Code, Pi and Prime Agent, plus DeLM with 2 agents on a shared board.
- **Scoring.** RealVuln's own matcher, strict recall as the primary measure, and F3 as the secondary measure.
  The repository is the statistical unit.
  Differences against the baseline use a paired bootstrap over repositories with 10,000 resamples.
- **Failed runs.** A run that did not complete keeps its valid findings and its cost.
- **Cost.** Sail prices of $0.07, $0.005 and $0.22 per million input, cached and output tokens.
  Claude Code's cost is the total it reports.
  The cost of the two addition arms is the baseline run's cost plus their own increment.

The settings of each campaign, with the binary and runner hashes, are in [`settings/`](settings).

## Results

| Arm | Mean recall | Pooled recall | Mean F3 | Precision | False positives per report | Total cost | Cost against baseline |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MapReduce baseline | 0.457 | 0.424 | 0.396 | 0.11 | 143.9 | $47.56 | 1.00x |
| MapReduce + Stage 2 | 0.474 | 0.443 | 0.380 | 0.10 | 175.9 | $53.89 | 1.13x |
| MapReduce + feedback round | 0.478 | 0.445 | 0.406 | 0.12 | 148.4 | $50.26 | 1.06x |
| agent-code single | 0.243 | 0.212 | 0.249 | 0.54 | 7.9 | $1.26 | 0.03x |
| mini-swe-agent | 0.236 | 0.191 | 0.242 | 0.48 | 9.0 | $1.46 | 0.03x |
| Qwen Code | 0.240 | 0.203 | 0.247 | 0.53 | 7.8 | $0.85 | 0.02x |
| Pi | 0.245 | 0.216 | 0.252 | 0.50 | 9.5 | $1.40 | 0.03x |
| Prime Agent | 0.266 | 0.230 | 0.270 | 0.44 | 12.6 | $1.46 | 0.03x |
| DeLM (2 agents) | 0.288 | 0.246 | 0.282 | 0.37 | 17.9 | $2.07 | 0.04x |
| Claude Code, Haiku 5.5 (reference) | 0.317 | 0.276 | 0.312 | 0.40 | 18.0 | $4.23 | 0.09x |

| Arm | Recall difference (95% interval) | F3 difference (95% interval) | Repositories won / tied / lost on recall |
| --- | ---: | ---: | ---: |
| MapReduce + Stage 2 | +0.016 (-0.001, +0.033) | -0.016 (-0.036, +0.003) | 9 / 3 / 4 |
| MapReduce + feedback round | +0.020 (+0.009, +0.032) | +0.010 (+0.000, +0.020) | 9 / 6 / 1 |
| agent-code single | -0.215 (-0.274, -0.161) | -0.146 (-0.183, -0.110) | 0 / 0 / 16 |
| mini-swe-agent | -0.222 (-0.281, -0.164) | -0.154 (-0.194, -0.113) | 0 / 0 / 16 |
| Qwen Code | -0.217 (-0.275, -0.160) | -0.149 (-0.187, -0.108) | 0 / 1 / 15 |
| Pi | -0.212 (-0.271, -0.156) | -0.144 (-0.183, -0.105) | 0 / 0 / 16 |
| Prime Agent | -0.192 (-0.251, -0.137) | -0.126 (-0.169, -0.084) | 0 / 1 / 15 |
| DeLM (2 agents) | -0.170 (-0.231, -0.113) | -0.114 (-0.153, -0.078) | 0 / 1 / 15 |
| Claude Code, Haiku 5.5 (reference) | -0.141 (-0.204, -0.085) | -0.083 (-0.122, -0.047) | 1 / 1 / 14 |

Out of 695 labels, the baseline matches 295 with 2,302 false positives.
Stage 2 matches 308 with 2,815, and the feedback round matches 309 with 2,375.
The per-repository table is in [`table.md`](table.md).

- **Run for run, MapReduce finds more than each harness.**
  It loses on recall to no DeepSeek harness on any repository, and it leads on F3.
  It does this at 23 to 56 times the cost and with about 10 times the false positives.
- **Stage 2 does not help.**
  Its recall gain is not clear, F3 goes down, and it adds 513 false positives for 13 more matched labels.
- **The feedback round gives a small recall gain.**
  It matches 14 more labels for 6% more cost, and it loses on one repository.
  The lower end of its F3 interval is at zero.

## Limits

- **One run per arm.**
  There is no measure of the variation between runs.
- **No equal-spend comparison.**
  Pooled single-agent runs at the baseline's cost are not in this entry.
- **The feedback round is post-hoc, and it runs Reduce again.**
  With one run, the effect of the new questions cannot be separated from the normal variation of Reduce.
  A first version of its cost meter stopped workers after about 2 turns.
  That defect was found on development repositories and corrected before the run reported here.
- **MapReduce costs are lower bounds.**
  1,136 of 73,653 baseline requests returned no usage data.
  The missing cost is about $3.9 if those tokens were cached, and at most $11.4 at the input price without jeecgboot.
- **One baseline shard failed.**
  On jeecgboot, one shard failed in all 3 attempts because its input was larger than the provider's limit.
  The run is scored as incomplete with the findings it has, and both additions inherit it.
- **Runs that did not complete.**
  DeLM has 5, Claude Code has 2, and mini-swe-agent, Qwen Code and Prime Agent have 1 each.
  The 2 MapReduce arms that use the normal Reduce have 1, which is jeecgboot.
- **Precision is low for MapReduce.**
  About 11% of its findings match a label.
  A finding that is real but not labelled counts as a false positive.

## Files

- [`records/`](records): the 160 run records, one per arm and repository.
  The home directory in recorded paths is replaced with `/HOME`.
- [`one_run.py`](one_run.py): reads `records/` and writes [`one_run.json`](one_run.json) and [`table.md`](table.md).
  Run it with `python3 one_run.py`.
- [`repos.txt`](repos.txt): the 16 repositories.
