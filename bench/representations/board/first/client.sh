#!/usr/bin/env bash
# Add one read pattern to the checked client in a private export.
set -eu
out=${1:?output directory}
git show 4884ec8d7ea6aa1abee43e13a3ea419abcecc18f:bench/representations/board/main.go > "$out/main.go"
sed -i '/case "mixed":/i\
    case "revalidate":\
        for range 8 { reads = append(reads, "304") }' "$out/main.go"
gofmt -w "$out/main.go"
go vet "$out/main.go"
go build -trimpath -o "$out/client" "$out/main.go"
