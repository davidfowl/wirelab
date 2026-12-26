#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../../.."
source env.sh
export DOTNET_PROCESSOR_COUNT=1 DOTNET_TieredCompilation=0
work=$(realpath -m "${1:?fresh output directory}")
mkdir -p "$work"
test ! -e "$work/current"
export TMPDIR="$work" DOTNET_CLI_HOME="$work/home" XDG_CACHE_HOME="$work/cache"
cp global.json Directory.Build.props "$work"
for kind in current literal; do
    src=$work/$kind
    mkdir -p "$src/Http11"
    cp src/csharp/*.cs "$src/"
    cp src/csharp/Http11/Http11.csproj "$here/Writer.cs" "$src/Http11/"
    sed -i '/<TargetFramework>/a\    <OutputType>Exe</OutputType>' "$src/Http11/Http11.csproj"
    if [[ $kind == literal ]]; then
        python3 - "$src/ResponseBuffer.cs" <<'PY'
import sys
from pathlib import Path
source = Path(sys.argv[1])
text = source.read_text()
start = text.index('            Append("HTTP/1.1 "u8);')
end = text.index('            // RFC 9110', start)
source.write_text(text[:start] + r'''            if (status == 200) Append("HTTP/1.1 200 OK\r\nDate: "u8);
            else
            {
                Append("HTTP/1.1 "u8);
                Number(status);
                Append(" \r\nDate: "u8);
            }
''' + text[end:])
PY
    fi
    taskset -c 3 dotnet build "$src/Http11" -c Release -o "$src/out" -m:1 \
        -p:UseSharedCompilation=false -p:AllowUnsafeBlocks=false
done
echo 'round,variant,order,case,iterations,size,wall_ticks,cpu_ticks,allocated' > "$work/results.csv"
for round in 1 2 3 4 5 6 7 8; do
    order=forward
    if (( round % 4 >= 2 )); then order=reverse; fi
    variants=(current literal)
    if (( round % 2 == 0 )); then variants=(literal current); fi
    for kind in "${variants[@]}"; do
        dll=$work/$kind/out/Http11.dll
        flock "$work/../timing.lock" taskset -c 4 dotnet "$dll" "$order" |
            sed "s/^/$round,$kind,$order,/" >> "$work/results.csv"
    done
done
for kind in current literal; do
    DOTNET_JitDisasm='Wire+ResponseBuffer:* Wire:SerializeEnvelope Wire:Run Wire:Content' \
    DOTNET_JitStdOutFile="$work/$kind.asm" \
        flock "$work/../timing.lock" taskset -c 4 dotnet "$work/$kind/out/Http11.dll" forward > /dev/null
done
