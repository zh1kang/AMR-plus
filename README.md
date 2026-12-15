# AMR+

[![CI](https://github.com/zh1kang/AMR-plus/actions/workflows/ci.yml/badge.svg)](https://github.com/zh1kang/AMR-plus/actions/workflows/ci.yml)

An open implementation of Agentic MapReduce that finds vulnerabilities in whole repositories, with an evaluation at equal spend against seven other agent harnesses.

The first pass, **AMR**, follows Cognition's public description of [Agentic MapReduce](https://devin.ai/blog/agentic-map-reduce).
It is our own implementation, not Cognition's system.
**AMR+** adds an exploratory feedback round.

<p align="center">
  <img src="results/figures/overview.svg" alt="The AMR+ pipeline: Plan, Select and batch, Map, Reduce and Report, with the feedback round between Map and Reduce" width="860">
</p>

1. **Plan.** A planner turns the task into selectors (regular expressions or syntax-tree queries).
2. **Select and batch.** A script applies the selectors and splits the matches into shards.
3. **Map.** One worker for each shard investigates it with read-only tools and reports structured findings.
4. **Feedback round (AMR+ only).** A ledger records, without a model call, which files Map read and what it reported.
   A planner reads the ledger and asks for up to 6 follow-up investigations, each answered by one worker, with a target of 20% of the cost of the first pass.
5. **Reduce.** A reducer merges the findings of each file into one report.

## Quick start

```bash
docker build -t amr-plus .
docker run --rm amr-plus results/regenerate.sh            # make the result tables again, without a model call
docker run --rm amr-plus cargo +1.97 test --all-targets   # run the tests
```

[Build and check](#build-and-check) has the steps without a container, and [Reproduce a run](#reproduce-a-run) has the steps for a live run, which needs an API key.

## Results

Mean over 16 held-out [RealVuln](https://github.com/kolega-ai/Real-Vuln-Benchmark) repositories with 695 labels.
One AMR run sets the budget of each repository.
Each row below AMR is a pool of independent runs that fits this budget, merged into one report; the last row, AMR+, is the AMR run with the feedback round.

| System | Model | Recall | Difference from AMR (95% interval) | F3 | Unmatched findings per report |
| --- | --- | ---: | ---: | ---: | ---: |
| **AMR** | DeepSeek V4.1 Flash | **45.3%** | - | **39.3%** | 142.0 |
| DeLM (our port, 2 agents) | DeepSeek V4.1 Flash | 40.3% | -5.1 (-9.5, -0.6) | 37.6% | 62.8 |
| Pi | DeepSeek V4.1 Flash | 38.9% | -6.5 (-11.7, -1.9) | 37.2% | 42.7 |
| Qwen Code | DeepSeek V4.1 Flash | 37.4% | -8.0 (-12.7, -4.5) | 35.1% | 56.6 |
| Prime Agent | DeepSeek V4.1 Flash | 37.1% | -8.2 (-13.3, -4.0) | 35.7% | 41.7 |
| mini-SWE-agent | DeepSeek V4.1 Flash | 37.0% | -8.4 (-14.9, -2.7) | 35.4% | 53.4 |
| agent-code, single agent | DeepSeek V4.1 Flash | 33.9% | -11.5 (-16.1, -7.7) | 32.2% | 46.2 |
| Claude Code (reference) | Claude Haiku 5.5 | 41.7% | -3.6 (-8.0, +0.5) | 39.3% | 46.9 |
| AMR+ (5.7% more aggregate spend) | DeepSeek V4.1 Flash | 47.0% | +1.7 (+0.6, +2.8) | 40.0% | 146.1 |

<p align="center">
  <img src="results/figures/main.png" alt="Mean recall of each system at equal spend, and its difference from AMR with the 95% interval" width="760">
</p>

- **AMR finds more at equal spend, and it costs review work.** It has higher recall than each of the six systems on the same model, with 2.3 to 3.4 times their unmatched findings.
- **The lead comes from the smaller repositories.** On the four above 200,000 lines, AMR reaches 14.2% and DeLM 19.0%.
- **Most misses are not coverage misses.** A worker read within ten lines of the label and did not report the flaw in 42.8% of AMR's misses; 11.0% are in code that no worker reached.
- **The gain of the feedback round is small.** It is 1.7 points in the single paired run and 0.9 points over ten repeated Reduce runs.
  We do not know that the ledger causes it: the ledger adds 0.8 points (0.1 to 1.5) in [one experiment](results/feedback-ablations/RESULTS.md) and 0.5 points (-0.2 to 1.2) in a [preregistered repeat](results/feedback-mechanism/ledger-information/RESULTS.md).

**Limits.** The results are for one benchmark, one primary model and one AMR run for each repository.
On the eight smallest repositories, merging a second AMR run adds 5.6 points of recall, so one run does not find all that AMR can find.
The benchmark includes public training applications that the models may have seen.

[`results/`](results/README.md) has every table and figure, the limits and the saved records that reproduce them.
[`experiments/`](experiments/README.md) has the earlier experiments of the project.

## Status

- The held-out runs were made with the earlier build of this project, on the [agent-code](https://github.com/avala-ai/agent-code) engine.
  This repository is a new implementation of the pipeline and the evaluation code.
- The `amr` binary replays the saved AMR and AMR+ attempts to the same artifacts, without a model call.
  The results in this repository come from the earlier build, not from this binary.
- The on-disk artifacts, prompts and `config.json` identity are byte-compatible with the saved runs, so a saved attempt can be resumed and replayed.
- This build does not have Stage 2, the single-agent mode or the mode that runs another harness as the worker.
  Those arms of the comparison need the earlier build.
- There is no Verify stage.
  Cognition's system also reproduces each serious finding against a running build; this project does not, so recall is the primary measure and a finding is a candidate for review.

## Layout

| Path | Contents |
|---|---|
| `crates/amr` | Library: stages, worker turn loop, provider, tools, artifacts |
| `crates/amr/src/scan` | Settings validation, the parent attempt of a resume, the run |
| `crates/amr/src/stage` | Inventory, plan, planner, select, batch, map, reduce, refine |
| `crates/amr/src/worker` | Turn loop, compaction, continuations, spend meter |
| `crates/amr/src/provider` | Chat Completions client, retries and limits, usage ledger, price table |
| `crates/amr/src/tool` | `FileRead`, `Grep`, `Glob`, `SourceInventory` and the read scope |
| `crates/amr/src/artifact` | Worker records, `report.json`, `failure.json`, the attempt directory |
| `crates/amr-cli` | The `amr` binary |
| `evals/realvuln` | RealVuln runners, feedback arm and analysis scripts |
| `harnesses` | Worker harness adapters and the DeLM board |
| `results` | Held-out results, figures and the saved run records |
| `experiments` | The earlier experiments, with the scripts of the earlier build that made them |

## Build and check

You need Rust 1.97 with `clippy` and `rustfmt`, and [ripgrep](https://github.com/BurntSushi/ripgrep) 15 on the `PATH`.
The `Grep` tool calls `rg`, and the tests compare its output byte for byte; ripgrep 13 gives other output for some searches.

```bash
rustup toolchain install 1.97 --component clippy,rustfmt
cargo +1.97 build --release --locked -p amr-cli
cargo +1.97 check --all-targets
cargo +1.97 test --all-targets
cargo +1.97 clippy --all-targets -- -D warnings
cargo +1.97 fmt --all -- --check
```

Tests make no network call outside the loopback interface and need no API key.
Unset provider keys (`AMR_API_KEY`, `SAIL_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`) before you run them.

Python tests (Python 3.11):

```bash
python3.11 -m unittest discover -s evals/realvuln -p 'test_*.py'
python3.11 -m unittest discover -s evals/realvuln/analysis -p 'test_*.py'
python3.11 -m unittest discover -s harnesses -p 'test_*.py'
```

Set `REALVULN` to a RealVuln checkout to run the scoring tests.
Install `evals/requirements.txt` to run the mini-swe-agent adapter tests.

### In a container

The [`Dockerfile`](Dockerfile) builds the binary and installs every requirement, with RealVuln at the pinned commit.

```bash
docker build -t amr-plus .
docker run --rm amr-plus cargo +1.97 test --all-targets
docker run --rm amr-plus results/regenerate.sh
```

[`results/regenerate.sh`](results/regenerate.sh) makes the result tables again from the saved records, without a model call, and compares them with the committed files.

### Checks against saved runs

These tests read saved held-out attempts and never write to them.

```bash
AMR_HELDOUT_DIR=/path/to/heldout cargo +1.97 test --release --test golden_findings -- --ignored
AMR_HELDOUT_DIR=/path/to/heldout cargo +1.97 test --release --test golden_refine -- --ignored
```

The replay test runs every saved attempt through the full pipeline with a worker that answers from the saved records, and compares each artifact byte for byte.
It needs a copy of the saved runs, because the reuse keys hash the scan root:

```bash
AMR_HELDOUT_COPY=/path/to/copy cargo +1.97 test --release --test golden_refine rekey -- --ignored
AMR_HELDOUT_COPY=/path/to/copy cargo +1.97 test --release --test replay every_saved -- --ignored --nocapture
```

`AMR_REPLAY_ONLY=TEXT` replays only the attempts whose path contains `TEXT`.

## Command line

```bash
amr --api-base-url URL --model MODEL security-scan SNAPSHOT --completion \
  --task-file TASK --artifacts NEW_ATTEMPT_DIR --format json
```

| Flag or variable | Meaning |
|---|---|
| `--api-base-url`, `AMR_API_BASE_URL` | OpenAI-compatible Chat Completions endpoint |
| `--model`, `-m`, `AMR_MODEL` | Default model of every role |
| `AMR_API_KEY` | API key; `--api-key` also works, but puts the key on the command line |
| `--completion` | Required: run every selected shard to an audited end |
| `--task`, `--task-file` | The task (at most 8,192 bytes), for a new plan |
| `--plan FILE` | A saved `plan.json` |
| `--resume-from DIR` | Reuse the complete work of an earlier attempt; needs `--plan` |
| `--batch-size` (40), `--max-concurrency` (6) | Signals per shard, workers and requests in flight |
| `--planner-turns` (6), `--map-turns` (6), `--reduce-turns` (3) | Turn limits |
| `--map-wrap-up` | A Map worker at its turn limit gets one final turn without tools |
| `--scan-output-tokens` (4096) | Output limit of every request |
| `--planner-model`, `--map-model`, `--reduce-model` | Per-role models |
| `--reduce-dedup-only`, `--reduce-deterministic` | Other reducers |
| `--refine-budget-usd`, `--refine-prices`, `--refine-max-questions` (6) | Feedback round |
| `--refine-preview`, `--refine-planner-model`, `--refine-planner-reasoning-effort`, `--refine-planner-prices` | Feedback round options |
| `--refine-no-ledger` | Feedback round without the ledger: the planner and the workers get no record of what the first pass read and reported |
| `--output FILE`, `--severity-threshold` (P1) | Report file and exit threshold |

Exit codes: 0 for a complete scan below the threshold, 2 for a finding at or above the threshold, 3 for an incomplete scan, a scan that dispatched nothing, or failed workers.
Code 2 comes before code 3.
A usage error also exits with 2, so read the state from the artifacts, as the runners do.

The attempt directory gets `harness.json`, which keeps the saved keys (`agent_code_version` stays `0.30.0`) and adds `build` with the binary's version, source commit and `rg` version.

## Reproduce a run

The held-out runs used DeepSeek V4.1 Flash, `deepseek-ai/DeepSeek-V4.1-Flash-1017`, through Sail's OpenAI-compatible endpoint, with a 65,536-token output limit.
This build runs the `mapreduce` and `mapreduce-fb` arms and their reducer and planner ablations.
It does not have the single-agent, external worker, board or Stage 2 modes, so the `mapreduce-pp` (Stage 2, an earlier second pass), `agent-code-single`, harness and `delm` arms need the earlier build.

| Arm | What runs |
|---|---|
| `mapreduce` | `amr security-scan --completion`: planner, deterministic shards, Map workers, Reduce |
| `mapreduce-fb` | A feedback round on a finished `mapreduce` run, made by `refine_arm.py` |

### Requirements

- Rust 1.97, ripgrep 15, Python 3.11 and [uv](https://docs.astral.sh/uv/).
  The container image has them, with `$PY` and `$RV` set; mount a folder for `$RUNS` and pass the key with `-e SAIL_API_KEY`.
- A Sail API key in `SAIL_API_KEY`.
  Keep keys in the environment only.
- Work directories outside this repository.
  The runners refuse a checkout with uncommitted changes, so that every result names the code that produced it.
- A new work directory for this binary: a work directory pins the binary hash, so it refuses a different build.

### Set up

1. Set the paths.

   ```bash
   export REPO=$PWD DEPS=$HOME/amr-deps RUNS=$HOME/amr-runs
   mkdir -p "$DEPS" "$RUNS"
   ```

2. Build the binary from a clean, committed checkout.
   Do not rebuild it while a campaign runs, because every attempt calls the same binary.

   ```bash
   cargo +1.97 build --release --locked -p amr-cli
   ```

3. Make the Python environment.

   ```bash
   uv venv -p 3.11 "$DEPS/venv"
   VIRTUAL_ENV="$DEPS/venv" uv pip install -r evals/requirements.txt
   export PY="$DEPS/venv/bin/python" PYTHONDONTWRITEBYTECODE=1
   ```

   `PYTHONDONTWRITEBYTECODE=1` stops Python from writing bytecode into the checkout, which would make it dirty.

4. Get RealVuln at the pinned commit.

   ```bash
   git clone https://github.com/kolega-ai/Real-Vuln-Benchmark "$DEPS/realvuln"
   git -C "$DEPS/realvuln" checkout 015244597a86d107f86f9574f9eda6d20928f156
   export RV="$DEPS/realvuln"
   ```

5. Write the litellm price file `$DEPS/registry.json`.
   The runners refuse to start without prices, because every run records its cost.

   ```json
   {
     "openai/deepseek-ai/DeepSeek-V4.1-Flash-1017": {
       "litellm_provider": "openai", "mode": "chat",
       "max_input_tokens": 131072, "max_output_tokens": 65536,
       "input_cost_per_token": 7e-08, "cache_read_input_token_cost": 5e-09, "output_cost_per_token": 2.2e-07
     }
   }
   ```

6. List the 16 held-out repositories of `evals/realvuln/holdout.json`.

   ```bash
   python3 -c "import json; print(*(c['repo'] for c in json.load(open('evals/realvuln/holdout.json'))['considered'] if c['decision'].startswith('drawn')))" > "$RUNS/repos.txt"
   ```

### Run

Run each step from `evals/realvuln`.
The runners use `target/release/amr` in this repository unless `--agent` names another binary.
A restart with the same command keeps finished results, and each run has a fixed allowance of `--retries` + 1 attempts.

1. Export each repository at its pinned commit.

   ```bash
   cd "$REPO/evals/realvuln"
   $PY realvuln.py prepare --realvuln "$RV" --work "$RUNS/amr" --repos $(cat "$RUNS/repos.txt")
   ```

2. Check the setup with one baseline run on one small repository.

   ```bash
   $PY realvuln.py run --realvuln "$RV" --work "$RUNS/pilot" --repos realvuln-dvna \
     --arms mapreduce --repetitions 1 --output-tokens 65536 --model-registry "$DEPS/registry.json"
   ```

3. Run the first pass (AMR).

   ```bash
   $PY realvuln.py run --realvuln "$RV" --work "$RUNS/amr" --repos $(cat "$RUNS/repos.txt") \
     --arms mapreduce --repetitions 1 --output-tokens 65536 --map-concurrency 16 \
     --model-registry "$DEPS/registry.json"
   ```

4. Run the feedback round (AMR+) on the finished first pass.

   ```bash
   $PY refine_arm.py run --realvuln "$RV" --parent "$RUNS/amr" --work "$RUNS/amr-fb"
   ```

Each work directory holds `settings.json` with the pinned model, settings, binary and runner hashes.
Each run writes `runs/<arm>/<repo>-<rep>/record.json` with its status, attempts, findings, scores and cost.
`evals/realvuln/analysis/ablations.json` lists the ablation arms with their runner steps and flags.

### Score

The analysis scripts make no model calls.
Run them from the repository root.
[`results/README.md`](results/README.md#regenerate) has the same steps on the saved records of the held-out runs.

1. Reprice the records at the billed prices into a mirror.

   ```bash
   A=evals/realvuln/analysis
   python3 $A/reprice.py --out "$RUNS/mirror" "$RUNS/amr" "$RUNS/amr-fb"
   ```

2. Build the budget curve, then the equal-spend comparison.

   ```bash
   python3 $A/budget_curve.py --realvuln "$RV" --work "$RUNS/mirror/amr" "$RUNS/mirror/amr-fb" \
     --fixed mapreduce-fb --multiples 0.25 0.5 1 --out "$RUNS/curve"
   python3 $A/equal_spend.py --curve "$RUNS/curve/budget_curve.json" --out "$RUNS/equal-spend"
   ```

3. Write the run list.

   ```bash
   python3 $A/run_list.py --out "$RUNS/run-list" "$RUNS/mirror/amr" "$RUNS/mirror/amr-fb"
   ```

### Prices

The runner records DeepSeek V4.1 Flash at Sail's `balanced` tier: $0.07, $0.005 and $0.22 per million input, cached and output tokens.
Sail billed every request at its default tier, `asap`: $0.09, $0.006 and $0.30.
`reprice.py` recomputes each cost from the record's token counts at the `asap` prices and stops if the tokens do not reproduce the recorded cost.
The `cost_usd` fields inside the artifacts come from a fixed legacy price table and are not a price source.

## Citation

```bibtex
@misc{amrplus2026,
  title  = {{AMR+}: Implementing, Extending, and Evaluating {Agentic MapReduce} for Vulnerability Localization},
  author = {Kha-Uong, Caleb and Wang, Brian and Hathaway, Lucas and Narasimhan, Karthik},
  year   = {2026},
  url    = {https://github.com/zh1kang/AMR-plus}
}
```

## License

MIT, see [`LICENSE`](LICENSE).
See `NOTICE` for the material ported from agent-code and `harnesses/delm/LICENSE` for the DeLM board.
