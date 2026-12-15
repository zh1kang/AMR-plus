#!/usr/bin/env bash
# Make the tables and the figure data of results/ again from the saved records, without a model call, and compare each
# one with the committed file. Exits with 1 if a file differs.
#
#   RV=/path/to/realvuln results/regenerate.sh [--charts]
#
# RV is a RealVuln checkout at the pinned commit. Needs Python 3.12 or later. --charts also draws the charts again into
# results/figures, which needs matplotlib and numpy and changes committed files when the fonts differ.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${RV:?set RV to a RealVuln checkout}"
PINNED=015244597a86d107f86f9574f9eda6d20928f156
[ "$(git -C "$RV" rev-parse HEAD)" = "$PINNED" ] || { echo "RealVuln is not at $PINNED" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Python 3.12 or later is needed" >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1
AN=evals/realvuln/analysis
X=$(mktemp -d)
trap 'rm -rf "$X"' EXIT
mkdir -p "$X/billed" "$X/abl" "$X/map" "$X/study"
# GNU tar warns about the macOS attributes in the archives; the files do not need them.
quiet=()
if tar --version | grep -q GNU; then quiet=(--warning=no-unknown-keyword); fi
for pair in heldout-equal-spend:billed heldout-ablations:abl heldout-baseline-map:map; do
  tar ${quiet[@]+"${quiet[@]}"} -xzf "results/records/${pair%%:*}.tar.gz" -C "$X/${pair##*:}"
done
B=$X/billed

echo "Held-out comparison at equal spend"
python3 $AN/budget_curve.py --realvuln "$RV" --work "$B/amr" "$B/amr-fb" "$B/pooled" \
  --fixed mapreduce-fb --multiples 0.25 0.5 1 --out "$X/equal" >/dev/null
python3 $AN/equal_spend.py --curve "$X/equal/budget_curve.json" --out "$X/equal" >/dev/null
python3 $AN/run_list.py --out "$X/equal" --exclude-from-first-run amr2 --exclude-from-first-run amr2-fb \
  "$B/amr" "$B/amr-pp" "$B/amr-fb" "$B/amr2" "$B/amr2-fb" "$B/pooled" >/dev/null

echo "Held-out ablations"
python3 $AN/score_ablations.py --realvuln "$RV" --heldout "$X/abl/heldout" --ablation "$X/abl/ablation/heldout" \
  --curve "$X/equal/budget_curve.json" --out "$X/ablations" >/dev/null
python3 $AN/harness_same_cwe.py --realvuln "$RV" --work "$B/amr" "$B/pooled" --out "$X/ablations" >/dev/null

echo "Ablations of the feedback round"
python3 $AN/feedback_ablations.py --rows results/feedback-ablations --out "$X/feedback"

echo "Blinded review"
cp results/blind-review/*.json results/blind-review/*.gz results/blind-review/*.csv "$X/study/"
cp -R results/blind-review/judgments "$X/study/"
python3 $AN/blind_review.py tables --study "$X/study" >/dev/null

echo "Figure data"
python3 results/figures/repetition.py --repetition 2 "$B/amr2" "$X/amr2-rep2" >/dev/null
python3 results/figures/repetition.py --repetition 2 "$B/amr2-fb" "$X/amr2-fb-rep2" >/dev/null
python3 $AN/budget_curve.py --realvuln "$RV" --work "$B/amr" "$B/amr-fb" "$B/pooled" \
  --fixed mapreduce-fb --multiples 0.0625 0.125 0.25 0.5 1 --out "$X/scaling-16" >/dev/null
python3 $AN/budget_curve.py --realvuln "$RV" --work "$B/amr" "$X/amr2-rep2" "$B/amr-fb" "$X/amr2-fb-rep2" \
  "$B/pooled" --fixed mapreduce-fb --multiples 0.0625 0.125 0.25 0.5 1 2 --out "$X/scaling-small8" >/dev/null

failed=0
same() {
  if cmp -s "$1" "$2"; then echo "same    $2"; else echo "DIFFERS $2"; failed=1; fi
}
for name in budget_curve.json equal_spend.json first_run.md runs.jsonl table.md; do
  same "$X/equal/$name" "results/heldout-equal-spend/$name"
done
same "$X/equal/table.txt" results/heldout-equal-spend/budget_curve.txt
for name in harness_same_cwe.jsonl summary.json; do same "$X/ablations/$name" "results/heldout-ablations/$name"; done
same "$X/feedback/table.md" results/feedback-ablations/table.md
for name in tables.md summary.json; do same "$X/study/$name" "results/blind-review/$name"; done
for set in scaling-16 scaling-small8; do
  for name in budget_curve.json table.txt; do same "$X/$set/$name" "results/figures/data/$set/$name"; done
done

if [ "${1:-}" = "--charts" ]; then
  echo "Charts"
  python3 results/figures/shard_curve.py --realvuln "$RV" --runs "$X/map"
  for name in scaling shard_plot main feedback; do python3 "results/figures/$name.py"; done
fi
exit $failed
