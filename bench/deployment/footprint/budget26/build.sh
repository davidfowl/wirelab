#!/usr/bin/env bash
set -euo pipefail
umask 077
out=$(realpath "$1")
variant=$2
case "$variant" in stock|projected|library|combined) ;; *) exit 2 ;; esac
rev=1e3bb3f810a590e56a7f402f197520c4536a6214
d=bench/deployment/footprint
app=comparison/boundary/csharp
if [[ $variant == stock ]]; then
    python -B -m bench.deployment.smallest.client "$out/load"
    go build -trimpath -o "$out/active" bench/scale/active/main.go
fi
for kind in ordinary probe; do
    dir="$out/$variant-$kind"
    mkdir "$dir" "$dir/tree"
    git archive "$rev" global.json Directory.Build.props src/csharp "$app" | tar -xC "$dir/tree"
    if [[ $kind == probe ]]; then
        (cd "$dir/tree" && git apply -) < "$d/counters.patch"
        python -B -m bench.deployment.footprint.budget26.config "$dir/tree"
    fi
    if [[ $variant == projected || $variant == combined ]]; then
        python -B -m bench.deployment.footprint.projected_store.edit "$dir/tree"
    fi
    if [[ $variant == library || $variant == combined ]]; then
        python -B -m bench.deployment.footprint.first_fill.writer.edit "$dir/tree"
    fi
    publish=(dotnet publish "$dir/tree/$app" -c Release --disable-build-servers "-p:PathMap=$dir/tree=/src")
    if [[ $variant-$kind == stock-ordinary ]]; then
        "${publish[@]}" -o "$out/jit"
    fi
    "${publish[@]}" -r linux-x64 --self-contained -p:PublishAot=true \
        -p:InvariantGlobalization=true -p:CppCompilerAndLinker=g++ \
        -p:ServerGarbageCollection=true -o "$dir/app"
    cp "$dir/tree/$app/bin/Release/net11.0/linux-x64/"Http11.{dll,pdb} "$dir/"
done
cmp "$out/$variant-ordinary/Http11.dll" "$out/$variant-probe/Http11.dll"
