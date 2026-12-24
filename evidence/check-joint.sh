#!/usr/bin/env bash
# Independent replay of field framing. Use a fresh Lean path throughout.
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
project=$PWD
tmp=$(mktemp -d "$root/scratch/joint.XXXXXX")
mkdir "$tmp/lean" "$tmp/cs"
cp global.json "$tmp/"
cp src/csharp/*.cs src/csharp/*.csproj "$tmp/cs/"
cp lean/{Policy,Selector,StrictLine,StrictLineIL,LineBridge,Codings,CodingIL,ChainBridge,FramingBridge}.lean "$tmp/lean/"
cd "$tmp"
export LEAN_PATH="$PWD/lean"
dotnet build cs -c Release
assembly="$PWD/cs/bin/Release/net11.0/Direct.dll"
sha256sum "$assembly"
python "$project/tools/cil.py" "$assembly"
cd lean
python "$project/verification/grant_contract.py" "$project/src/rattle/lines/src/lib.rt" LineSpec.lean --lines
python "$project/verification/grant_contract.py" "$project/src/rattle/chain/src/lib.rt" ChainSpec.lean --chain
python "$project/verification/grant_contract.py" "$project/src/rattle/framing/src/lib.rt" FrameSpec.lean --framing
for mod in Policy Selector StrictLine LineBytes CodingBytes Observed StrictLineIL LineSpec LineBridge Codings CodingIL FrameSpec FramingBridge ChainSpec ChainBridge; do
  lean -o "$mod.olean" "$mod.lean"
done
python -u "$project/evidence/check-blood-ir.py"
echo 'Fresh joint replay complete'
