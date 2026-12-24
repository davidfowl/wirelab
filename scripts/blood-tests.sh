#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
commit=$(awk -F'"' '/commit:/ {print $2; exit}' comparison/blood-http/package.lock)
dest=$root/scratch/upstream-$commit
mkdir -p "$dest"
for repo in "$XDG_CACHE_HOME"/blood/pkgs/git/*.git; do
    if git -C "$repo" cat-file -e "$commit^{commit}" 2>/dev/null; then
        git -C "$repo" archive "$commit" pkg/{http,schedule,tls,verify} | tar -x -C "$dest"
        break
    fi
done
cd "$dest"
test -f pkg/http/package.blood
echo 'Workspace { members: ["pkg/http","pkg/tls","pkg/tls/io","pkg/schedule","pkg/verify"] }' > workspace.blood
blood test -k '101 upgrade detach' pkg/http/reactor_stream_tests.blood
blood test pkg/http/{conn,chunked,response,pipe,encode}_tests.blood
blood test -k 'Host' pkg/http/http_tests.blood
