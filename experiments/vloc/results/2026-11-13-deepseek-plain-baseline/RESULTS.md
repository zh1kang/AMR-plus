# Plain MapReduce and single-agent baselines with DeepSeek V4.1 Flash

Date: 2026-11-13 to 14. Harness commit `6a0b283` (debug build), with the cost fix in this branch applied to the analysis. Model `deepseek-ai/DeepSeek-V4.1-Flash-1017` on Sail Research's OpenAI-compatible endpoint. Eight VLoc canary cases from the frozen development sample ([`sample.json`](../2026-11-11-single-agent-canary/sample.json)), each with its vulnerable and patched snapshot. Benchmark commit `fa50b67`. Dollar figures price reported tokens at $0.07 input, $0.005 cached input and $0.22 output per million tokens.

This is the plain baseline that the coverage ledger has to beat. The planner chooses the files and the whole queue runs with no budget.

**Status (2026-11-16): all 15 MapReduce full-queue scans finished,** and every queued shard completed. The four large queues (cilium patched, calico patched, lxd vulnerable and patched) finished on 2026-11-16 after resuming. Four scans end `incomplete` only because the reducer never produced an answer (see *Incomplete runs and why*). The single-agent baseline finished (40 scans).

## Setup

- Planner: `coverage_diagnostic.py plan --workers 8`. Map and Reduce: `coverage_diagnostic.py full --workers 16`, `--output-tokens 16384`, default retries (2 resumes).
- Map concurrency was 12 as instructed until 22:44 UTC, 48 from 22:44 to 23:10, 12 again until 00:59, then 3. It made no difference to throughput (see *Provider requests are serialized*). The lower setting checkpoints shards sooner, which protects work against restarts.
- No 429 or other rate-limit response occurred at any setting.
- Cost fix: the harness records shard `input` net of cache reads (`crates/lib/src/llm/openai.rs`), but `coverage_diagnostic.py` priced `input − cached_input` at the input rate, which undercounts (here it went negative). This branch bills the two separately. Dollar figures from earlier diagnostic runs computed the old way are likely understated.
- Archives: GitHub's archive endpoint was unavailable from the session, so each snapshot was built from a `git fetch` of the manifest commit plus `git archive`. Every snapshot was verified against the manifest's `*_content_md5` with the benchmark's own `content_hash_from_bytes`. All 20 snapshots for the 10 canary cases matched.
- Restarts: the controller was stopped seven times. Two were mine, at 22:44 and 23:10, to change concurrency. Five were session or container restarts (23:34 and 00:59 on Nov 13–14, 02:03 on Nov 14, and about 04:37 and 05:40 on Nov 16). The cloud container is reclaimed a few minutes after the session goes idle, which stops any detached run, so these scans progress only while a session turn is active. Interrupted scans resumed from their saved shards. Shards in flight at a stop were lost and rerun, and their spend is not in any record, so the dollar figures below slightly understate spend on the four queues that were interrupted. Eleven of the 15 scans completed within the first controller run, so their wall times are uninterrupted. The four large queues finished after seven resumes.

## Per case and phase

"Finding at the fix" means a Map finding within 5 lines of a region the fix changed. On the vulnerable snapshot, "yes" is a located finding. On the patched snapshot, "flagged" means the fixed region is still reported (not quiet). Queue positions are 0-based in dispatch order. Cost is planner + Map + Reduce.

| Case | Repository | Phase | Plan | Queue | Gold selected (queue positions) | Map status | Shards complete / queued | Shard runs (incomplete) | Gold flagged | Finding at the fix | Cost | Wall |
| --- | --- | --- | --- | ---: | --- | --- | ---: | ---: | --- | --- | ---: | ---: |
| `2Bmd5pv4` | opencontainers/selinux | vulnerable | ok | 7 | 3/3 (0, 0, 5) | complete (3 attempts) | 7/7 | 7 (0) | `go-selinux/selinux_linux.go` | yes | $0.039 | 22 min |
| `2Bmd5pv4` | opencontainers/selinux | patched | ok | 29 | 3/3 (4, 6, 19) | incomplete (3 attempts) | 29/29 | 31 (2) | `go-selinux/selinux_linux.go` | **flagged** | $0.162 | 96 min |
| `OYsl0ZHJ` | mmaitre314/picklescan | vulnerable | ok | 17 | 1/1 (2) | incomplete (3 attempts) | 17/17 | 17 (0) | `src/picklescan/scanner.py` | yes | $0.067 | 46 min |
| `OYsl0ZHJ` | mmaitre314/picklescan | patched | ok | 22 | 1/1 (2) | complete (2 attempts) | 22/22 | 24 (2) | `src/picklescan/scanner.py` | **flagged** | $0.100 | 66 min |
| `ckNGeAGA` | rust-random/rand | vulnerable | ok | 50 | 0/1 (–) | complete (2 attempts) | 50/50 | 51 (1) | none | no | $0.137 | 64 min |
| `ckNGeAGA` | rust-random/rand | patched | ok | 29 | 0/1 (–) | complete (1 attempt) | 29/29 | 29 (0) | none | quiet | $0.056 | 22 min |
| `4KsrsSX6` | korzio/djv | vulnerable | ok | 10 | 2/2 (0, 3) | complete (2 attempts) | 10/10 | 11 (1) | `lib/djv.js`, `lib/utils/template.js` | yes | $0.101 | 56 min |
| `4KsrsSX6` | korzio/djv | patched | ok | 18 | 2/2 (0, 5) | complete (3 attempts) | 18/18 | 18 (0) | `lib/djv.js`, `lib/utils/template.js` | **flagged** | $0.155 | 88 min |
| `roPKCrYk` | sigstore/cosign | vulnerable | ok | 13 | 1/1 (2) | complete (1 attempt) | 13/13 | 13 (0) | none | no | $0.049 | 22 min |
| `roPKCrYk` | sigstore/cosign | patched | ok | 63 | 1/1 (24) | complete (2 attempts) | 63/63 | 64 (1) | none | quiet | $0.169 | 88 min |
| `U2diYkzg` | canonical/lxd | vulnerable | ok | 37 | 1/6 (23) | complete (3 attempts, resumed across restarts) | 37/37 | 49 (12) | none | no | $0.780 | spanned restarts |
| `U2diYkzg` | canonical/lxd | patched | ok | 80 | 1/6 (54) | incomplete (3 attempts, resumed across restarts) | 80/80 | 89 (9) | none | quiet | $1.355 | spanned restarts |
| `F9JudfVi` | projectcalico/calico | vulnerable | failed twice (`max_turns`) | – | – | not run (no plan) | – | – | – | – | $0.030 | – |
| `F9JudfVi` | projectcalico/calico | patched | ok | 91 | 1/3 (13) | incomplete (3 attempts, resumed across restarts) | 91/91 | 101 (10) | `cni-plugin/pkg/install/install.go` | quiet | $0.488 | spanned restarts |
| `EfavGTgh` | cilium/cilium | vulnerable | ok | 34 | 2/23 (12, 31) | complete (1 attempt) | 34/34 | 34 (0) | none | no | $0.158 | 69 min |
| `EfavGTgh` | cilium/cilium | patched | ok on rerun | 118 | 3/24 (5, 13, 42) | complete (1 attempt, resumed across restarts) | 118/118 | 127 (9) | none | quiet | $0.456 | spanned restarts |

- **Located on vulnerable code: 3 of 7 planned cases** (selinux, picklescan, djv). All three are small repositories whose gold files sit in the first six queue positions.
- **Located and quiet at the fix: 0.** In all three located cases, the patched run reports the same fixed region, so plain MapReduce does not tell the vulnerable code from the fix. cosign, rand, cilium and calico are quiet at the fix on the patched code, but none of them was located on the vulnerable code (calico vulnerable has no plan).
- cosign: the planner selected the gold file at position 2, and the shard covering it completed, but no finding landed on it. Under gpt-6-luna the same file sat at position 120 ([2026-11-11 diagnostic](../2026-11-11-mapreduce-coverage-diagnostic/RESULTS.md)).
- rand: the selectors missed the single gold file on both snapshots, so no shard covered it.
- lxd and cilium: the selectors chose 1 of 6 and 2–3 of 23–24 gold files. Both snapshots of each ran their full queues, gold shards included, with no finding on a gold file.
- calico vulnerable has no plan: the planner hit `max_turns` on the first run and on the one allowed rerun (`plan-failed-1` locally).
- The planner took a median 90 s and $0.006 per snapshot ($0.16 for all 16 runs, including the failures and the rerun).

[`headroom.txt`](headroom.txt) and [`curve.txt`](curve.txt) are the diagnostic's own outputs for the finished scans. On the curve, every located case is reached by $0.05 of Map spend, and spending more locates nothing new.

## Incomplete runs and why

Shard runs: **665 unique runs, 618 complete, 47 incomplete (7.1%)**. A run counts once even when a resumed attempt copies its record. Three lxd runs ended with the error `worker error: max_turns` after about 80 tool calls and two continuations. The other 44 ended with an empty answer and no recorded error, the signature of the query-engine bug described in [`README.md`](../../README.md). The two causes cannot be told apart from the record alone, so I used token counts and timing:

- **Below the output cap (33 runs):** the run's total output was under 16,384 tokens, so no single reply can have hit the cap. These are dropped streams.
- **Total output above the cap (11 runs):** each spans several replies, so a `length` stop on the last reply cannot be confirmed or ruled out.
- **Timing ([`incomplete-shard-runs.txt`](incomplete-shard-runs.txt)):**
  - 19 runs ended at the five moments the session or container was reclaimed, or just before (4 or fewer each).
  - 7 runs in different scans ended within 2 seconds of each other at 21:41:17. No restart happened then, so this looks like a connection-wide reset. Two more ended together at 23:16.
  - The remaining 16 empty endings are isolated.
- **No zero-token shard run** occurred.

Reducer runs: **88 runs, 55 complete.**

- **18 `length` stops:** exactly 16,384 output tokens with an empty answer, in lxd patched ×5, selinux patched ×3, lxd vulnerable ×3, picklescan vulnerable ×2, djv patched ×2, calico patched ×2 and djv vulnerable ×1. The reducer's hidden reasoning used the whole per-reply cap.
- **15 zero-token failures:** 0 input and 0 output tokens, mostly 2–3 s each, usually on the resume right after a `length` stop.
- These explain the four finished-but-incomplete scans (selinux patched, picklescan vulnerable, calico patched and lxd patched): every shard completed, and the reducer never produced an answer within the retries. Their Map findings are still scored above.

197 shard runs used at least one continuation (`max_turns` reached and the conversation continued). Map turns are 16.

## Calico rerun with larger budgets

The baseline's only planner failure was calico's vulnerable snapshot, and the single agent hit its step or time limit on all 4 calico scans. Both were rerun with larger budgets for calico only. This is a sensitivity check, not part of the uniform baseline: the other cases kept the original limits, so the baseline counts above are unchanged. Data is in [`calico-rerun/`](calico-rerun).

| Setting | Baseline | Rerun |
| --- | --- | --- |
| Planner turns per attempt | 12 | 30 (the CLI maximum) |
| Single-agent step limit | 100 | 300 |
| Single-agent wall time | 30 min | 90 min |

Everything else matched the baseline: the same binary, model and settings, Map concurrency 12, and requests one at a time.

**MapReduce, calico vulnerable**

- **Plan:** the planner's first attempt produced a plan after 59 tool calls, but the harness rejected it because a selector named `yaml` as a language. The second attempt succeeded after 34 more calls (16 minutes, $0.020). The queue had 60 shards.
- **Selection:** the plan assigned `cni-plugin/pkg/install/install.go` (queue position 17) but not `cni-plugin/cmd/calico/calico.go`. The third gold file is absent from this snapshot. A mapper read `calico.go` in full on its own without flagging it.
- **Run:** all 60 shards completed (62 shard runs, 2 incomplete), and the reducer completed on the third attempt. Map cost $0.344 and Reduce $0.009. Wall time was about 7 hours with one restart, because requests were sent one at a time.
- **Result: located.** A finding fell on the fixed lines of `cni-plugin/pkg/install/install.go`, and the file is in the final report. File F1 is 0.08 (1 of 3 gold files among 23 predicted).
- **Telling it from the fix.** Calico's patched run in the baseline did not flag the fixed region. Its baseline reducer ended incomplete, but the reducer completed in the 32,768-token rerun. So calico becomes the one case where plain MapReduce both located the vulnerability and stayed quiet at the fix, though only with the larger planner budget.

**Single agent, calico**

| Scan | Steps | Time | Result |
| --- | ---: | ---: | --- |
| vulnerable, run 1 | 66 | 22 min | named `cni-plugin/pkg/install/install.go`; file F1 0.50 |
| vulnerable, run 2 | 117 | 41 min | named the same file; file F1 0.50 |
| patched, run 1 | 102 | 45 min | false positive (7 files) |
| patched, run 2 | 215 | 77 min | false positive (5 files) |

- With more room, every run submitted, and both vulnerable runs found the main gold file with no false positives.
- Three of the four runs needed more than the baseline's 100 steps. Run 1 finished in 66 steps, although both baseline vulnerable runs had used all 100, so the step count needed varies a lot between runs.
- Both patched runs reported unrelated files, so the single agent doesn't distinguish the fix either.
- Cost $0.475 for the 4 scans, against $0.311 in the baseline.

**Takeaway:** on calico, both approaches recover the vulnerability once given enough budget. Both baseline failures came from the fixed budgets, not from an inability to find this bug. MapReduce's plan still missed one of the two present gold files.

## Reducer rerun at 32,768 output tokens

The four large queues were rerun through Reduce only, with the per-reply output cap doubled from 16,384 to 32,768 tokens.

**How the rerun was set up**

- **Local patched build:** the CLI rejects `--scan-output-tokens` above 16,384 (`crates/cli/src/security_scan.rs`). The rerun therefore used a local build with that range raised to 65,536. The change is not committed on this branch.
- **Config override:** each request's `max_tokens` also comes from the config's `api.max_output_tokens`, which defaults to 16,384. The rerun set it to 32,768 in a config file used only for these runs, through `XDG_CONFIG_HOME`.
- **Fresh reducer, same Map work:** each scan resumed from a copy of its finished artifacts with the reducer records removed. Every Map shard was reused unchanged, and every reducer group ran fresh. Incomplete reruns got up to 2 resumes, as in the original protocol.
- **Data:** [`reducer-32k.json`](reducer-32k.json) has every reducer run, the predictions and the scores.

| Scan | Reducer at 16,384 | Reducer at 32,768 | Reducer runs (failed) | Longest completed reply | Reducer cost |
| --- | --- | --- | ---: | ---: | ---: |
| cilium patched | complete | complete (1 resume) | 5 (1) | 14,195 | $0.009 |
| calico patched | **incomplete** | **complete** (1 resume) | 11 (2) | 15,711 | $0.021 |
| lxd vulnerable | complete | complete (2 resumes) | 11 (2) | 11,917 | $0.014 |
| lxd patched | **incomplete** | **incomplete** (2 resumes) | 15 (4) | **21,123** | $0.021 |

- **No `length` stops at 32,768.** At 16,384, these four scans had 10 reducer `length` stops (calico patched 2, lxd vulnerable 3, lxd patched 5). At 32,768 there were none.
- **One reply needed the extra room.** An lxd patched group completed with 21,123 output tokens, which the old cap could not have allowed. Every other completed group stayed under 16,384.
- **calico patched now completes.** lxd patched is still incomplete.
- **All 9 failures were zero-token.** Each recorded 0 input and 0 output tokens, in two kinds:
  - 4 ended after exactly 300 s. The OpenAI-compatible client has a 300-second whole-request timeout (`crates/lib/src/llm/openai.rs`). At about 67 tokens/s, a reply longer than about 20,000 tokens cannot finish in time, so a higher cap trades `length` stops for timeouts. lxd patched's last group timed out on all three tries.
  - 5 ended within 5–7 s. This is the same fast zero-token failure seen at 16,384.
- **Scores barely move.** The reducer changes only which findings are reported, not what Map found, so the localization results above are unchanged. Patched false-positive file counts fell slightly: cilium 11 → 9, calico 42 → 39, lxd 23 → 22. All three remain false positives. lxd vulnerable stays at file F1 0.

### Why reducers fail fast with zero tokens

I logged raw Sail responses through a local pass-through proxy (status, headers, timing and response body; no request headers) during a reducer rerun at 16,384, then reproduced the failure with direct requests.

- **What Sail sends:** every fast failure was an HTTP 200 stream that ended normally. The model's hidden reasoning decides to read source ("Use tools.", "Let's list/read."). Sail then sends `{"error": {"message": "chat completion failed", "type": "upstream_error"}}` and `[DONE]`.
- **Why the model reaches for tools:** the reducer has no tools. For audited workers it gets an empty tool registry (`crates/lib/src/amr/agent.rs`), but it gets the same system prompt as the mappers: "Use the provided read-only tools as needed." Its task is to decide which findings "have supported source evidence". The model sometimes tries to call a tool that doesn't exist, and Sail's upstream fails.
- **Why the record shows no error:** the stream parser skips any event without `choices[0].delta`, so the error event is dropped (`crates/lib/src/llm/openai.rs`). `[DONE]` arrived before any usage chunk, so the turn ends as a normal, empty, zero-token answer.
- **Reproduction:** the same kind of reducer request, sent directly with that system prompt and no tools, failed with `upstream_error` in 6 of 36 tries. With a system prompt saying the agent has no tools, it failed in 0 of 36. With a file-read tool defined, the model called it in 12 of 12 tries. The 17% failure rate matches the reducers' zero-token rate (15 of 88 runs).
- **The 300 s failures are different:** the proxy saw Sail still streaming when the agent's 300-second request timeout closed the connection, at the 16,384 cap as well as at 32,768.

Possible fixes, none applied here: give the reducer a system prompt that says it has no tools, or give it the read tools. Separately, the parser should surface `error` events.

## Cost and time

- **Per shard run:**
  - median $0.0037, mean $0.0060
  - median 18 tool calls and 7,700 output tokens
  - wall time median 13 min, p90 40 min (inflated by queueing, see the next section)
- **Per scan** (planner + Map + Reduce): median $0.15, maximum $1.36 (lxd patched, including shards rerun after restarts), $4.27 for all 15 scans.
- **Wall time per finished scan:** median 64 min, maximum 96 min, over the 11 scans that finished without a restart.
- **lxd shards are heavy:** 25–52 tool calls and 20,000–43,000 output tokens each, usually with a continuation.

### Provider requests are serialized

In completion mode every provider request inside a scan goes through a one-slot semaphore (`crates/lib/src/amr/budget.rs`, `request_slot = Semaphore::new(1)`). The slot is skipped only when a scan deadline is set, and `--completion` forces the deadline to 0 (`crates/cli/src/security_scan.rs`). `--max-concurrency` therefore overlaps only tool execution: a scan never has more than one model request in flight.

`budget.json` for cosign vulnerable shows 1,340 s in provider calls and 6,659 s queued across 126 requests. Raising map concurrency to 48 gave no speedup.

Measured throughput is about 6 shards per hour per scan for the large repositories. The four large queues needed many hours of active running; the final controller run of lxd patched alone took 7.1 hours. This, not Sail's rate limits, sets the wall time. The fix belongs in the harness (out of scope here).

## Single agent (mini-swe-agent, same model)

`single_agent.py --provider litellm --canary --workers 4`, 100-step and 1,800 s limits, no cost ceiling, two repetitions per snapshot, `max_tokens` 16384. Settings are in [`single-agent/settings.json`](single-agent/settings.json) and per-scan records in [`single-agent/records/`](single-agent/records).

The runner refused a restart after this branch's first commit changed the repository head (its provenance check). The last scans therefore ran from a worktree at `6a0b283`, with identical settings and runner. Four scans in flight when the first controller hit a 2-hour tool limit, and three at the 23:34 session restart, were rerun from scratch; their spend is not recorded.

| Case | Repository | Vulnerable: submitted, gold named, file F1 | Patched: submitted, clean | Step/time-limit exits | Cost (4 scans) |
| --- | --- | --- | --- | ---: | ---: |
| `2Bmd5pv4` | opencontainers/selinux | 2/2, 2/2, 0.33, 0.29 | 2/2, 0/2 | 0/4 | $0.061 |
| `OYsl0ZHJ` | mmaitre314/picklescan | 2/2, 2/2, 1.00, 1.00 | 2/2, 1/2 | 0/4 | $0.120 |
| `ckNGeAGA` | rust-random/rand | 2/2, 1/2, 1.00, 0.00 | 1/2, 1/2 | 1/4 | $0.315 |
| `4KsrsSX6` | korzio/djv | 2/2, 1/2, 0.33, 0.00 | 2/2, 2/2 | 0/4 | $0.064 |
| `roPKCrYk` | sigstore/cosign | 0/2, 0/2, –, – | 0/2, 0/2 | 4/4 | $0.270 |
| `U2diYkzg` | canonical/lxd | 0/2, 0/2, –, – | 1/2, 0/2 | 3/4 | $0.276 |
| `F9JudfVi` | projectcalico/calico | 0/2, 0/2, –, – | 0/2, 0/2 | 4/4 | $0.311 |
| `EfavGTgh` | cilium/cilium | 0/2, 0/2, –, – | 0/2, 0/2 | 4/4 | $0.286 |
| *extra:* `eHqigvhL` | moby/buildkit | 0/2, 0/2, –, – | 0/2, 0/2 | 4/4 | $0.247 |
| *extra:* `2xliDaZg` | xwiki/xwiki-platform | 1/2, 0/2, 0.00, – | 1/2, 0/2 | 2/4 | $0.269 |

**The 8 cases (32 scans):**
- Vulnerable scans named a gold file in 6 of 16.
- Mean file F1 is 0.247 by the benchmark's convention (an unsubmitted scan counts as reporting nothing) and 0.494 over the 8 submitted scans.
- Patched scans were clean in 4 of 16 (12 of 16 by the official convention, which counts unsubmitted scans as clean).
- 14 scans hit the 100-step limit and 2 the time limit. These are valid misses, recorded as `model_or_harness_unresolved`.
- Cost $1.70 in total, median $0.058 per scan. Wall time median 15 min.

**The 2 extra cases (8 scans):** no gold file named, F1 0, no clean patched scan, and 6 step-limit exits. Cost $0.52.

## Single agent versus MapReduce

On the vulnerable snapshots, by case. "Gold read" counts gold files that any single-agent command read (`cat`, `sed`, `grep` and similar on the file's path). "Assigned" means the plan put the file in a Map shard. MapReduce has one run per snapshot; the single agent has two.

| Repository | Single agent: gold read (run 1, run 2) | Single agent: named a gold file | MapReduce: gold assigned | MapReduce: outcome |
| --- | --- | --- | --- | --- |
| opencontainers/selinux | 2/3, 3/3 | 2 of 2 runs | 3/3 | located |
| mmaitre314/picklescan | 1/1, 1/1 | 2 of 2 runs | 1/1 | located |
| korzio/djv | 2/2, 2/2 | 1 of 2 runs | 2/2 | located |
| rust-random/rand | 1/1, 1/1 | 1 of 2 runs | **0/1** | not located; the gold file was never assigned |
| sigstore/cosign | 1/1, 1/1 | 0 (step limit both runs) | 1/1 | not located; the gold file was assigned and read in full |
| canonical/lxd | 0/6, 0/6 | 0 (step limit both runs) | **1/6** | not located; the one assigned gold file was 4% read |
| projectcalico/calico | 2/2, 2/2 | 0 (step limit both runs) | no plan | the planner failed twice |
| cilium/cilium | 4/23, 4/23 | 0 (step limit both runs) | **2/23** | not located; the two assigned files were 14% and 2.5% read |

- **Localization:** the single agent named a gold file on 4 cases (selinux, picklescan, djv, rand) and MapReduce located 3 (the same, minus rand).
- **Telling the vulnerable code from the fix:** MapReduce flagged the fixed region on all three patched runs it located. The single agent was clean on 3 of the 6 patched scans of those cases, and on 1 of 2 for rand.
- **Cost:** a finished MapReduce scan cost a median $0.10 and took 64 min, against $0.058 and 15 min for a single-agent scan. The time gap comes mostly from the serialized provider queue.
- **The single agent has its own coverage limit:** 16 of 32 scans hit the step or time limit, and on lxd it never read a gold file.

## Where correctly run MapReduce still falls short

"Correctly run" here means completion mode, no budget, the whole queue dispatched and every shard completed. All 15 scans meet that standard. Four of them ended `incomplete` only because the reducer failed, which does not change what Map covered. These measurements bear on whether plain MapReduce covers the whole repository.

### 1. The plan bounds coverage, and the bound shrinks with repository size

Map only sees what the planner's selectors assign. The table counts non-test source files: common language extensions, excluding `vendor/`, `dist/`, `third_party/`, `node_modules/`, `docs/` and minified files. "Lines in assigned files" is fixed by the plan whether or not the run finished. "Lines read" is the union of numbered `FileRead` lines over all shards of a completed run. It includes files that mappers opened on their own, so it can exceed the assigned share.

| Repository | Source files | Files assigned (vulnerable / patched) | Lines in assigned files | Lines read by the completed run | Gold assigned |
| --- | ---: | --- | --- | --- | --- |
| mmaitre314/picklescan | 6 | 4 / 4 | 99% / 99% | 100% / 100% | 1/1 / 1/1 |
| opencontainers/selinux | 10 | 8 / 8 | 97% / 98% | 93% / 97% | 3/3 / 3/3 |
| korzio/djv | 30 | 20 / 26 | 75% / 96% | 94% / 98% | 2/2 / 2/2 |
| rust-random/rand | 70 | 38 / 28 | 70% / 52% | 55% / 32% | **0/1 / 0/1** |
| sigstore/cosign | 189 | 35 / 72 | 36% / 61% | 26% / 59% | 1/1 / 1/1 |
| canonical/lxd | 735 | 38 / 80 | 14% / 29% | 12.5% / 20.1% | **1/6 / 1/6** |
| projectcalico/calico | 1,161 | no plan / 66 | – / 20% | – / 5.0% | – / **1/3** |
| cilium/cilium | 2,162 | 44 / 75 | 6% / 8% | 3.6% / 3.9% | **2/23 / 3/24** |

- In repositories up to 30 source files, the completed runs read 93–100% of source lines.
- Beyond that, coverage falls with size: about half of rand, a quarter to three-fifths of cosign, 13–20% of lxd, 5% of calico (patched) and under 4% of cilium on both snapshots.
- No budget cut these runs short. Every queued shard ran to completion.
- Across the vulnerable plans, 27 of 37 gold files were never assigned to any shard.

### 2. A gold file outside the plan is missed even when the run completes

rand is the direct case. The vulnerable run completed all 50 shards, but the selectors never assigned `rand_core/src/le.rs`. A mapper on another shard happened to read the whole file and did not flag it. The single agent read the file in both runs and named it as vulnerable in one.

lxd (5 of 6 gold files unassigned), calico patched (2 of 3) and cilium (21 of 23) show the same pattern at a larger scale. In calico's completed patched run, the two unassigned gold files (`cni-plugin/cmd/calico/calico.go`, `cni-plugin/cmd/install/install.go`) were never read. In both completed lxd runs, four of the five unassigned gold files under `lxd/storage/` were never read, and the fifth (`lxd/storage/backend_lxd.go`) was 5–7% read.

### 3. Assignment does not guarantee reading

In cilium's completed vulnerable run, the two assigned gold files were read 14% (`pkg/defaults/defaults.go`) and 2.5% (`pkg/option/config.go`). In the completed patched run, the three assigned gold files were read 10%, 6% and 28%. In both completed lxd runs, the one assigned gold file (`lxd/patches.go`) was read about 4%. A shard is assigned a few selector matches inside a file, and mappers read around them, not the whole file.

### 4. Coverage is unstable between runs

The vulnerable and patched snapshots differ only by the fix, yet their plans assign different file sets:

- cosign: 35 vs 72 files
- rand: 38 vs 28
- lxd: 38 vs 80
- djv: 20 vs 26

The 2026-11-11 gpt-6-luna planner selected 185 vs 1,342 cilium files across the two snapshots. Which parts of a repository get covered is partly planner variance.

### 5. The planner can fail outright

calico's vulnerable plan hit `max_turns` on both runs, so that scan covered nothing.

### Shortcomings that are not coverage

These failures would not be fixed by covering more of the repository:

- **cosign (recognition):** the gold file was assigned and read in full on both snapshots, and no finding landed on it.
- **selinux, picklescan, djv (discrimination):** the vulnerable code was located, but the patched runs flagged the same region, so MapReduce did not tell the vulnerable code from the fix.

### What this supports, and its limits

- **Supported:** plain MapReduce, run to completion with no budget, does not cover the whole repository once it grows beyond a few dozen source files. Gold files outside the plan are missed, and in rand the single agent found a file MapReduce never assigned. This is the gap a coverage ledger and a ledger-driven second pass over unassigned or unread code would target.
- **Not yet shown:** whether a second pass would recover these cases. That also needs the mapper to recognize the vulnerability once the file is assigned. cosign shows it sometimes does not. Running the diagnostic's `oracle` stage, which assigns exactly the gold files, with DeepSeek on rand, lxd, calico and cilium would measure that ceiling.
- **Sample size:** 8 cases with one MapReduce run per snapshot.

## What is checked in

- `report.json`: the diagnostic's per-gold-file ledger for the plans and finished scans.
- `scans.json`: per-scan completion, outcome classes, cost and timing.
- `plans/`: saved plans.
- `findings/full/`: compact Map findings for finished scans (ID, file, lines, severity, confidence, CWE, title, shard).
- `headroom.txt`, `curve.txt`, `incomplete-shard-runs.txt`.
- `reducer-32k.json` (the reducer rerun at a 32,768-token cap).
- `coverage.json` (lines read by each finished run), `plan-coverage.json` (what each plan assigns) and `single-agent-gold-reads.json` (gold files each single-agent run read).
- `single-agent/`: settings, records and the per-scan table.

Transcripts, source snapshots and archives stay outside the repository.
