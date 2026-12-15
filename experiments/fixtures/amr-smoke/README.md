# Luna smoke fixture and results

The vulnerable fixture contains one unsafe query in each of `accounts.py` and
`orders.py`. The paired fixture replaces both constructions with parameters.
Each fixture also contains safe queries and an unrelated utility module.

The final runs used `gpt-6-luna` through Avala's Codex subscription adapter.
The selected-file hashes were unchanged in both runs.

| Run | Status | Map shards | Reduce | Predicted files | Provider requests | Reported tokens |
| --- | --- | ---: | --- | --- | ---: | ---: |
| [Vulnerable](results/vulnerable/report.json) | Complete | 2 | Complete | `accounts.py`, `orders.py` | 11 | 12,718 |
| [Patched](results/patched/report.json) | Complete | 2 | Skipped | None | 10 | 11,133 |
| [Saved-plan replay](results/replay/report.json) | Planned | 2 | Skipped | Not evaluated | 0 | 0 |

The first diagnostic run exhausted its 12-request allowance and retained a
finding while reporting incomplete coverage. A second run returned selector
regexes that exceeded the compiler's size limit, and planning failed after one
repair attempt. The final prompt asks for simpler entry-point selectors. The
four live runs used 53,501 provider-reported tokens across 44 requests.
The subscription adapter did not provide a dollar cost.

Each results directory contains the validated plan, file inventory, shard
assignments, stage statuses, budget, and report. The replay's saved plan and
shard JSON are byte-identical to the vulnerable run. Stage summaries include
model usage and tool names. The raw model transcript is excluded from the
checkout.

## Reproduce

Build the binary from the checkout with `cargo build --locked -p agent-code`.
Use an existing Codex sign-in and run these commands from the checkout root.

```bash
amr_smoke_dir="$(mktemp -d)"
amr_task='Locate files where externally supplied lookup values are embedded directly in SQL query text. Exclude correctly parameterized queries.'

target/debug/agent --auth-mode codex_chatgpt --model gpt-6-luna \
  security-scan evals/fixtures/amr-smoke/vulnerable --task "$amr_task" \
  --artifacts "$amr_smoke_dir/vulnerable" --format json --batch-size 2 \
  --max-concurrency 2 --max-scan-tokens 35000 --max-scan-requests 24 --scan-seconds 180

target/debug/agent --auth-mode codex_chatgpt --model gpt-6-luna \
  security-scan evals/fixtures/amr-smoke/patched --task "$amr_task" \
  --artifacts "$amr_smoke_dir/patched" --format json --batch-size 2 \
  --max-concurrency 2 --max-scan-tokens 30000 --max-scan-requests 20 --scan-seconds 180

target/debug/agent --auth-mode codex_chatgpt --model gpt-6-luna \
  security-scan evals/fixtures/amr-smoke/vulnerable \
  --plan "$amr_smoke_dir/vulnerable/plan.json" --plan-only \
  --artifacts "$amr_smoke_dir/replay" --format json --batch-size 2

cmp "$amr_smoke_dir/vulnerable/shards.json" "$amr_smoke_dir/replay/shards.json"
```

The vulnerable run can exit with status 2 when it reaches the finding
threshold. Inspect `execution.status` to check queue completion. Model-backed
results can vary across fresh runs. This fixture verifies integration and
basic localization behavior on two examples.
