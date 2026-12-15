# VLoc completion protocol

Results from every run so far, with write-ups, are in [results/](results/README.md).

Use Python 3.11 and build the agent binary from this checkout. The runner keeps verified snapshots, source transcripts, and attempt records in the supplied work directory. Use a durable private directory outside the source checkout.

The completion mode runs defensive source localization with read-only tools, an explicit inventory, uncapped selector matches, and resumable stage artifacts. It inventories ignored visible files and reads large UTF-8 files in pages. Hidden paths remain excluded by the scan's read scope. The inventory records that exclusion. Findings contain source evidence. The reducer returns a disposition for each finding ID, in bounded groups.

## Fidelity to the public architecture

| Stage | Cognition's public architecture | This implementation |
| --- | --- | --- |
| Plan | An agent authors a repository-specific relevance test. | The model inspects source and can page through eligible paths. The plan language supports regex and Python/JavaScript AST node predicates. |
| Shard | A deterministic pass emits signals and divides them into bounded batches. | Stable source ranges, selector IDs, and shard order bind the run to a saved plan and snapshot. The runner records paths excluded by local policy. |
| Map | Fresh workers investigate assigned signals and consult nearby source. | Each worker gets an independent context and can read throughout the visible snapshot. Structured dispositions distinguish investigated from unresolved work. |
| Reduce | An agent reconciles structured worker findings. | Deterministic deduplication precedes agent decisions on supported source locations. Large finding sets are processed in bounded groups. |

The reference is Cognition's July 1, 2026 public architecture description. Worker prompts, private selector implementations, and scheduling choices are local reproduction decisions. [Agentic MapReduce](https://devin.ai/blog/agentic-map-reduce)

## Calibration

Freeze a development sample using the earlier campaign's sample file.

```sh
python3.11 evals/vloc/evaluate.py freeze --phase development \
  --benchmark /path/to/vloc --prior-sample /path/to/prior/sample.json \
  --work /path/to/development
python3.11 evals/vloc/evaluate.py run --benchmark /path/to/vloc \
  --work /path/to/development --harness /path/to/harness \
  --agent /path/to/agent --pause-at-tokens 1000000
python3.11 evals/vloc/summarize.py /path/to/development
```

Choose the campaign pause threshold from available resources. It stops new scans between attempts. A scan in progress can exceed the threshold. For an interrupted scan, rerun the same command to reuse validated completed shards. Recovery restarts unfinished stages from their original inputs. Turn continuations keep context within a running stage.

Before freezing a held-out sample, review completion and actual resource demand across size strata. Freeze settings and a binary hash for the held-out run. The held-out freezer requires a completed development directory via `--calibration` and verifies availability before drawing 120 repositories. Plan for the archive space and network time. Use `--canary` first and review execution telemetry before removing that flag. Run `--arm expansion` and `--arm replay` after the baseline. One scan runs at a time in a controller and provider requests are serialized inside that scan. Use one controller per provider account during calibration.

Both `evaluate.py` and `coverage_diagnostic.py` resume an incomplete scan automatically, up to two more times (`--retries` in the diagnostic). Resuming reruns only the unfinished shards. This works around a harness bug: when a provider response stream breaks off before its final event, the query engine ends the turn as finished (`crates/lib/src/query/mod.rs`, stream-error handling) instead of retrying, so the shard keeps an empty or cut-off answer and no error. Each attempt lists such shards under `interrupted_shards`. A scan that is still interrupted after its retries is recorded as `infrastructure_unresolved`. The diagnostic saves each attempt in `<case>-<phase>.history.json` before it starts and keeps every attempt directory. A restarted controller counts an attempt that was stopped mid-run against the allowance, so a restart never grants extra attempts. A scan whose accepted plan selects no source reports `no_dispatch`; both runners treat it as a finished scan with no finding. Raw JSON preserves original and resumed attempts. For a standalone recovery, supply a new artifact directory along with `--completion --plan /path/to/previous/plan.json --resume-from /path/to/previous`, retaining the original stage and batching settings. A checkpoint is accepted only if the plan hash, scan configuration, and work assignments match.

The summarizer reports complete-case estimates and worst/best missing-result bounds. An interrupted empty scan never counts as a completed patched negative. Source-read coverage is based on numbered FileRead output, so it does not count source excerpts observed only in search results or prompt previews.

## Single-agent baseline

[`single_agent.py`](single_agent.py) runs one [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) per snapshot on a frozen sample. Scans have no budget; each records its cost so recall can be compared against spend afterwards. It reuses this runner's sample, snapshot extraction, availability checks, and the official scorer. It writes records in the same format, so `summarize.py` reads its work directory unchanged. Use a separate work directory from the MapReduce campaign. Records carry `"harness": "mini-swe-agent"`, and their `arm` is `baseline` so the summarizer treats them as that directory's primary arm.

Setup (tested with mini-swe-agent 2.4.6 at commit `04d809c`):

```sh
uv venv -p 3.11 .venv-mini && VIRTUAL_ENV=.venv-mini uv pip install -e /path/to/mini-swe-agent pyyaml
docker build -t vulnerability-localization-benchmark-sandbox /path/to/vloc
```

Run on the development sample. The provider API key comes from the host environment and never enters the container.

```sh
.venv-mini/bin/python evals/vloc/single_agent.py --benchmark /path/to/vloc \
  --work /path/to/single-agent-development \
  --sample /path/to/development/sample.json --archive-cache /path/to/development/archives \
  --provider codex --model gpt-6-luna --workers 3 --canary
.venv-mini/bin/python evals/vloc/summarize.py /path/to/single-agent-development
```

`--model` takes a litellm model name. With `--provider codex`, requests go through the ChatGPT subscription in `$CODEX_HOME/auth.json` instead of an API key, using the same Codex Responses endpoint and default reasoning setting as the MapReduce runs ([`codex_model.py`](codex_model.py)). The adapter reads the login on every request and never refreshes or rewrites it, so an expired login stops the scan. Cost is computed from reported tokens at litellm's API prices, although no API bill accrues. If litellm has no price for the model, pass a litellm registry file with `--model-registry`. Otherwise the runner refuses to start, because it can't record cost. `--ceiling` sets an optional per-scan dollar safety stop that the agent is not told about. The first run in a work directory records the model, limits, prompt config, runner hash, and sandbox image in `single-agent.json`. Later runs with different values are refused. `--workers` runs several scans concurrently, and `--pause-at-cost` stops scheduling new scans once the recorded spend crosses a threshold.

By default a scan ends at the agent's first submission. `--repeats` lets it keep working:

- `independent` starts fresh agents in fresh containers, up to `--max-repeats` (default 25). With `--ceiling`, it starts another only while the remaining ceiling covers the average cost of the earlier repeats. The final prediction is every file any repeat submitted, ranked by vote count. A patched scan is therefore clean only if every repeat reported no vulnerability.
- `sequential` continues the same conversation after each submission and asks the agent to keep investigating. It stops when the agent resubmits an unchanged list, at `--max-repeats`, or at the ceiling. The last submission stands.

Step and wall-clock limits apply to each repeat. Each record lists every repeat's submission and running cost under `attempts[].repeats`, so other aggregation rules and recall-versus-cost curves can be computed afterwards.

Sandbox: the snapshot is mounted read-only at `/workspace/repo`, the container root filesystem is read-only, `/tmp` is a writable tmpfs, and there is no network. Unlike the benchmark's own agent, there is no command allow-list and no 15-call limit. The agent is limited by a step limit (default 100) and a wall-clock limit (default 1800 s), plus the optional ceiling. The prompt is in [`mini_swe_agent.yaml`](mini_swe_agent.yaml).

Comparing against MapReduce:

- mini-swe-agent checks the ceiling before each model call, so a scan can exceed `--ceiling` by up to one call. Each attempt records `cost_usd` and token counts (prompt, completion, cached, and reasoning).
- The MapReduce runner uses subscription authentication and reports tokens without prices. For an equal-dollar comparison, price both harnesses' tokens with the same table.
- A scan that ends without a submission (ceiling, step, or time limit, or repeated format errors) is `model_or_harness_unresolved` and has no `scores`. It is never treated as a clean patched result. `official_scores` keeps the benchmark's own convention, which counts an unsubmitted scan as reporting no vulnerability.

## No-hint VLoc

VLoc gives the agent the target's CWE description. SWE-sweep gives no hint about the bug's type or location. `--hint none` on `evaluate.py`, `coverage_diagnostic.py` and `single_agent.py` runs VLoc in the SWE-sweep setting: the task names no weakness class, and the agent looks for any vulnerability. `--hint cwe` (the default) keeps the benchmark's own setting and the prompts used in every earlier run.

- MapReduce receives the generic task from `task_text` in [`evaluate.py`](evaluate.py) as its `--task-file`. The single agent uses [`mini_swe_agent_no_hint.yaml`](mini_swe_agent_no_hint.yaml), which drops the CWE wording from [`mini_swe_agent.yaml`](mini_swe_agent.yaml) and changes nothing else.
- Scoring is unchanged. Gold files are still the files of the one advisory's fix, so a real but unrelated vulnerability counts as a false positive, and a patched snapshot is clean only if the agent reports nothing at all. Expect lower precision and patched-snapshot scores than with the hint, and report the two settings separately.
- A work directory is tied to one setting. The runners record it in `hint.json` (MapReduce and the diagnostic) or `single-agent.json` (single agent), refuse to mix settings, and add `"hint"` to each record. Work directories from before this option count as `cwe`.

```sh
python3.11 evals/vloc/coverage_diagnostic.py plan --hint none --benchmark /path/to/vloc \
  --sample /path/to/development/sample.json --work /path/to/diagnostic-no-hint --archives /path/to/archives
.venv-mini/bin/python evals/vloc/single_agent.py --hint none --benchmark /path/to/vloc \
  --work /path/to/single-agent-no-hint --sample /path/to/development/sample.json \
  --provider codex --model gpt-6-luna --canary
```

[`analyze_single_agent.py`](analyze_single_agent.py) compares single-agent work directories. It reports scores and cost per setup, single-run hit rates per case, simulated pooling of independent runs, vulnerable-versus-patched naming rates, and whether runs opened the gold files they did not report.

## Coverage diagnostic

[`coverage_diagnostic.py`](coverage_diagnostic.py) measures where plain MapReduce loses gold files and how much better coverage could recover. It runs the planner alone (`plan`), replays the saved plans through Map and Reduce (`full`), and replays them again with selectors that assign exactly the gold files (`oracle`). `report` writes a per-gold-file ledger: selected, dispatched, share of lines read, flagged, and reported. `headroom` prints queue positions, cost per shard, and the findings that land on the fixed lines. `curve` charges each completed run's shards in dispatch order and reports, at each spend level, how many vulnerable cases have a finding at the fixed lines and how many patched runs flag a gold file. Runs go to completion; nothing caps the queue. The oracle uses benchmark labels, so it is an analysis ceiling, not a harness result. [Diagnostic results](results/2026-11-11-mapreduce-coverage-diagnostic/RESULTS.md).
