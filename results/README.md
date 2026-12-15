# Results

All runs are on the 16 held-out RealVuln repositories of [`holdout.json`](../evals/realvuln/holdout.json), with DeepSeek V4.1 Flash through Sail for every arm but Claude Code.
The runs were made on 2026-11-30 to 2026-12-05 with the earlier build of this project, on the agent-code engine.
The tables call AMR `MapReduce` or `mapreduce`, and AMR+ `MapReduce + feedback round` or `mapreduce-fb`.
Every table and figure of these runs was written again on 2026-12-12 from the saved run records, with the scripts of this repository and no model call.

| Entry | Question |
| --- | --- |
| [Held-out comparison at equal spend](heldout-equal-spend/RESULTS.md) | For the cost of one MapReduce run, does a pool of runs of another harness find as much, and does the feedback round find more? |
| [Held-out ablations](heldout-ablations/RESULTS.md) | Does a stronger planner model help, in the first pass or in the feedback round, and what does a deterministic Reduce change? |
| [Failure modes](failure-modes/RESULTS.md) | Where is a missed label lost in the pipeline, in the development runs, in the held-out runs and after the feedback round? |
| [Held-out breakdowns](heldout-breakdown/RESULTS.md) | Which repositories and weakness classes does each arm match, how much do the arms overlap, and where does the gain of the feedback round come from? |
| [Blinded review of strict scoring](blind-review/RESULTS.md) | Does strict matching agree with two blinded judge models on the same archived reports, and do the comparisons depend on the scoring rule? |
| [Ablations of the feedback round](feedback-ablations/RESULTS.md) | Does the gain of the feedback round survive repeated runs of Reduce, and does the ledger contribute to it? |
| [Reduce repeats on the saved candidates](feedback-mechanism/reduce-repeats/RESULTS.md) | How much does the score change when only Reduce runs again on the saved candidates of the baseline and of the feedback round? New runs of 2026-12-13 with the build of this repository, after a [preregistration](feedback-mechanism/PREREGISTRATION.md). |
| [Ledger information at the same budget target](feedback-mechanism/ledger-information/RESULTS.md) | Does the feedback round gain from the information of the first pass, or from a second round of work as such? New runs of 2026-12-13 with the build of this repository, after the same preregistration. |
| [Figures](#figures) | Which arm finds more at equal spend, where does the feedback round help, and how does recall grow with spend and with the share of a run's shards? |
| [Earlier experiments](#earlier-experiments) | What did the development runs show before the held-out runs? |

The commit hashes and branch names in the records and in the preregistration refer to the development history, which is not part of this repository.
The raw records keep the local paths of the machine that made them, because the reuse keys of the runs hash those paths.

## Main numbers

Mean over the 16 repositories, at the cost of one MapReduce run ($61.90 in total).
A harness row is a pool of its runs, merged into one report, whose summed cost fits that budget.
The interval is a paired bootstrap over repositories against the MapReduce baseline.

| Arm at 1x | Mean recall | Mean F3 | False positives per report | Recall difference (95% interval) |
| --- | ---: | ---: | ---: | ---: |
| MapReduce baseline | 0.453 | 0.393 | 142.0 | - |
| MapReduce + feedback round (1.06x the cost) | 0.470 | 0.400 | 146.1 | +0.017 (+0.006, +0.028) |
| Claude Code, Haiku 5.5 (another model, reference) | 0.417 | 0.393 | 46.9 | -0.036 (-0.080, +0.005) |
| DeLM (2 agents) | 0.403 | 0.376 | 62.8 | -0.051 (-0.095, -0.006) |
| Pi | 0.389 | 0.372 | 42.7 | -0.065 (-0.117, -0.019) |
| Qwen Code | 0.374 | 0.351 | 56.6 | -0.080 (-0.127, -0.045) |
| Prime Agent | 0.371 | 0.357 | 41.7 | -0.082 (-0.133, -0.040) |
| mini-swe-agent | 0.370 | 0.354 | 53.4 | -0.084 (-0.149, -0.027) |
| agent-code single | 0.339 | 0.322 | 46.2 | -0.115 (-0.161, -0.077) |

- **Recall.** At equal cost, MapReduce finds more than each of the 6 DeepSeek harnesses.
- **Feedback round.** It adds 0.017 mean recall for 6% more cost in this single pair of runs, with an interval above zero.
  Over ten repeated Reduce runs the gain is 0.009, and [a preregistered repeat](feedback-mechanism/ledger-information/RESULTS.md) does not detect an effect of the ledger.
- **False positives.** MapReduce pays for recall with 2.3 to 3.4 times the false positives of a harness pool.
- **Run for run.** One MapReduce run has 0.457 mean recall for $61.90; one harness run has 0.236 to 0.317 for $1.21 to $4.23.
  One MapReduce run costs 24 to 51 times one run of a DeepSeek harness.
- **Stage 2 is a negative result.** It adds 0.016 recall (interval -0.001 to +0.033) for 13% more cost, and it lowers F3.
- **A stronger planner does not pay.** Kimi-K3.1-Pro as the feedback planner gives the same recall as DeepSeek for 25 to 39 times the planner cost.
  As the first-pass planner it costs 1.8 to 6.1 times more and fails more often.

## Figures

### Recall at equal spend

<p align="center">
  <img src="figures/main.png" alt="Mean recall of each arm at equal spend, and its difference from MapReduce with the 95% interval" width="760">
</p>

The numbers are the table above.
Top: mean recall of each arm at the cost of one MapReduce run.
Bottom: the mean difference of recall from MapReduce, with the 95% interval of the paired bootstrap.

- The interval of the feedback round is above zero.
- The interval of each DeepSeek harness is below zero.
- The interval of Claude Code on Haiku 5.5 includes zero.

### The feedback round, for each repository

<p align="center">
  <img src="figures/feedback.png" alt="Recall of each held-out repository with and without the feedback round" width="760">
</p>

- The round raises recall on 8 repositories, changes nothing on 7 and lowers it on 1 (lamp-cloud, -0.018).
- The largest gains are on securityshepherd (+0.069), pygoat (+0.051) and logistics (+0.045).
- It changes nothing on the 3 repositories with the lowest recall (ofbiz, halo and broadleafcommerce), so it does not repair a first pass that finds little.

### Recall against spend

<p align="center">
  <img src="figures/scaling.png" alt="Mean recall against spend, on the 16 held-out repositories and on the 8 smallest" width="760">
</p>

- Every harness pool gains recall with more budget, and the gain for each doubling gets smaller.
  DeLM and Claude Code are still rising at 1x.
- No harness pool reaches MapReduce at the same spend.
- On the 8 smallest repositories, a second MapReduce run adds 0.056 mean recall (0.625 to 0.681), more than the last doubling of any harness pool.
- No harness has enough runs for a point above 1x, so the figure cannot show where the harness curves end.

### Recall against the share of a run's shards

<p align="center">
  <img src="figures/shards.png" alt="Recall of the Map findings against the share of a run's shards" width="760">
</p>

Recall of the Map findings of one MapReduce run when only a share of its shards is included, before Reduce.

| Share of shards, random order | 10% | 30% | 50% | 70% | 90% | 100% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Mean recall of 16 repositories | 0.109 | 0.260 | 0.368 | 0.431 | 0.477 | 0.495 |

- The gain for each added shard gets smaller, but recall still rises at 100% of the shards.
- Small repositories flatten after about 60% to 70% of their shards; large repositories rise almost in a straight line to 100%.
- Reduce loses 0.038 mean recall: 0.495 for the Map findings against 0.457 for the final reports.
- The figure removes shards from a fixed plan, so it cannot show what more shards than the planner made would find.

## Earlier experiments

[`experiments/`](../experiments/README.md) has every experiment before the held-out runs, with the scripts of the earlier build that made it.
All of them are on development repositories or on other benchmarks, but for the first held-out comparison (one run for each arm), which the equal-spend entry replaces.

| Group | Entries | Index |
| --- | ---: | --- |
| RealVuln: the frozen baseline, the ledger simulations and pilots, the probes, the budget curve against mini-swe-agent, the first held-out comparison with one run for each arm, and 3 label audits | 14 | [`experiments/realvuln/results`](../experiments/realvuln/results/README.md) |
| Post-cutoff CVE cases: what cheap readers, replicates, specialists and more effort find | 5 | [`experiments/needles`](../experiments/needles/README.md) |
| VLoc Bench: the first baselines and the coverage diagnostic | 7 | [`experiments/vloc/results`](../experiments/vloc/results/README.md) |
| The ledger-guided second pass: the claim, the plan and the held-out runbook | - | [`experiments/ledger`](../experiments/ledger/README.md) |
| The root-cause judge and its rubric | - | [`experiments/judge`](../experiments/judge/README.md) |

## Regenerate

The saved records are in [`records/`](records).

| Archive | Contents |
| --- | --- |
| `heldout-equal-spend.tar.gz` | `record.json` (at the billed prices) and `results.json` of the 3,417 kept runs |
| `heldout-ablations.tar.gz` | `record.json`, `results.json` and `map-results.json` of the 324 runs that the ablation entry scores |
| `heldout-baseline-map.tar.gz` | `shards.json` and `map-findings.json` of the last attempt of each of the 16 baseline runs |

The full run folders (transcripts and every attempt, about 32 GB) are not in the repository.
[`reprice.py`](../evals/realvuln/analysis/reprice.py) made the billed-price records from them; a new run of it on the full folders gives the same 3,417 records and the same [`reprice.md`](heldout-equal-spend/reprice.md).

[`regenerate.sh`](regenerate.sh) runs the steps below in a temporary folder and compares each file with the committed one:

```bash
RV=$HOME/amr-deps/realvuln results/regenerate.sh
```

Requirements: Python 3.12 or later, and RealVuln at the pinned commit (step 4 of [Set up](../README.md#set-up)).
Python 3.11 adds floating-point numbers in another way: it changes last digits in `equal_spend.json` and one interval bound in `first_run.md` by 0.001.
The figure scripts also need `matplotlib` and `numpy`.

```bash
export RV=$HOME/amr-deps/realvuln X=$(mktemp -d) AN=evals/realvuln/analysis
mkdir -p $X/billed $X/abl $X/map
tar -xzf results/records/heldout-equal-spend.tar.gz -C $X/billed
tar -xzf results/records/heldout-ablations.tar.gz -C $X/abl
tar -xzf results/records/heldout-baseline-map.tar.gz -C $X/map
B=$X/billed
```

Held-out comparison at equal spend:

```bash
python3 $AN/budget_curve.py --realvuln $RV --work $B/amr $B/amr-fb $B/pooled \
  --fixed mapreduce-fb --multiples 0.25 0.5 1 --out $X/equal
python3 $AN/equal_spend.py --curve $X/equal/budget_curve.json --out $X/equal
python3 $AN/run_list.py --out $X/equal --exclude-from-first-run amr2 --exclude-from-first-run amr2-fb \
  $B/amr $B/amr-pp $B/amr-fb $B/amr2 $B/amr2-fb $B/pooled
```

`budget_curve.py` writes `budget_curve.json` and `table.txt`; `table.txt` is [`budget_curve.txt`](heldout-equal-spend/budget_curve.txt) here.

Held-out ablations:

```bash
python3 $AN/score_ablations.py --realvuln $RV --heldout $X/abl/heldout --ablation $X/abl/ablation/heldout \
  --curve $X/equal/budget_curve.json --out $X/ablations
python3 $AN/harness_same_cwe.py --realvuln $RV --work $B/amr $B/pooled --out $X/ablations
```

Ablations of the feedback round:

```bash
python3 $AN/feedback_ablations.py --rows results/feedback-ablations --out $X/feedback
```

Figures:

```bash
python3 results/figures/repetition.py --repetition 2 $B/amr2 $X/amr2-rep2
python3 results/figures/repetition.py --repetition 2 $B/amr2-fb $X/amr2-fb-rep2
python3 $AN/budget_curve.py --realvuln $RV --work $B/amr $B/amr-fb $B/pooled \
  --fixed mapreduce-fb --multiples 0.0625 0.125 0.25 0.5 1 --out results/figures/data/scaling-16
python3 $AN/budget_curve.py --realvuln $RV --work $B/amr $X/amr2-rep2 $B/amr-fb $X/amr2-fb-rep2 $B/pooled \
  --fixed mapreduce-fb --multiples 0.0625 0.125 0.25 0.5 1 2 --out results/figures/data/scaling-small8
python3 results/figures/scaling.py
python3 results/figures/shard_curve.py --realvuln $RV --runs $X/map
python3 results/figures/shard_plot.py
python3 results/figures/main.py
python3 results/figures/feedback.py
```

Each command gives the committed data file byte for byte.
`main.py` and `feedback.py` read the committed `equal_spend.json` and `budget_curve.json`.
Each chart script takes `--paper` to write the chart in the paper's typeface into `figures/paper/`.
