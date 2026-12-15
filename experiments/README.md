# Earlier experiments

This folder is the record of the development of AMR+: every experiment before the final held-out results, with the scripts that made it.
It is the `evals/` tree of the earlier build of this project, on the agent-code engine, kept as it ran.
The final results, the figures and the saved run records are in [`results/`](../results/README.md).

- A path written as `evals/...` in these files is `experiments/...` here.
- The commit hashes and the development log that these files name belong to the development history, which is not part of this repository.
- The scripts call the earlier build's `agent` binary, which is not in this repository, so they cannot start new runs here.
  Their offline analysis steps and their tests still run.
- [`evals/`](../evals) and [`harnesses/`](../harnesses) have the maintained runners, analysis scripts and adapters for the `amr` binary.

| Folder | Contents |
| --- | --- |
| [`realvuln/`](realvuln/results/README.md) | The RealVuln runner as it ran, 14 entries and 3 label audits: the frozen baseline, the ledger simulations and pilots, the probes, the budget curve against mini-swe-agent and the first held-out comparison |
| [`ledger/`](ledger/README.md) | The claim, the plan and the held-out runbook of the ledger-guided second pass, with its analysis scripts |
| [`needles/`](needles/README.md) | Post-cutoff CVE cases: what cheap readers, replicates, specialists and more effort find (5 entries) |
| [`vloc/`](vloc/README.md) | VLoc Bench: the first baselines and the coverage diagnostic (7 entries) |
| [`judge/`](judge/README.md) | The root-cause judge and its rubric |
| [`SECURITY_SWARM_COMPARISON.md`](SECURITY_SWARM_COMPARISON.md) | The comparison with Cognition's Security Swarm |

Tests (Python 3.11, with `REALVULN` set to a RealVuln checkout):

```bash
for d in realvuln ledger needles vloc judge; do (cd experiments/$d && python3.11 -m unittest discover -p 'test_*.py'); done
```

The rest of this file is the guide to the frozen baseline of the earlier build.

## Running the baseline evaluations

This guide tells you how to run the frozen baseline on RealVuln and VLoc.
The baseline is agent-code's task-specific reproduction of Cognition's Agentic MapReduce, as described in [Agentic MapReduce](https://devin.ai/blog/agentic-map-reduce).
Each benchmark compares it with single-agent baselines on the same model, endpoint, task and source.

| Arm | What runs |
|---|---|
| `mapreduce` | `agent security-scan --completion`: planner, deterministic shards, Map workers, Reduce |
| `agent-code-single` | `agent security-scan --completion --single-agent`: one worker with the same engine and tools reads the whole repository |
| `mini-swe-agent` | mini-swe-agent with a shell in a read-only container without network access |

Read the "Fidelity" section before you compare results with Cognition's numbers.

## Fidelity to Cognition's description

The reproduction follows the published design.
Exact parity in strength is not established, because Cognition does not publish prompts, models, tool configuration, the Map false-positive gate or the deduplication rule.

**Map.**
Each worker gets one shard and the selector evidence, reads the code, and reports structured findings.
Cognition's workers are Devin sessions, which are full agents that can have a shell.
Our workers have only read and search tools (`FileRead`, `Grep`, `Glob`), so they cannot run code.
Both agent-code arms have these tools; mini-swe-agent has a shell.

**Reduce.**
- An agent selects one finding per root cause among findings that overlap, rejects findings without supporting source evidence, and assigns P0, P1 or P2.
  The reducer has no tools and works from the workers' findings, as the article describes.
- Each reducer call sees findings of one file only.
  A finding that starts within 20 lines after the end of an earlier finding in its group stays in that group, and a finding without a line range never starts a new group.
  A group closes at a gap once it reaches about 12 KB, so a long run of overlapping findings makes one large group.
- If a reducer call fails, all findings of its group pass through unreviewed.
  The report counts these groups and findings (`reducer_fallback_groups`, `reducer_fallback_findings`).
- A reducer priority replaces the worker's severity in the report; the Map record keeps the worker's value.
  A finding without a valid priority keeps the worker's severity.
- No model reconciles findings across files, synthesizes new conclusions or attributes ownership.
  The final ordering across files is a deterministic sort by severity.
- Attack chains are not synthesized, because the task excludes them.

**Verify.**
Cognition's Security Swarm adds a Verify stage that reproduces each serious finding in a sandbox against a running build.
This baseline does not include it.
Their published evaluation measures recall only, so use recall as the primary comparison and precision as a secondary one.

## Prerequisites

Keep every external checkout and work directory outside this repository.
The RealVuln runner refuses a checkout with uncommitted or untracked changes, so that every result names the code that produced it.
The commands below use `$DEPS` for external checkouts and `$RUNS` for work directories.
Run each block from the repository root unless the block starts with `cd`.

```sh
export REPO=$PWD                    # this repository
export DEPS=$HOME/amr-deps RUNS=$HOME/amr-runs
mkdir -p "$DEPS" "$RUNS"
```

1. Install Docker, Rust 1.97, Python 3.11 and [uv](https://docs.astral.sh/uv/).
2. Build the agent from a clean, committed checkout.

   ```sh
   cargo +1.97 build --release --locked -p agent-code
   ```

   A campaign calls `target/release/agent` for every attempt, so do not rebuild it while a campaign runs.
   To build another version during a campaign, use a separate target directory, for example `CARGO_TARGET_DIR=$DEPS/agent-next cargo +1.97 build --release --locked -p agent-code`.

3. Make a Python environment for the runners and mini-swe-agent.
   It was tested with mini-swe-agent 2.4.6 at commit `04d809c` and litellm 1.109.1.

   ```sh
   git clone https://github.com/SWE-agent/mini-swe-agent "$DEPS/mini-swe-agent"
   git -C "$DEPS/mini-swe-agent" checkout 04d809c
   uv venv -p 3.11 "$DEPS/venv"
   VIRTUAL_ENV="$DEPS/venv" uv pip install -e "$DEPS/mini-swe-agent" pyyaml tqdm "litellm==1.109.1"
   export PY="$DEPS/venv/bin/python" PYTHONDONTWRITEBYTECODE=1
   ```

   `PYTHONDONTWRITEBYTECODE=1` stops Python from writing bytecode files into the checkout, which would make it dirty.

4. Get VLoc and build the sandbox image. RealVuln uses the same image for mini-swe-agent.

   ```sh
   git clone https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark "$DEPS/vloc"
   git -C "$DEPS/vloc" checkout fa50b671aa0b954d73691d6ef8d592d42a2ac1e0
   docker build -t vulnerability-localization-benchmark-sandbox "$DEPS/vloc"
   ```

5. Write a litellm price file, `$DEPS/registry.json`.
   Both runners refuse to start without prices, because every run records its cost.

   ```json
   {
     "openai/deepseek-ai/DeepSeek-V4.1-Flash-1017": {
       "litellm_provider": "openai", "mode": "chat",
       "max_input_tokens": 131072, "max_output_tokens": 16384,
       "input_cost_per_token": 7e-08, "cache_read_input_token_cost": 5e-09, "output_cost_per_token": 2.2e-07
     }
   }
   ```

6. Put the provider key in the environment variable `SAIL_API_KEY`, and nowhere else.
   Do not write it in a file in the repository or in a command line.
   The commands use Sail Research's OpenAI-compatible endpoint.

Keep Docker running, and keep the computer awake for the whole campaign (on macOS, run each long command under `caffeinate -dims`).

## RealVuln

[`realvuln/realvuln.py`](realvuln/realvuln.py) runs every arm on [RealVuln](https://github.com/kolega-ai/Real-Vuln-Benchmark) repositories and scores each run with RealVuln's own parser, matcher and scorecard.

```sh
git clone https://github.com/kolega-ai/Real-Vuln-Benchmark "$DEPS/realvuln"
git -C "$DEPS/realvuln" checkout 015244597a86d107f86f9574f9eda6d20928f156
```

The frozen protocol uses eight repositories.
The array form works in both bash and zsh.

```sh
REPOS=(fineract realvuln-openmrs-core realvuln-shopizer realvuln-juice-shop realvuln-dvws-node
       realvuln-djangoat vc-claude-code-seeded-v2-support-desk-fastapi vc-codex-high-seeded-v3-hr-payroll-remix)
```

### 1. Pilot gate

Run one replicate of each arm on the smallest repository, in its own work directory, and check the records.
The gate checks record integrity, cost accounting and scoring.
It has no recall threshold.

```sh
cd "$REPO/evals/realvuln"
"$PY" realvuln.py run --realvuln "$DEPS/realvuln" --work "$RUNS/realvuln-pilot" \
  --repos vc-claude-code-seeded-v2-support-desk-fastapi --repetitions 1 \
  --agent "$REPO/target/release/agent" --model-registry "$DEPS/registry.json" \
  --map-concurrency 48 --single-turns 84 --amr-workers 2 --mini-workers 1
"$PY" check_gate.py "$RUNS/realvuln-pilot" vc-claude-code-seeded-v2-support-desk-fastapi
```

Start the main stage only if the gate prints `PASS`.
A cost marked `lower_bound` passes when its only cause is provider requests that failed in transit and reported no usage.

### 2. Main stage

```sh
cd "$REPO/evals/realvuln"
"$PY" realvuln.py run --realvuln "$DEPS/realvuln" --work "$RUNS/realvuln-baseline" \
  --repos "${REPOS[@]}" --repetitions 3 --mini-repetitions-file mini-repetitions.json \
  --agent "$REPO/target/release/agent" --model-registry "$DEPS/registry.json" \
  --map-concurrency 48 --single-turns 84 --amr-workers 24 --mini-workers 16
"$PY" realvuln.py table --realvuln "$DEPS/realvuln" --work "$RUNS/realvuln-baseline"
```

- MapReduce and the single agent run three replicates per repository.
- [`mini-repetitions.json`](realvuln/mini-repetitions.json) sets mini-swe-agent's replicates per repository, so that its spend curve reaches the mean cost of one MapReduce replicate.
  The counts were fixed from pilot costs before the main stage.
- The job order is shuffled with a recorded seed (`--seed`, default 20261120).
- Expect about $60 to $80 and about four hours on the DeepSeek V4.1 Flash endpoint.
  Large Java repositories (fineract, openmrs-core) take the longest.

**Restarts.**
Run the same command again.
Each replicate has a fixed allowance of attempts (`--retries` + 1), and each attempt is saved before it starts.
A restart keeps finished results and never adds attempts.
A lock stops two controllers from using the same replicate.
The runner refuses to continue if a setting, the agent binary, the runner, the benchmark revision or a source export changed.

**Outputs** in the work directory:

| File | Contents |
|---|---|
| `settings.json` | Pinned model, endpoint, settings, binary and runner hashes, harness and benchmark revisions, tool versions |
| `campaign.json` | The job plan, seed and worker counts of each invocation |
| `runs/<arm>/<repo>-<rep>/record.json` | One replicate: status, every attempt, findings, scores, cost, provenance |
| `summary.json` | One row per replicate |
| `curve.json` | Union recall of replicates 1..k against their summed cost, per repository and arm |
| `missing.json` | Planned jobs that have no record |

Report every planned replicate, including incomplete ones, with its status.
The primary measure is mean recall of one replicate per repository.
Union recall over replicates is a separate measure of repeated-run coverage.
A cost marked `lower_bound` excludes requests whose usage is unknown.

### Replaying Reduce for runs made before reducer protocol 2

Runs made with a binary before reducer protocol 2 used fixed reducer groups of four findings.
`replay-reduce` runs only Reduce again on the saved Map findings of every MapReduce replicate.
The results form the arm `mapreduce-reduce-replay`.
New runs do not need it.

- The model, endpoint, output cap, concurrency and scan settings come from the campaign's `settings.json`.
- The replay binary, runner, harness revision and retry allowance are pinned in `replay-settings.json`, and one lock covers the whole replay; a restart or a second controller with different ones is refused.
- Only an attempt that produced no report with an execution status is retried.
- Each record has a `replay_disposition`: `replayed`, `parent_without_map` (the parent's planner failed, so its result stands), `missing_evidence` (a parent artifact is gone) or `infrastructure_failed`.
  A `missing_evidence` row has no metrics: the table counts it in `n` (measured/recorded) but not in the means, and the spend curve stops before it.
- A replay keeps every cause of an incomplete parent other than Reduce, and a parent recorded before causes were recorded stays incomplete.
- `seconds` is the parent's end-to-end time, including its own Reduce; `replay_seconds` is the replay alone.

```sh
cd "$REPO/evals/realvuln"
"$PY" realvuln.py replay-reduce --realvuln "$DEPS/realvuln" --work "$RUNS/realvuln-baseline" \
  --agent "$DEPS/agent-next/release/agent"
```

## VLoc

[VLoc](https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark) asks for the files that contain one known vulnerability, on a vulnerable snapshot and on its patched snapshot.
The frozen comparison uses eight canary cases from the development sample: [`vloc/samples/canary8.json`](vloc/samples/canary8.json).
The sample's `model` and `settings` fields record how the original development sample was drawn.
The runners take the model and scan settings from the command line, as shown below.

```sh
CASES=(2Bmd5pv4 OYsl0ZHJ ckNGeAGA 4KsrsSX6 roPKCrYk U2diYkzg F9JudfVi EfavGTgh)
```

Download and verify the archives with the benchmark's own downloader:

```sh
"$PY" - "$DEPS/vloc" "$RUNS/vloc-archives" "${CASES[@]}" <<'EOF'
import csv, importlib.util, sys
bench, out, cases = sys.argv[1], sys.argv[2], sys.argv[3:]
spec = importlib.util.spec_from_file_location("dl", f"{bench}/data/downloader_and_verifier.py")
dl = importlib.util.module_from_spec(spec); spec.loader.exec_module(dl)
rows = {r["alpha_id"]: r for r in csv.DictReader(open(f"{bench}/data/manifest.csv"))}
for case in cases:
    print(case, dl.process_entry(rows[case], out, None), flush=True)
EOF
```

### MapReduce

[`vloc/coverage_diagnostic.py`](vloc/coverage_diagnostic.py) plans each snapshot, runs the full scan, and reports where gold files were selected, read, flagged and reported.

```sh
COMMON=(--benchmark "$DEPS/vloc" --sample evals/vloc/samples/canary8.json --work "$RUNS/vloc-mapreduce"
        --archives "$RUNS/vloc-archives" --agent target/release/agent
        --model deepseek-ai/DeepSeek-V4.1-Flash-1017 --api-base-url https://api.sailresearch.com/v1
        --api-key-env SAIL_API_KEY --only "${CASES[@]}")
"$PY" evals/vloc/coverage_diagnostic.py plan "${COMMON[@]}" --workers 16
"$PY" evals/vloc/coverage_diagnostic.py full "${COMMON[@]}" --workers 16 --map-concurrency 12
for stage in report headroom curve; do
  "$PY" evals/vloc/coverage_diagnostic.py $stage "${COMMON[@]}" > "$RUNS/vloc-mapreduce/$stage.txt"
done
```

Run a stage again to continue after a stop.
Each scan keeps every attempt and its history, and a restart counts a stopped attempt against the allowance.
`headroom` prints the number of finished vulnerable/patched pairs per stage.
`report.json` lists every stage, case and phase without a result under `unavailable`, with the reason.
A scan counts as finished only when its report carries a known execution status.

For scans made before reducer protocol 2, the `replay-reduce` stage runs only Reduce again into `full-reduce-replay`.
Pass the new binary with `--agent` and the same `--map-concurrency` as the full stage.
The replay pins the binary, model, endpoint, output cap, concurrency and retry allowance in `full-reduce-replay/settings.json`, and a lock stops a second controller.

### Harness × arm matrix

[`vloc/harness_matrix.py`](vloc/harness_matrix.py) runs each case and phase on every harness in [`vloc/harness_matrix.json`](vloc/harness_matrix.json) (an agent-code control and qwen and deepseek through Sail, anti-gravity on your Google sign-in) and every arm (MapReduce with 16 turns per Map worker; a single whole-repository agent and DeLM with `--board-agents 2`, both with 84 turns per worker, as RealVuln's single agent), scores them with VLoc's scorer, and resumes where it stopped. A run is reused only if it finished (`complete` or `no_dispatch`) with the same settings; failed runs run again. `--plans DIR` gives the MapReduce arm a saved plan per case (`DIR/<case>-<hint>.json`) to keep planner variance out of the comparison. `summary` counts missing runs and adds a paired F1 over the cases every listed harness and arm finished. `codex`, `anti-gravity` and `deepseek` have no turn limit, only the worker deadline. Set `SAIL_API_KEY`, sign in to `agy` once, and run `python3 harnesses/install_agy_board.py` once for the anti-gravity DeLM arm.

```sh
"$PY" evals/vloc/harness_matrix.py run --benchmark "$DEPS/vloc" --sample evals/vloc/samples/canary8.json \
  --archives "$RUNS/vloc-archives" --work "$RUNS/vloc-harnesses" --agent target/release/agent --canary --workers 2
"$PY" evals/vloc/harness_matrix.py summary --work "$RUNS/vloc-harnesses"
```

`--harnesses`, `--arms`, `--phases`, `--only` and `--hint none` narrow a run. `--worker-access write` (or `"worker_access"` in the JSON) gives every worker a shell and edits on its own throwaway copy; records and run names carry the access, so read and write runs can share a work directory. Edit the JSON to change models, for example the Sail model IDs, which were not checked against Sail's catalog.

### mini-swe-agent

[`vloc/single_agent.py`](vloc/single_agent.py) runs mini-swe-agent twice on each snapshot of the sample.

```sh
export OPENAI_API_KEY="$SAIL_API_KEY"   # litellm reads the key from this variable
"$PY" evals/vloc/single_agent.py --benchmark "$DEPS/vloc" --work "$RUNS/vloc-mini" \
  --sample evals/vloc/samples/canary8.json --archive-cache "$RUNS/vloc-archives" \
  --provider litellm --model openai/deepseek-ai/DeepSeek-V4.1-Flash-1017 \
  --model-kwargs '{"api_base": "https://api.sailresearch.com/v1", "max_tokens": 16384}' \
  --model-registry "$DEPS/registry.json" --workers 16
"$PY" evals/vloc/summarize.py "$RUNS/vloc-mini"
```

[`vloc/README.md`](vloc/README.md) describes both runners and the scoring in detail.

## SWE-sweep

[SWE-sweep](https://github.com/facebookresearch/swe-sweep) is not part of this baseline.
Do not run it with this harness yet.

- Its task is to find and repair as many bugs as possible in a repository.
  Its scorer applies a unified patch and runs hidden tests.
- Every arm here reports findings, not patches, so SWE-sweep cannot score it.
  A SWE-sweep arm needs a separate repair stage: writable worker copies, patch integration and visible-test validation (see `IMPLEMENTATION_PLAN.md` of the earlier build).
  Cognition's description also hands confirmed findings to a separate agent for repair, outside MapReduce.
- At commit `7310266`, a task definition such as `tasks/swe-sweep__dayjs/task.toml` declares 16 CPUs, 65,536 MB of memory, 102,400 MB of storage and an agent timeout of 43,200 seconds (12 hours).
  Plan machines for those limits.

Its theme, coverage across many bugs in one repository, matches this project.
Plan it as a later benchmark, after the repair stage exists.
