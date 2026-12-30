[Server RC2](../../) / [Interoperability](../) / [#445](https://github.com/davidfowl/wirelab/issues/445)

# Can three clients read the same seven origins?

**Yes.** On 30 December 2026 all 595 origin cases and 627 client checks
passed, including 126 early EOF controls. The 24 [input hashes](SHA256SUMS)
matched before and after the run. The [205-line report](../../../819e2e5d/interop/boundary.txt)
is shared with RC1. The two summaries differed only in local paths printed
on the first three lines. Matching summaries do not imply identical
response bytes across builds.

The server check sends requests to the three published RC2 store binaries
and four reference servers. The client check captures the responses and
feeds the same bytes to each of three clients built from RC2 source. This
separates what the server sent from how a particular client reads it.

| Origin | Store cases | Trailer policy on the offer tests | Complete replays per client | Early EOF per client |
|---|---:|---|---:|---:|
| Kestrel | 85 | Never | 23 | 0 |
| Go | 85 | Always | 23 | 9 |
| Node | 85 | Always | 29 | 9 |
| nginx | 85 | Always | 23 | 9 |
| C# | 85 | When offered | 23 | 5 |
| Blood | 85 | When offered | 23 | 5 |
| Native Rattle | 85 | When offered | 23 | 5 |

Each origin ran 35 PUT and GET cases, four pipelines including two with
100 Continue, two replacements, three bodyless responses, 12 length
cases, two empty uploads, two repeated-field cases, five trailer cases,
four offer pairs from TLC and 16 eight-request histories from Lean.
The [store policy](../../../../../comparison/boundary/#current-store-policy)
requires each WireLab server to reject one extension PUT
with 400, close the connection and return 404 on a fresh GET.
The reference servers accept the same PUT. We cannot tell whether nginx
delivered request trailers to the application.

Each client read 12 length pipelines, two ordered-field pipelines and
nine section replays per origin. Node's chunked 205 adds six write
schedules. TCP can combine those writes. Each early EOF control requires
the client to reject an incomplete response. The clients connected to
a replay process on loopback. [Direct pairs](../../) and [live proxies](../)
are separate checks. The deployment path remains open.

## Reproduce

Use a clean tree of [75667cb5](https://github.com/davidfowl/wirelab/tree/75667cb571a8f8fa99d47833510e2714583e484d).
Install the [recorded tools](../../../819e2e5d/interop/toolchains.txt).
Set `TLC_JAR` to the matching jar and `feed` to the local .NET package source.
Keep the complete Blood workspace. The [reference build commands](../../../819e2e5d/interop/BUILD.md)
cover Kestrel, Go and nginx. We reused those binaries and the Node adapter
after checking their hashes.

Copy the [workflow artifacts](../#inputs-and-scope) for
`comparison/boundary/csharp/bin/Release/net11.0`,
`comparison/boundary/blood/store` and `src/rattle/bazel-bin/store`.
Restore executable permissions. In a separate native Rattle build of
the same revision, produce `store` and `wire`. Use its `store.verdict`,
`wire` and `wire.verdict` alongside the published store. We used the
[same compiler and cached dependencies](../#inputs-and-scope) as the proxy run.
The C# replay program compiles the library sources directly.

Set `record` to the absolute path to this directory in the evidence checkout.
Run from the RC2 tree. The [manifest](SHA256SUMS) identifies these exact
inputs. A rebuild at a different path can change a digest.

```bash
set -eu
export DOTNET_PROCESSOR_COUNT=2 RATTLE_EXE=src/rattle/bazel-bin/wire
rev=75667cb571a8f8fa99d47833510e2714583e484d
dotnet build src/csharp -c Release -v:q --disable-build-servers \
    -p:UseAppHost=false -p:SourceRevisionId="$rev" -p:RestoreSources="$feed" \
    -p:PathMap="$PWD=/_/wirelab"
(cd src/blood && blood check && blood lint && blood build -o wire)
for app in store wire; do
    cmp "src/rattle/bazel-bin/$app" "src/rattle/bazel-bin/$app.verdict"
done
sha256sum --quiet -c "$record/SHA256SUMS"
out=$(mktemp -d)
python3 -B tools/netns.py python3 -Bu comparison/boundary/run.py \
    --go-origin "$PWD/peers/go-origin" --nginx "$PWD/peers/nginx/objs/nginx" \
    --include-libraries --histories --offers --replay-clients > "$out/boundary.txt" 2>&1
sha256sum --quiet -c "$record/SHA256SUMS"
sed -E '1,2s/ \[.*\]$//;3s|^.*/peers/go-origin:|peers/go-origin:|' \
    "$out/boundary.txt" > "$out/normalized.txt"
cmp "$out/normalized.txt" "$record/../../../819e2e5d/interop/boundary.txt"
```

The final comparison checks the saved observations, including every
origin and client row. Inspect any difference separately. Header order
and the specific trace TLC reports can vary without failing the live
checks. The run rejected Lean's lost replacement and TLC's sticky offer,
copied promise and stalled relay controls.
