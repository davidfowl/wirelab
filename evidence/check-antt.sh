#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
checker="$root/.tools/rattle/rattle/build/cargo/release/antt"
(cd antt && "$checker" check --no-cache src)
dir=$(mktemp -d "$root/scratch/antt-test.XXXXXX")
mkdir "$dir/src"
cp antt/antt-project.json "$dir/"
sed 's/step trailers _ = failed/step trailers _ = complete/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Incomplete trailer mutation passed unexpectedly" >&2
    exit 1
fi
grep -q "TypeMismatch: in .*incompleteTrailer" "$dir/result" || { cat "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused premature trailer completion"
sed 's/observe unique _ = invalid/observe unique _ = unique/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Duplicate Host mutation passed unexpectedly" >&2
    exit 1
fi
grep -q "TypeMismatch: in .*duplicate" "$dir/result" || { cat "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused duplicate Host acceptance"
sed 's/= leftover k xs$/= permit k/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Missing pipeline debit passed unexpectedly" >&2
    exit 1
fi
grep -q "BoundaryMismatch: in .*pipelineSplit" "$dir/result" || { cat "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused a missing pipeline debit"
sed 's/addCoding finalChunk chunked = repeated/addCoding finalChunk chunked = finalChunk/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Repeated coding mutation passed unexpectedly" >&2
    exit 1
fi
grep -q "TypeMismatch: in .*secondChunk" "$dir/result" || { cat "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused repeated chunked acceptance"
sed 's/compareMember consistent _ = conflict/compareMember consistent _ = consistent/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Conflicting length mutation passed unexpectedly" >&2
    exit 1
fi
grep -q "TypeMismatch: in .*unequalReject" "$dir/result" || { cat "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused conflicting length acceptance"
sed 's/step trailers field = trailers/step trailers field = reading/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Lost trailer state passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*trailerFields" "$dir/result" || { head -24 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused loss of trailer state after a field"
sed 's/releases pending (earlyHints ∷ xs) = releases pending xs/releases pending (earlyHints ∷ xs) = oneMore (releases emitted xs)/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Hint released upload unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*earlyFinal" "$dir/result" || { head -24 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused release on hints before a final"
# Consistently retiring a request on a hint still conserves the queue.
sed -e 's/(notice ∷ es) = retired (q ∷ qs) es/(notice ∷ es) = q ∷ retired qs es/' \
    -e 's/(notice ∷ es) = unanswered (q ∷ qs) es/(notice ∷ es) = unanswered qs es/' \
    -e 's/(notice ∷ es) = conserve (q ∷ qs) es/(notice ∷ es) = λ i. q ∷ conserve qs es i/' \
    antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Premature queue advancement passed unexpectedly" >&2
    exit 1
fi
grep -q "TypeMismatch: in .*noticeKeepsFront" "$dir/result" && grep -q 'TypeMismatch: in .*readerAfter' "$dir/result" && grep -q '2 rejected' "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT conserved the mutated queue but rejected retirement on a notice"
sed 's/transfer atLine (carriage ∷ xs) = transfer needLF xs/transfer atLine (carriage ∷ xs) = transfer detached xs/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Early handoff passed unexpectedly" >&2
    exit 1
fi
grep -q "TypeMismatch: in .*exactHandoff" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused sending the last HTTP LF to the new owner"
sed 's/chooseOrigin unique source = source/chooseOrigin unique source = fromField/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Host override passed unexpectedly" >&2
    exit 1
fi
grep -q "TypeMismatch: in .*absolutePrecedence" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused replacing absolute authority with Host"
sed 's/decoder finalChunk _ = noDecoder/decoder finalChunk _ = readChunks/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Unsupported coding reached the application" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*mustRefuse" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused decoding a chain based only on final chunked"
sed 's/fitsFields \[\] (permit (permit k)) = fitsSection/fitsFields [] (permit k) = fitsSection/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Undercharged section terminator passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*needsFinalLF" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused a one-byte section terminator budget"
sed 's/prependField _ withheld = withheld/prependField n withheld = delivered (n ∷ []) []/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Premature trailer publication passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*trailerAbort" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused publication after a trailer abort"
sed 's/optIn refuseOffer = refuseOffer/optIn refuseOffer = sendTrace/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Malformed preference passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*rejectAnywhere" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused opting in across an invalid preference"
sed 's/consider deny _ = deny/consider deny _ = invite/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Reactivated invitation passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*stickyDenial" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused reviving an unsupported expectation"
sed 's/retainEnd (oneMore m) noneSeen = oneMore m/retainEnd (oneMore m) noneSeen = noneSeen/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Lost retry history passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*retainsEither" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused forgetting a longer pipeline window"
sed 's/readLine (lfByte ∷ _) = invalidLine/readLine (lfByte ∷ rest) = gotLine [] rest/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Bare LF mutation passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*noBareLF" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused LF without preceding CR"
sed 's/(oneMore _) = useOneOne/(oneMore _) = otherMajor/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Minor version mutation passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*compatibleMinor" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused rejecting a compatible minor version"
sed 's/earlyRoute excludedMethod = failed/earlyRoute excludedMethod = reading/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Reopening after a 405 with an unread body passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*refusedMethodTail" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused reopening an early 405"
sed 's/tagStep strongOnly noHit sameWeak = noHit/tagStep strongOnly noHit sameWeak = foundTag/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Weak comparison for If-Match passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*weakInsufficient" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused weak equality for If-Match"
sed 's/requireCurrent (tested r) _ = r/requireCurrent (tested r) olderLimit = noHit\nrequireCurrent (tested r) _ = r/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Stale date overriding a matching tag passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*(bothTagsWin|independentDates)" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused an older date superseding If-Match"
sed 's/rangeRead doAction noHit _ = unchanged doAction/rangeRead doAction noHit _ = send206/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Failed If-Range allowing partial content passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*staleRange" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused a 206 after a failed If-Range"
sed 's/sameSize (_ ∷ _) \[\] = withhold/sameSize (_ ∷ _) [] = publish/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Short delivery passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*shortDelivery" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused publication of a short partial response"
sed 's/rangeQuota \[\] (_ ∷ _) = fullBody/rangeQuota [] (_ ∷ _) = onePart/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Allowing an extra range passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*beyondQuota" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused selecting a part beyond the member quota"
sed 's/tunnel unique emptyPort _ = malformedTunnel/tunnel unique emptyPort _ = eligibleTunnel/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Defaulting an empty CONNECT port passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*noDefaultTunnel" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused defaulting an empty CONNECT port"
sed 's/respond gotLayer (offeredLayer ∷ xs) = rejectSwitch/respond gotLayer (offeredLayer ∷ xs) = gotLayer/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Duplicate Upgrade selection passed unexpectedly" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*duplicateLayer" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused duplicate layer selection"
for proof in onlyAdvertisement noUnsolicited; do
    if [[ $proof == onlyAdvertisement ]]; then
        edit='s/(advertisedOK ys ∷ xs) = remainHTTP/(advertisedOK ys ∷ xs) = newOwner/'
    else
        edit='s/ordinaryRequest (switchingHead ys ∷ xs) = noOwner/ordinaryRequest (switchingHead ys ∷ xs) = newOwner/'
    fi
    sed "$edit" antt/src/Lib.antt > "$dir/src/Lib.antt"
    if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
        echo "Unexpectedly accepted a new owner at $proof" >&2
        exit 1
    fi
    grep -Eq "(TypeMismatch|BoundaryMismatch): in .*$proof" "$dir/result" || { head -18 "$dir/result"; exit 1; }
    echo "Negative control passed: AnTT refused an unauthorized switch at $proof"
done
sed 's/readerFor f (q ∷ qs) = f q/readerFor f (q ∷ qs) = readerFor f qs/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Unexpectedly accepted skipping the first unanswered request" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*readerAfter" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused skipping the first unanswered request"
sed 's/remainingTrace closeAtBlankLine x xs = \[\]/remainingTrace closeAtBlankLine x xs = x ∷ xs/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Accepted processing a closing 100" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*noClosingGrant" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused processing a closing 100"
sed 's/uploadPrefix noneSeen xs = \[\]/uploadPrefix noneSeen xs = xs/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Accepted a late grant" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*noLateGrant" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused releasing a body after the quota"
sed 's/onShortBody (permitBody ∷ xs) = onShortBody xs/onShortBody (permitBody ∷ xs) = closeOnly/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Accepted treating Continue as a final reply" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*afterContinueEOF" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused counting 100 as final on premature EOF"
sed 's/readQuote afterSlash (x ∷ xs) = readQuote inValue xs/readQuote afterSlash (x ∷ xs) = readQuote afterValue xs/' antt/src/Lib.antt > "$dir/src/Lib.antt"
if (cd "$dir" && "$checker" check --no-cache src) > "$dir/result" 2>&1; then
    echo "Accepted terminating an extension on an escaped quote" >&2
    exit 1
fi
grep -Eq "(TypeMismatch|BoundaryMismatch): in .*oddSlashes" "$dir/result" || { head -18 "$dir/result"; exit 1; }
echo "Negative control passed: AnTT refused termination on an escaped quote"
