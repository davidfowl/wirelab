#!/usr/bin/env bash
set -eu
jar=$(realpath "${1:?pass the path to tla2tools.jar}")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$(dirname "$0")/Exits.tla" "$tmp/"
cd "$tmp"

check() {
    local policy=$1 outcomes=$2 expect=$3 status=0
    cat > Exits.cfg <<EOF
SPECIFICATION Spec
CONSTANTS GuardAll = $policy
          Results = $outcomes
PROPERTY Progress
EOF
    echo "GuardAll=$policy Results=$outcomes"
    java -Xmx96m -XX:+UseParallelGC -cp "$jar" tlc2.TLC -workers 1 -cleanup Exits > run.log 2>&1 || status=$?
    cat run.log
    if [[ $expect == progress ]]; then
        [[ $status == 0 ]]
        grep -q 'No error has been found' run.log
    else
        [[ $status != 0 ]]
        grep -q 'Error: Deadlock reached' run.log
        sed -n '/^State 3:/,$p' run.log > last
        for field in "result = \"$expect\"" 'phase = "waiting"' 'wait = "sync"' 'site = "loop"' 'pending = {1, 2}'; do
            grep -Fq "$field" last
        done
    fi
}

check TRUE '{"success", "exception", "cancelled"}' progress
check FALSE '{"success"}' progress
check FALSE '{"exception"}' exception
check FALSE '{"cancelled"}' cancelled
