# Judged recall of the frozen baseline: what a root-cause judge credits

Date: 2026-11-29. Phase 0.1 of [`SECURITY_SWARM_COMPARISON.md`](../../../SECURITY_SWARM_COMPARISON.md). Development set only: nothing here is a test result. No scan was run; the judge read the 24 saved MapReduce records of the [frozen baseline](../2026-11-23-frozen-baseline/RESULTS.md).

Question: RealVuln's matcher wants a finding's start line within 10 of the label and an accepted CWE. Cognition grades by root cause. How much recall does our matcher hide?

## Method

[`evals/judge/judge.py`](../../../judge/judge.py), rubric [`RUBRIC.md`](../../../judge/RUBRIC.md) (version `dce0b99b2285`).

- **One judgment per label and replicate:** 1,554. The target is the label's description, CWE, location and the code there. The findings are the replicate's whole final report, the most likely 14 with their code.
- **Four verdicts.** `match`: the same flaw in the same code. `other_anchor`: the same flaw, pointed at a caller, a route, an interface or another file. `different_defect`: right area, another flaw. `no_match`.
- **Two measures.** Judged recall counts `match`. Lenient recall also counts `other_anchor`.
- **Judge:** Claude Sonnet 5.5 through the `claude` CLI, no tools, one call each. Run on a subscription; its list-price equivalent is $81.91 and nothing was billed.
- **Averaging** as in the frozen baseline: per replicate, then per repository, then over the 8 repositories. The two replicates without a plan count as finding nothing.

## Results

| Slice | Strict (RealVuln's matcher) | Judged | Lenient | Judged, a finding credits one label | Lenient, one label |
| --- | ---: | ---: | ---: | ---: | ---: |
| All 8 repositories | 37.8% | **48.6%** | 55.9% | 46.9% | 52.0% |
| 4 small repositories (300 files or fewer) | 57.2% | **69.1%** | 75.0% | 67.5% | 71.3% |
| 3 large Java repositories | 15.5% | 25.4% | 35.5% | 23.6% | 30.6% |

| Repository | Strict | Judged | Lenient |
| --- | ---: | ---: | ---: |
| support-desk-fastapi (seeded) | 72.5% | 73.5% | 75.5% |
| realvuln-djangoat | 50.0% | 76.3% | 80.8% |
| hr-payroll-remix (seeded) | 63.5% | 70.6% | 81.0% |
| realvuln-dvws-node | 42.9% | 55.8% | 62.8% |
| realvuln-juice-shop | 26.7% | 36.2% | 40.7% |
| realvuln-shopizer | 23.6% | 36.8% | 54.0% |
| realvuln-openmrs-core | 14.7% | 23.3% | 30.0% |
| fineract | 8.3% | 16.1% | 22.6% |

- **The matcher hides 11 points of recall, or 18 on the lenient measure.** The [estimate](../../../ledger/semantic_recall_estimate.py) made from the audits said 10 to 18.
- **On the four small repositories one plain run scores 69% judged and 75% lenient.** These are deliberately vulnerable applications with 34 to 77 labels each, so this is not a comparison with Cognition's 72% on real CVEs. It does say the mechanical 57% understated what the scanner found.
- **The judge keeps what the matcher credits.** Of 490 strict matches it calls 475 `match`, 5 `other_anchor` and 10 `different_defect`.

### What the judge says about each kind of miss

Stages are the [miss breakdown](../2026-11-23-frozen-baseline/RESULTS.md#where-mapreduce-loses-labels)'s.

| Stage in the miss breakdown | Pairs | `match` | `other_anchor` | `different_defect` | `no_match` |
| --- | ---: | ---: | ---: | ---: | ---: |
| Found | 490 | 475 | 5 | 10 | 0 |
| Right file and lines, wrong CWE | 234 | 141 | 15 | 55 | 23 |
| Read, never flagged | 466 | 39 | 80 | 125 | 222 |
| Map found it, Reduce dropped it | 34 | 4 | 8 | 14 | 8 |
| Never read | 125 | 0 | 5 | 10 | 110 |
| No plan | 205 | 0 | 0 | 0 | 205 |

- **Wrong CWE:** 60% are the labelled flaw under another CWE, and 67% on the lenient measure. The audit's notes implied about 55 to 58%.
- **Read, never flagged:** 8% were in fact reported in the same code, with a range the 10-line tolerance missed. Another 17% were reported at another anchor. The miss audit's 10 of 54 (19%) sits between the two.
- **So recognition is still the largest loss, and smaller than it looked.** 347 of the 466 read-and-unflagged pairs stay misses under the lenient measure, which is 22% of all pairs, against 30% before.

## How far to trust the judge

It was checked against the two committed audits, which are model-made and not yet checked by a person, and against a second judge.

| Audit class | Pairs | Sonnet 5.5 accepts | DeepSeek V4.1 Flash accepts |
| --- | ---: | ---: | ---: |
| Wrong-CWE audit: a different bug inside the line tolerance | 99 | 2 | 1 |
| Wrong-CWE audit: same CWE family | 33 | 31 | 29 of 32 |
| Wrong-CWE audit: other root cause (the same bug in most of its notes) | 102 | 93 | 90 of 101 |
| Miss audit: reported at another anchor | 10 | 10 | 10 |
| Miss audit: not reported (locally solvable or cross-file) | 38 | 1 | 0 of 36 |
| Miss audit: other replicates of the scorer-mismatch labels | 6 | 4 | 2 of 4 |

"Accepts" is `match` or `other_anchor`. DeepSeek left 6 of 288 judgments unparsed.

- **The two judges agree on accept or reject in 276 of the 282 pairs both judged (98%),** and give the same verdict of the four in 89%.
- **Where the judge and the wrong-CWE audit disagree, the judge is usually right.** All 13 disagreements were read while building the judge, by the model that built it and not by a person. The audit's "same family" flag is mechanical, so it accepts a finding on `getImport` for a label on `getImports` (`fineract-java-0089#2`) and a finding on another resolver (`dvws-node-053#2`). Four "other root cause" pairs are different bugs by the audit's own notes.
- **`match` is the trustworthy verdict; `other_anchor` is softer.** For `openmrs-core-java-0016` the judge credited findings in two other service classes as the same flaw at another anchor, which looks generous. Report both measures and lead with `match`.
- **One finding can credit two labels.** The two "different bug" pairs Sonnet accepts are labels that share lines with another label (`djangoat-019` and `-022`, `dvws-node-053` and `-054`). The "one label" columns allow each finding one credit, as RealVuln's matcher does, and cost 1.7 points.

## Limits

- **The three large Java repositories have no label descriptions.** RealVuln withholds them ("evidence and review provenance retained privately") for every label of fineract, openmrs-core and shopizer. The judge infers the flaw from the CWE and the code at the label's lines. Their judged figures are softer than the other five repositories'.
- **The judge has no tools.** It sees the code at the target and at each candidate finding, not the rest of the repository. Cognition's judge is an agent.
- **No person has checked a judgment.** The 48-item [audit review](../audit-review/REVIEW.md) is still open, and a sample of `other_anchor` verdicts should join it.
- **The saved records keep only a finding's title, location and CWE.** New runs keep the root cause and evidence, which gives the judge more to go on.
- **One judge model.** DeepSeek as a second judge was run on the validation pairs only.

## Files

- `summary.json`: recall by slice, repository and replicate, and the stage table
- `verdicts.json`: every judgment with its reason and the finding it chose
- `validation-sonnet.json`, `validation-deepseek.json`: agreement with the audits; `*-verdicts.json` hold the judgments

```sh
python3 evals/realvuln/realvuln.py prepare --realvuln "$DEPS/realvuln" --work "$RUNS/snapshots-dev" --repos <the 8 development repositories>
python3 evals/judge/judge.py pairs --judge claude:sonnet --realvuln "$DEPS/realvuln" --snapshots "$RUNS/snapshots-dev/snapshots" --cache "$RUNS/judge-cache" --out OUT
python3 evals/judge/judge.py realvuln --judge claude:sonnet --realvuln "$DEPS/realvuln" --snapshots "$RUNS/snapshots-dev/snapshots" --cache "$RUNS/judge-cache" --out OUT
```

`claude:` judges need a `claude` sign-in. `--judge openai:deepseek-ai/DeepSeek-V4.1-Flash-1017` runs the same rubric on Sail with `SAIL_API_KEY`.
