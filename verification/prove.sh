#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
project=$PWD
tmp=$(mktemp -d "$root/scratch/direct-proof.XXXXXX")
mkdir "$tmp/lean" "$tmp/csharp"
# Keep the generated sources and control logs, discard only disposable Lean objects.
trap 'find "$tmp/lean" -maxdepth 1 -type f -name "*.olean" -delete' EXIT
cp global.json "$tmp/"
cp lean/{LocalIL,GrantBridge,Chunks,ChunkSafety,Writes,Trailers,TrailerPairs,TrailerBody,InterruptedUpload,InterruptedTrailers,SegmentedTrailers,SourceEnd,CloseUpload,CloseIL,NoticeIL,ReaderIL,DispatchIL,OrdinaryIL,Handoff,SwitchBoundary,Upgrade,UpgradeIL,SwitchIL,Port,Literal,EmitLiteral,LiteralIL,CallerIL,ByteRanges,RangeGateIL,DateGate,DateGateIL,TagSyntax,TagSyntaxIL,Conditions,ConditionsIL,Methods,MethodsIL,StartLine,StartLineIL,StrictLine,StrictLineIL,LineBridge,FramingBridge,ChainBridge,ChunkExt,ChunkPrefix,ChunkExtIL,ChunkCaller,RetryIL,RetryPlan,Outstanding,Capability,CapabilityIL,Admission,Invitation,InvitationIL,Codings,CodingIL,Authority,AuthorityIL,Policy,Selector,Expect,GateIL,BudgetGateIL,ReplyGuard,GuardIL,Cycle,Quota}.lean "$tmp/lean/"
cp src/csharp/*.cs src/csharp/*.csproj "$tmp/csharp/"
# Restoring or copying sources can preserve timestamps older than a stale DLL.
dotnet build src/csharp -c Release -t:Rebuild
dotnet build verification/inspect -c Release -t:Rebuild
dotnet build src/csharp/Http11 -c Release -t:Rebuild
sha256sum src/csharp/bin/Release/net11.0/Direct.dll src/csharp/Http11/bin/Release/net11.0/Http11.dll \
    verification/inspect/bin/Release/net11.0/Inspect.dll
dotnet build "$tmp/csharp" -c Release
cmp src/csharp/bin/Release/net11.0/Direct.dll "$tmp/csharp/bin/Release/net11.0/Direct.dll"
echo "Release DLL matches a clean build from copied sources."

python verification/switch_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/SwitchBytes.lean"
python verification/ordinary_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/OrdinaryBytes.lean"
python verification/dispatch_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/DispatchBytes.lean"
python verification/reader_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/ReaderBytes.lean"
python verification/notice_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/NoticeBytes.lean"
python verification/close_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/CloseBytes.lean"
python verification/budget_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/BudgetGateBytes.lean"
python verification/ext_path.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/ChunkBytes.lean" \
    --library src/csharp/Http11/bin/Release/net11.0/Http11.dll
python verification/caller.py src/csharp/bin/Release/net11.0/Direct.dll "$tmp/lean/CallerBytes.lean" \
    --library src/csharp/Http11/bin/Release/net11.0/Http11.dll
cd "$tmp"
export LEAN_PATH="$PWD/lean"
python "$project/tools/cil.py" "$project/src/csharp/bin/Release/net11.0/Direct.dll"
(
    cd lean
    for mod in LocalIL Authority AuthorityBytes Policy Selector Upgrade UpgradeBytes SwitchBytes OrdinaryBytes DispatchBytes ReaderBytes NoticeBytes CloseBytes Literal EmitLiteral LiteralBytes TagSyntax TagBytes Conditions ConditionBytes ByteRanges RangeGateBytes DateGate DateGateBytes Methods MethodBytes StartLine VersionBytes StatusBytes StrictLine LineBytes ChunkExt ChunkPrefix ExtClassBytes ExtensionBytes ChunkBytes RetryBytes Invitation InvitationBytes Codings CodingBytes Capability CapabilityBytes CallerBytes Cycle QuotaBytes Expect GateBytes BudgetGateBytes ReplyGuard GuardBytes; do
        lean -o "$mod.olean" "$mod.lean"
    done
    lean -o Observed.olean Observed.lean
    lean AuthorityIL.lean
    lean LiteralIL.lean
    lean Port.lean
    lean -o UpgradeIL.olean UpgradeIL.lean
    lean -o SwitchIL.olean SwitchIL.lean
    lean -o OrdinaryIL.olean OrdinaryIL.lean
    lean -o Handoff.olean Handoff.lean
    bash "$project/evidence/check-switch-boundary.sh"
    lean InvitationIL.lean
    lean -o StrictLineIL.olean StrictLineIL.lean
    python "$project/verification/grant_contract.py" "$project/src/rattle/lines/src/lib.rt" LineSpec.lean --lines
    lean -o LineSpec.olean LineSpec.lean
    lean -o LineBridge.olean LineBridge.lean
    python "$project/verification/grant_contract.py" "$project/src/rattle/framing/src/lib.rt" FrameSpec.lean --framing
    lean -o FrameSpec.olean FrameSpec.lean
    lean -o FramingBridge.olean FramingBridge.lean
    lean -o ChunkExtIL.olean ChunkExtIL.lean
    lean -DwarningAsError=true ChunkCaller.lean
    lean StartLineIL.lean
    lean MethodsIL.lean
    lean -o ConditionsIL.olean ConditionsIL.lean
    lean DateGateIL.lean
    lean RangeGateIL.lean
    lean TagSyntaxIL.lean
    lean -o RetryIL.olean RetryIL.lean
    lean -o Outstanding.olean Outstanding.lean
    lean -o DispatchIL.olean DispatchIL.lean
    lean ReaderIL.lean
    lean -o CloseIL.olean CloseIL.lean
    lean NoticeIL.lean
    lean RetryPlan.lean
    lean -o CodingIL.olean CodingIL.lean
    python "$project/verification/grant_contract.py" "$project/src/rattle/chain/src/lib.rt" ChainSpec.lean --chain
    lean -o ChainSpec.olean ChainSpec.lean
    lean -o ChainBridge.olean ChainBridge.lean
    python -u "$project/evidence/check-blood-ir.py"
    lean -o Admission.olean Admission.lean
    lean -o CapabilityIL.olean CapabilityIL.lean
    lean CallerIL.lean
    lean Quota.lean
    lean -o GateIL.olean GateIL.lean
    lean -o BudgetGateIL.olean BudgetGateIL.lean
    for mod in Chunks ChunkSafety Writes Trailers TrailerPairs TrailerBody InterruptedUpload InterruptedTrailers SegmentedTrailers SourceEnd; do
        lean -o "$mod.olean" "$mod.lean"
    done
    python -u "$project/evidence/check-trailer-observation.py" --prebuilt
    python -u "$project/evidence/check-reset.py" --boundaries
    bash "$project/evidence/check-grant-bridge.sh"
    lean -o GrantBridge.olean GrantBridge.lean
    python -u "$project/evidence/check-blood-grant.py"
    lean CloseUpload.lean
    lean GuardIL.lean
)
(cd "$project" && python -u evidence/check-admission.py "$tmp/lean")
sed -i "s/issued > previousEnd ? issued : previousEnd;/issued;/" csharp/RetryWindow.cs
dotnet build csharp -c Release -t:Rebuild
python "$project/tools/cil.py" "$PWD/csharp/bin/Release/net11.0/Direct.dll"
(
    cd lean
    lean -o RetryBytes.olean RetryBytes.lean
    if lean RetryIL.lean > retry-negative.log 2>&1; then
        echo "Lost pipeline history passed unexpectedly" >&2
        exit 1
    fi
    grep -q "RetryIL.noThird.*sorryAx" retry-negative.log
    echo "Lean rejected the rebuilt C# method forgetting a longer abandoned window"
)
(cd "$project" && python -u -m tests.client.retry_checks --changed "$tmp/csharp/bin/Release/net11.0/Direct.dll")
# Leave the extension loop and both tables alone. A decimal prefix parser
# must fail the observed format and whole-line proof, but not the suffix proof.
sed -i "s/out int i, 'X')/out int i, 'D')/" csharp/Server.cs
sed -i "s/a\*100/a*10/" csharp/StartLine.cs
sed -i "s/400, 0, 0,/400, 0, 505,/" csharp/VersionTable.g.cs
sed -i "s/0, 0, 405, 204, 501/0, 0, 0, 204, 501/" csharp/MethodTable.g.cs
sed -i "s/412, 412, 412, 412, 412/412, 412, 412, 304, 412/" csharp/ConditionTable.g.cs
sed -i 's/0, 1, 2, 1, 1/1, 1, 2, 1, 1/' csharp/TagTable.g.cs
sed -i 's/0, 1, 0, 0, 1, 1/0, 1, 0, 1, 1, 1/' csharp/DateGateTable.g.cs
sed -i "s/416, 200, 206/416, 206, 206/" csharp/RangeGateTable.g.cs
# Make 103 release the upload in a second real build.
sed -i 's/1, 0, 0, 3, 0, 0, 0, 0, 2, 0/1, 0, 3, 3, 0, 0, 0, 0, 2, 0/' csharp/LineTable.g.cs
sed -i 's/{ 1, 0, 2, 0, 0, 2 }/{ 1, 1, 2, 0, 0, 2 }/' csharp/Gate.g.cs
sed -i 's/{ 1, 1, 0, 1, 0, 0 }/{ 1, 1, 0, 1, 1, 0 }/' csharp/ReplyGuard.g.cs
sed -i 's/=> target ?? host;/=> host;/' csharp/Target.cs
sed -i 's/3, 4, 3, 4, 4, 4/3, 2, 3, 4, 4, 4/' csharp/CodingTable.g.cs
sed -i 's/2, 1, 2, 1, 2, 2/2, 1, 2, 1, 2, 1/' csharp/InvitationTable.g.cs
sed -i 's/0, 501,/0, 0,/' csharp/Capability.g.cs
dotnet build csharp -c Release -t:Rebuild
python "$project/tools/cil.py" "$PWD/csharp/bin/Release/net11.0/Direct.dll"
python "$project/verification/ext_path.py" "$PWD/csharp/bin/Release/net11.0/Direct.dll" lean/ChunkBytes.lean
cd lean
lean -o ChunkBytes.olean ChunkBytes.lean
if lean ChunkCaller.lean > chunk-negative.log 2>&1; then
    echo "Decimal chunk-size parser passed unexpectedly" >&2
    exit 1
fi
grep -q "ChunkCaller.hexFormat.*sorryAx" chunk-negative.log
grep -q "ChunkCaller.exactChunk.*sorryAx" chunk-negative.log
grep -q "ChunkCaller.exactCaller.*depends on axioms" chunk-negative.log
if grep -q "ChunkCaller.exactCaller.*sorryAx" chunk-negative.log; then
    echo "Changing the number format also broke the extension-only proof" >&2
    exit 1
fi
echo "Lean accepted the unchanged suffix proof and rejected the decimal chunk-size parser"
lean -o GateBytes.olean GateBytes.lean
if lean GateIL.lean > negative.log 2>&1; then
    echo "Changed release rule passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" negative.log
grep -q "false.hint" negative.log
echo "Lean rejected the recompiled direct C# upload gate on an early hint"
lean -o GuardBytes.olean GuardBytes.lean
if lean GuardIL.lean > guard-negative.log 2>&1; then
    echo "Changed field rule passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" guard-negative.log
grep -q "GuardIL.lookup.*sorryAx" guard-negative.log
echo "Lean rejected the recompiled direct C# guard allowing a framing field on 103"
lean -o AuthorityBytes.olean AuthorityBytes.lean
if lean AuthorityIL.lean > authority-negative.log 2>&1; then
    echo "Changed authority precedence passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" authority-negative.log
grep -q "implementsAbsolute.*sorryAx" authority-negative.log
echo "Lean rejected the recompiled direct C# selector that always returns Host"
lean -o CodingBytes.olean CodingBytes.lean
if lean CodingIL.lean > coding-negative.log 2>&1; then
    echo "Repeated chunked mutation passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" coding-negative.log
grep -q "uniqueFinal.*sorryAx" coding-negative.log
echo "Lean rejected the recompiled direct C# transition accepting repeated chunked"
lean -o CapabilityBytes.olean CapabilityBytes.lean
if lean CapabilityIL.lean > capability-negative.log 2>&1; then
    echo "Unsupported coding mutation passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" capability-negative.log
grep -q "CapabilityIL.unsupported.*sorryAx" capability-negative.log
echo "Lean rejected the recompiled direct C# lookup allowing an unsupported upload"
lean -o InvitationBytes.olean InvitationBytes.lean
if lean InvitationIL.lean > invitation-negative.log 2>&1; then
    echo "Overridden unknown expectation passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" invitation-negative.log
grep -q "refuseIff.*sorryAx" invitation-negative.log
echo "Lean rejected the recompiled direct C# transition reviving a refused expectation"

lean -o LineBytes.olean LineBytes.lean
if lean StrictLineIL.lean > line-negative.log 2>&1; then
    echo "Bare LF mutation passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" line-negative.log
grep -q "payloadDelimiter.*sorryAx" line-negative.log
echo "Lean rejected the recompiled direct C# transition accepting LF without CR"

for mod in StatusBytes VersionBytes; do lean -o "$mod.olean" "$mod.lean"; done
if lean StartLineIL.lean > start-negative.log 2>&1; then
    echo "Version and status mutations passed unexpectedly" >&2
    exit 1
fi
grep -q 'StartLineIL.lookup.*sorryAx' start-negative.log
grep -q 'StartLineIL.exact.*sorryAx' start-negative.log
echo "Lean rejected the rebuilt HTTP/1.2 refusal and incorrect hundreds multiplier"

lean -o MethodBytes.olean MethodBytes.lean
if lean MethodsIL.lean > method-negative.log 2>&1; then
    echo "POST allowed on read-only route passed unexpectedly" >&2
    exit 1
fi
grep -q 'MethodsIL.implementsContract.*sorryAx' method-negative.log
grep -q 'MethodsIL.inviteOnlyAllowed.*sorryAx' method-negative.log
echo "Lean rejected the rebuilt C# method admitting POST on a read-only resource"

lean -o ConditionBytes.olean ConditionBytes.lean
if lean ConditionsIL.lean > condition-negative.log 2>&1; then
    echo "Reversed precondition precedence passed unexpectedly" >&2
    exit 1
fi
grep -q 'ConditionsIL.outcome.*sorryAx' condition-negative.log
echo "Lean rejected returning 304 when both preconditions fail"

lean -o TagBytes.olean TagBytes.lean
if lean TagSyntaxIL.lean > tag-negative.log 2>&1; then
    echo "Space inside opaque tag passed unexpectedly" >&2
    exit 1
fi
grep -q 'TagSyntaxIL.exact.*sorryAx' tag-negative.log
echo "Lean rejected the rebuilt entity-tag reader classifying SP as data"

lean -o DateGateBytes.olean DateGateBytes.lean
if lean DateGateIL.lean > date-gate-negative.log 2>&1; then
    echo "Date overriding a passing tag passed unexpectedly" >&2
    exit 1
fi
grep -q 'DateGateIL.compiled.*sorryAx' date-gate-negative.log
echo "Lean rejected a date overriding a passing tag condition"

lean -o RangeGateBytes.olean RangeGateBytes.lean
if lean RangeGateIL.lean > range-negative.log 2>&1; then
    echo "Partial content despite failed If-Range passed unexpectedly" >&2
    exit 1
fi
grep -q 'RangeGateIL.lookup.*sorryAx' range-negative.log
echo "Lean rejected a 206 after a failed If-Range"
