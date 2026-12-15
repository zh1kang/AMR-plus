# Root-cause judge

Decides whether a scan's report describes one known vulnerability, the way Cognition's Security Swarm evaluation grades: by root cause, with the CWE and the file path as hints. It is Phase 0.1 of [`../SECURITY_SWARM_COMPARISON.md`](../SECURITY_SWARM_COMPARISON.md).

- [`RUBRIC.md`](RUBRIC.md) is the whole instruction the judge gets. Its hash is the rubric version in every output.
- [`judge.py`](judge.py) builds the prompt, calls a model, and caches the judgment.
- [`test_judge.py`](test_judge.py) holds offline checks: `python3 -m unittest evals/judge/test_judge.py`.

## Verdicts

| Verdict | Meaning | Counts as found |
| --- | --- | --- |
| `match` | The same flaw in the target's code | Judged recall and lenient recall |
| `other_anchor` | The same flaw, pointed at a caller, a route, an interface or another file | Lenient recall only |
| `different_defect` | In the target's file or feature, another flaw | No |
| `no_match` | Nothing related | No |

Lead with `match`. `other_anchor` is where a judge gets generous; see [the validation](../realvuln/results/2026-11-29-judged-recall/RESULTS.md#how-far-to-trust-the-judge).

## What the judge sees

One model call with no tools. Everything is put in the prompt from the snapshot the scanner ran on:

- the target's description, its CWE and location as hints, and the code at that location;
- the fix patch, for a CVE case;
- every finding of the report as one line, and the 14 most likely with their code, root cause and evidence. "Most likely" is: in the target's files and nearest its lines first, then by shared identifiers.

A report with no findings is `no_match` without a call. A reply that cannot be parsed is retried once and then recorded as `error`, never as a verdict.

## Backends

```sh
--judge claude:sonnet                 # the claude CLI on its own sign-in, clean environment, no tools
--judge claude:claude-fable-5-2:high  # with an effort level
--judge openai:deepseek-ai/DeepSeek-V4.1-Flash-1017   # an OpenAI-compatible endpoint; key in SAIL_API_KEY
```

A `claude:` judge reports the list price of its tokens; on a subscription nothing is billed. Judgments are cached under `--cache` by rubric, model and prompt, so a repeated run costs nothing and returns the same verdicts.

## Use

```sh
# Agreement with the committed audits (234 wrong-CWE pairs, 54 miss-audit pairs)
python3 evals/judge/judge.py pairs --judge claude:sonnet --realvuln "$DEPS/realvuln" \
  --snapshots "$RUNS/snapshots-dev/snapshots" --cache "$RUNS/judge-cache" --out OUT

# Judged recall of saved RealVuln records
python3 evals/judge/judge.py realvuln --judge claude:sonnet --realvuln "$DEPS/realvuln" \
  --snapshots "$RUNS/snapshots-dev/snapshots" --cache "$RUNS/judge-cache" --out OUT
```

CVE cases are judged by [`../needles/run.py score`](../needles/run.py), which imports this module.

## Differences from Cognition's judge

- Theirs is an agent; ours has no tools, so that a judgment can be repeated from its saved prompt.
- Ours sees the fix patch. Their key is a one-line description and a CWE.
- Ours reports two measures. Their post describes one rule, "same root cause in the same place", and does not say how a finding at a caller or in a configuration file is graded.
