#!/usr/bin/env bash
# One disposable VM, one frozen harness, six independent build trees.
set -euo pipefail
source scripts/azure/tools.sh rattle
[[ $(git rev-parse HEAD) == "$HARNESS" ]]
git merge-base --is-ancestor "$REVISION" "$HARNESS"
{
  echo "$REVISION"
  python3 --version
  dotnet --list-runtimes
  lean --version
} >> "$RESULTS/machine.txt"

archives="$RESULTS/archives"
mkdir "$archives"
status=0
for language in dotnet blood rattle; do
  echo "Building $language from $REVISION"
  timeout -k 30s 180m python3 -B -m scripts.azure.candidate "$language" || status=$?
done
(( status == 0 )) || exit "$status"

# A pair failure must leave a partial report and still allow the Lean and
# load archive checks. The readers use the very ZIPs returned to the caller.
if python3 -B -m unittest evidence.server_build.test_pairs; then
  DOTNET_PROCESSOR_COUNT=4 timeout -k 30s 45m python3 -B tools/netns.py \
    python3 -B -m evidence.server_build.pairs --revision "$REVISION" \
      --archives "$archives" --output "$RESULTS/pairs.json" || status=$?
else
  status=$?
fi
if python3 -B -m unittest evidence.server_build.test_download evidence.server_build.test_writer; then
  timeout -k 30s 15m python3 -B -m evidence.server_build.writer \
    --revision "$REVISION" --archives "$archives" 2>&1 | tee "$RESULTS/writer.log" || status=$?
else
  status=$?
fi
python3 -B -m scripts.azure.candidate verify || status=$?
if (( status == 0 )); then
  for report in "$RESULTS"/{pairs,limits-dotnet,limits-blood,limits-rattle}.json "$RESULTS/writer.log"; do
    [[ -s $report ]] || { echo "Missing $report" >&2; exit 1; }
  done
fi
exit "$status"
