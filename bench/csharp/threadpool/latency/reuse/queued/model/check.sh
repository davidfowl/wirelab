#!/usr/bin/env bash
set -eu
jar=$(realpath "${1:?pass the path to tla2tools.jar}")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$(dirname "$0")/Dispatch.tla" "$tmp/"
cd "$tmp"

check() {
    local guard=$1 early=$2 expected=$3 status=0
    shift 3
    cat > Dispatch.cfg <<EOF
SPECIFICATION Spec
CONSTANTS Guard = $guard
          EarlyReturn = $early
INVARIANTS AtCheck Credit
PROPERTY Finished
EOF
    if [[ $expected == NoLateEntry ]]; then echo 'INVARIANT NoLateEntry' >> Dispatch.cfg; fi
    echo "Guard=$guard EarlyReturn=$early Expected=$expected"
    java -Djava.io.tmpdir="$tmp" -Xmx96m -XX:+UseParallelGC -cp "$jar" tlc2.TLC -workers 1 -fp 0 -seed 42 -cleanup Dispatch > run.log 2>&1 || status=$?
    cat run.log
    if [[ $expected == pass ]]; then
        [[ $status == 0 ]]
        grep -q 'No error has been found' run.log
    else
        [[ $status != 0 ]]
        grep -Fq "Invariant $expected is violated" run.log
        awk '/^State [0-9]+:/ {state=""} {state=state $0 ORS} END {print state}' run.log > last
        for field in "$@"; do grep -Fq "$field" last; done
    fi
}

check TRUE FALSE pass
check FALSE FALSE AtCheck 'phase = "running"' 'seen = "aborted"'
check TRUE TRUE Credit 'phase = "ready"' 'returns = 1'
check TRUE FALSE NoLateEntry 'phase = "running"' 'seen = "open"' 'host = "aborted"'
