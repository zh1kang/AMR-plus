# Single-agent baseline on the VLoc development canary

Date: 2026-11-11. One [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) 2.4.6 agent per snapshot, run by [`single_agent.py`](../../single_agent.py) with the prompt in [`mini_swe_agent.yaml`](../../mini_swe_agent.yaml). The models were gpt-6-luna and gpt-5.6-luna, reached through the ChatGPT subscription ([`codex_model.py`](../../codex_model.py)) with the provider's default reasoning setting. That is the same endpoint and setting the MapReduce runs used.

The canary is 10 cases (two per size stratum) from the [frozen development sample](sample.json), each with its vulnerable and patched snapshot and two repetitions. That gives 40 scans per setup. Each scan had a $0.10 budget, priced from reported tokens at litellm's API rates ($0.10 / $0.50 per million input/output tokens for gpt-6-luna; $0.20 / $1.20 for gpt-5.6-luna). No API bill accrued. The repository was mounted read-only in a container without network access.

## Results

| Setup | Vulnerable F1 (size-weighted, 95% CI) | Vulnerable runs hitting gold | Patched clean | Pairs localized and clean | Mean cost per scan |
| --- | --- | ---: | ---: | ---: | ---: |
| gpt-6-luna, single submission | 0.000 (0.000–0.000) | 0/20 | 11/20 | 0.00 | $0.005 |
| gpt-6-luna, sequential repeats | 0.048 (0.000–0.096) | 2/20 | 13/20 | 0.04 | $0.012 |
| gpt-5.6-luna, single submission | 0.113 (0.000–0.225) | 3/20 | 10/20 | 0.04 | $0.029 |
| gpt-5.6-luna, sequential repeats | 0.080 (0.000–0.161) | 3/20 | 7/20 | 0.04 | $0.036 |

All 160 scans completed with a submission. The per-setup directories hold the run settings, the `summarize.py` output and the per-scan records (predictions, scores, per-repeat submissions, token usage and cost). [`analysis.txt`](analysis.txt) is the output of [`analyze_single_agent.py`](../../analyze_single_agent.py), and the findings below come from it.

## Findings

- **The budget did not bind.** The models stop on their own: gpt-6-luna used about 5% of its $0.10, and gpt-5.6-luna about 30%. Sequential repeats (continuing the conversation after each submission) mostly resubmitted the same answer after one or two rounds. In a live check, independent repeats spent the whole budget (22 fresh runs on one scan). The full independent campaign was stopped before it produced records.
- **The models do not discriminate vulnerable from fixed code.** Submissions name a fixed (gold) file at about the same rate on both snapshots: gpt-6-luna 5/66 vulnerable versus 6/67 patched (one-sided Fisher p = 0.73); gpt-5.6-luna 9/64 versus 5/62 (p = 0.22).
- **Results cluster by repository.** Every hit comes from korzio/djv, opencontainers/selinux or projectcalico/calico. Patched-snapshot verdicts are mostly fixed per repository: rust-random/rand and mmaitre314/picklescan are always clean, while sigstore/cosign is never clean (`pkg/blob/load.go` is always flagged). With 10 cases, the setups cannot be told apart.
- **Pooling independent runs trades clean verdicts for hits.** Simulated from the existing runs for gpt-5.6-luna: the union of 4 runs hits 30% (single run 12%) but is clean on patched code only 20% of the time (single run 45%). A majority vote over 3 runs hits 10% and is clean 60% of the time.
- **Runs reach the gold files and do not report them.** In vulnerable scans, a gold path appeared in the agent's output in 26/40 (gpt-6-luna) and 33/40 (gpt-5.6-luna) runs, and the agent opened a gold file in 14 and 18 runs. In 12 of each, it opened a gold file and did not report it. The miss is mostly in recognition, not in reaching the code.

## Limits

- Ten cases are a sanity check, not an estimate.
- The single-submission runs used an earlier revision of `single_agent.py` (runner hash `7d01a2b…` in `settings.json`), which did not support repeats. The sequential runs used the checked-in revision.
- Gold files are the benchmark's changed files and can include supporting edits. "Opened a gold file" is approximate: it detects file-reading commands and paths in the transcript.
- Transcripts are not checked in. Rerunning `analyze_single_agent.py` on the original work directories reproduces `analysis.txt`.

## Reproduce

```sh
python3.11 evals/vloc/single_agent.py --benchmark /path/to/vloc --work /path/to/work \
  --sample evals/vloc/results/2026-11-11-single-agent-canary/sample.json --archive-cache /path/to/archives \
  --canary --provider codex --model gpt-6-luna --cost-limit 0.10 --workers 3 [--repeats sequential]
python3.11 evals/vloc/analyze_single_agent.py --benchmark /path/to/vloc "gpt-6-luna single=/path/to/work" ...
```
