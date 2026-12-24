#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
tmp=$(mktemp -d "$root/scratch/trailer-pairs.XXXXXX")
project=$PWD
cp lean/{Chunks,Writes,Trailers,TrailerPairs,TrailerBody,Reuse,EmitTrailer,ChunkExt,ExtendedBody,EmitExtendedBody}.lean "$tmp"
cd "$tmp"
export LEAN_PATH="$PWD"
lean -o Trailers.olean Trailers.lean
lean -o TrailerPairs.olean TrailerPairs.lean > positive.log
cat positive.log
if grep -q 'sorryAx' positive.log; then exit 1; fi
sed 's/then some (name,bs)/then some (name,[])/' TrailerPairs.lean > Changed.lean
if lean Changed.lean > negative.log 2>&1; then exit 1; fi
grep -q 'TrailerPairs.pairsAndSuffix.*sorryAx' negative.log
grep -q 'case nil' negative.log
echo "Lean rejected discarding the value at the field-name colon"
lean -o Chunks.olean Chunks.lean
lean -o Writes.olean Writes.lean
lean -o TrailerBody.olean TrailerBody.lean > body.log
cat body.log
if grep -q 'sorryAx' body.log; then exit 1; fi
sed 's/TrailerPairs.read rest$/TrailerPairs.read (rest.drop 1)/' TrailerBody.lean > LostByte.lean
if lean LostByte.lean > negative.log 2>&1; then exit 1; fi
grep -q "TrailerBody.complete.*sorryAx" negative.log
echo "Lean rejected losing one byte after the zero chunk"
lean Reuse.lean > reuse.log
cat reuse.log
if grep -q 'sorryAx' reuse.log; then exit 1; fi
sed 's/(more : b ≠ \[\])/(more : True)/g' Reuse.lean > MissingCut.lean
if lean MissingCut.lean > negative.log 2>&1; then exit 1; fi
grep -q 'Reuse.properPrefix.*sorryAx' negative.log
echo "Lean rejected treating a complete trailer section as a proper prefix"
lean EmitTrailer.lean > body.json
lean -o ChunkExt.olean ChunkExt.lean
lean -o ExtendedBody.olean ExtendedBody.lean > extended.log
cat extended.log
if grep -q "sorryAx" extended.log; then exit 1; fi
lean EmitExtendedBody.lean > extended.json
if [[ ${1:-} == --live ]]; then
    cd "$project"
    python -u -m tests.framing.trailer_fixture "$tmp/body.json"
    python -u -m tests.framing.trailer_fixture "$tmp/extended.json" --extended
fi
