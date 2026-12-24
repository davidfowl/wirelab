#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p ../../comparisons
list=sources.lock
checkout() {
    local repo=$1 tree=$2 revision=$3 dir="../../comparisons/${1##*/}"
    if [[ ! -d "$dir/.git" ]]; then
        git clone --no-checkout --filter=blob:none --depth 1 "https://github.com/$repo.git" "$dir"
    fi
    if [[ $revision == HEAD ]]; then revision=$(git -C "$dir" rev-parse HEAD); fi
    if ! git -C "$dir" cat-file -e "$revision^{commit}"; then
        git -C "$dir" fetch --depth 1 origin "$revision"
    fi
    local -a paths
    IFS=, read -r -a paths <<< "$tree"
    git -C "$dir" sparse-checkout set "${paths[@]}"
    git -C "$dir" checkout --detach "$revision"
    echo "$repo $tree $revision"
}
test -s "$list"
while read -r repo tree revision; do checkout "$repo" "$tree" "$revision"; done < "$list"
