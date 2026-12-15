# MapReduce coverage diagnostic on the VLoc development canary

Date: 2026-11-11. Harness commit `458ca0c` (debug build). Ten canary cases from the frozen development sample, each with its vulnerable and patched snapshot. All model calls went through the ChatGPT subscription. Dollar figures use litellm API prices for the reported tokens.

The question: how much room does the plain Agentic MapReduce baseline leave for coverage-directed work, such as the proposed ledger and ledger-driven second pass?

## Stages

1. **Planner only** (gpt-6-luna, `--plan-only`, completion mode). Records which files the planner's selectors select and the resulting work queue.
2. **Plain MapReduce, full queue** (gpt-6-luna), replaying the stage 1 plans. Run only on the four small repositories, because the larger queues hold hundreds to thousands of shards.
3. **Oracle assignment**: the stage 1 plans with their selectors replaced by rules that assign exactly the benchmark's changed (gold) files, one candidate per function. Run with gpt-6-luna and with gpt-5.6-luna mappers. This is the ceiling that perfect coverage could reach.

Location scoring: a finding counts as located if its line range lies within 5 lines of a region the fix changed (a diff of the vulnerable and patched files). It counts as discriminating if it is located on the vulnerable snapshot and the patched snapshot has no finding at the fixed region.

## Results

### Selection and queue position (planner only, vulnerable snapshots)

| Repository | Queue (shards) | Gold selected | Queue position of selected gold |
| --- | ---: | ---: | --- |
| opencontainers/selinux | 5 | 1/3 | 0 |
| mmaitre314/picklescan | 3 | 1/1 | 0 |
| rust-random/rand | 74 | 0/1 | – |
| korzio/djv | 8 | 2/2 | 2 |
| sigstore/cosign | 177 | 1/1 | 120 |
| canonical/lxd | 455 | 5/6 | 367– |
| projectcalico/calico | 97 | 1/2 | 30 |
| moby/buildkit | 703 | 5/7 | 36– |
| xwiki/xwiki-platform | 2,444 | 4/4 | 737– |
| cilium/cilium | 88 | 1/23 | 22 |

- The selectors chose 21 of 50 present gold files. Outside cilium, 7 of the 8 missed files share a directory with a selected file. Several are platform variants that are probably supporting edits.
- The planner's output varies widely between runs: for cilium it selected 185 files (1 gold) on the vulnerable snapshot and 1,342 files (16 gold) on the patched one.
- The queue is processed in path order. The median shard costs $0.0011–0.0018 with gpt-6-luna mappers and $0.0073 with gpt-5.6-luna mappers.
- Test files make up as much as 52% of queued candidates, and VLoc does not score them.

### Recognition when the gold files are assigned (oracle)

| Mapper | Gold flagged (vulnerable) | Cases located | Cases located and discriminating | Gold flagged (patched) |
| --- | ---: | ---: | --- | ---: |
| gpt-6-luna | 3/50 | 2/10 | 1 (selinux) | 1 case |
| gpt-5.6-luna | 5/50 | 3/10 | 2 (calico, cosign) | 4 cases |

- **calico:** with gpt-5.6-luna, the vulnerable finding is the CVE itself (installer grants SUID to CNI binaries, lines 178–190). The patched finding is an unrelated directory-permission issue.
- **cosign:** the vulnerable findings are on the unbounded signature and attestation loops named in the advisory. The patched finding is in a different function.
- **djv:** both models flag the template interpolation on the vulnerable and the patched code at the same place, so neither discriminates.
- **selinux:** gpt-6-luna located it only when the whole file was assigned. The plain full-queue run read 44% of `selinux_linux.go` and reported nothing. gpt-5.6-luna did not locate it.
- The other six repositories produced no located finding with either model. lxd, cilium and xwiki ended incomplete under gpt-5.6-luna (missing candidate dispositions), with no findings.

### Plain MapReduce, full queue (gpt-6-luna)

djv's vulnerable snapshot gave a located finding, but the patched run was incomplete. selinux, picklescan and rand gave no findings, including selinux, where the oracle run with the same model located the vulnerability.

## Headroom

The two cases where a mapper can recognize the vulnerability and tell it from the fix (calico and cosign, with gpt-5.6-luna mappers) both sit beyond what a cheap plain scan reaches:

| Case | Gold queue position | Plain cost to reach it (gpt-5.6-luna mappers) |
| --- | ---: | ---: |
| calico | 30 | ≈ $0.23 |
| cosign | 120 | ≈ $0.88 |

At $0.10 per scan, plain MapReduce with gpt-5.6-luna mappers reaches neither and localizes 0 of 10 cases. A policy that dispatched those files first would localize both, so 2 of 10 is the measured room for coverage-directed work at that budget. With gpt-6-luna mappers, the measured room is 1 case (selinux), and it comes from reading the whole file rather than from queue position.

## Interpretation and limits

- Recognition caps the gain. Even with perfect coverage, mappers localize and discriminate in 1–2 of 10 cases. The size of any coverage contribution is bounded by the mapper model's recognition rate.
- Ten cases, one plan per snapshot, and one oracle run per model are too few to estimate rates. The headroom rests on two cases.
- Queue positions come from a single gpt-6-luna plan. The planner varies between runs, and the plain gpt-5.6-luna queue was not run.
- The oracle uses benchmark labels to choose files. It is an upper bound for analysis and must not be reported as a harness result.

## Suggested next steps

1. Run the oracle with gpt-5.6-luna on the rest of the development sample and the held-out draw. It costs about $0.05–0.15 per case at API prices. The aim is to find the recognizable cases at scale, because the headroom can only show up in those cases.
2. Run plain MapReduce with gpt-5.6-luna mappers at fixed per-scan budgets on the same cases, recording ledger states (selected, dispatched, read share, flagged).
3. Report the contribution on all cases and, separately, on the recognizable subset, so that coverage effects are not hidden by recognition failures.
4. Baseline hygiene that should not count toward the contribution: exclude test files from selection, and treat missing dispositions as retryable rather than as scan failures.

## Files and reproduction

- [`report.json`](report.json): per snapshot, the planner's selection and queue positions, plus a per-gold-file ledger (selected, dispatched, share of lines read, flagged by Map, reported) for each replay stage.
- [`plans/`](plans): the planner's saved plan for each snapshot (task text and selectors).
- [`findings/`](findings): Map findings for each replay stage, as file, line range, severity, confidence and title. Code evidence, transcripts and source snapshots are not checked in.

[`coverage_diagnostic.py`](../../coverage_diagnostic.py) produced these. Run it from `evals/vloc` with the same `--benchmark`, `--sample` (the development sample) and `--work` for every stage. Add `--archives` so it can extract snapshots:

```sh
python3.11 coverage_diagnostic.py plan --benchmark /path/to/vloc --sample results/2026-11-11-single-agent-canary/sample.json --work /path/to/diagnostic --archives /path/to/archives
python3.11 coverage_diagnostic.py full --benchmark /path/to/vloc --sample ... --work ... --only 2Bmd5pv4 OYsl0ZHJ ckNGeAGA 4KsrsSX6
python3.11 coverage_diagnostic.py oracle --benchmark /path/to/vloc --sample ... --work ...
python3.11 coverage_diagnostic.py oracle --benchmark /path/to/vloc --sample ... --work ... --model gpt-5.6-luna --suffix=-gpt-5.6-luna
python3.11 coverage_diagnostic.py report --benchmark /path/to/vloc --sample ... --work ...
python3.11 coverage_diagnostic.py headroom --benchmark /path/to/vloc --sample ... --work ...
```

Because planning is stochastic, a rerun produces new plans and queue positions.
