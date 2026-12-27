#!/usr/bin/env bash
set -eu
jar=$(realpath "${1:?pass the path to tla2tools.jar}")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$(dirname "$0")/Slots.tla" "$tmp/"
cd "$tmp"

check() {
    local external=$1 modes=$2 status=0
    cat > Slots.cfg <<EOF
SPECIFICATION Spec
CONSTANTS Modes = $modes
          External = $external
INVARIANT NoSpare
PROPERTY Progress
EOF
    echo "External=$external Modes=$modes"
    java -Djava.io.tmpdir="$tmp" -Xmx96m -XX:+UseParallelGC -cp "$jar" tlc2.TLC \
        -workers 1 -fp 0 -seed 42 -cleanup Slots > run.log 2>&1 || status=$?
    cat run.log
    if [[ ${3:-} == stuck ]]; then
        [[ $status != 0 ]]
        grep -q 'Error: Deadlock reached' run.log
        sed -n '/^State 4:/,$p' run.log > last
        for field in 'probe = "pending"' 'released = FALSE' 'jobs = <<"blocked", "blocked">>'; do
            grep -Fq "$field" last
        done
    else
        [[ $status == 0 ]]
        grep -q 'No error has been found' run.log
    fi
}

check FALSE '{"async", "dedicated"}'
check FALSE '{"sync"}' stuck
check TRUE '{"sync", "async", "dedicated"}'
