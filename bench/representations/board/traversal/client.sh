#!/usr/bin/env bash
# Extend the pinned board driver in an export without changing its checks.
set -eu
out=${1:?output directory}
git show e204023f0d454caf4c837131e8221ba40da8bed7:bench/representations/board/main.go > "$out/main.go"
sed -i '
/case "mixed":/i\
    case "revalidate":\
        for range 8 { reads = append(reads, "304") }
s/method, key+1, headers, data/method, key+1, before+headers+after, data/
' "$out/main.go"
grep -Fq 'before+headers+after' "$out/main.go"
cat >> "$out/main.go" <<'GO'

// Host stays first. Set up the inert fields once before warmup.
var before, after string

func init() {
    switch os.Getenv("BOARD_LAYOUT") {
    case "short":
    case "medium":
        before = strings.Repeat("X-Extra: x\r\n", 12)
    case "late":
        before = strings.Repeat("X-Extra: x\r\n", 60)
    case "early":
        after = strings.Repeat("X-Extra: x\r\n", 60)
    default:
        panic("unknown field layout")
    }
}
GO
gofmt -w "$out/main.go"
go vet "$out/main.go"
go build -trimpath -o "$out/client" "$out/main.go"
cp bench/representations/board/traversal/fields_test.go.in "$out/fields_test.go"
go test -c -o "$out/test-layout" "$out/main.go" "$out/fields_test.go"
for layout in short medium early late; do
    BOARD_LAYOUT=$layout "$out/test-layout"
done
