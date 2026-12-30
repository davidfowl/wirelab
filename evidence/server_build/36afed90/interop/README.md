[Server RC3](../) / [Nine library pairings #456](https://github.com/davidfowl/wirelab/issues/456)

# When can the client close its sending side?

**Wait for the application reply.** Each of the three clients received
all 262,171 bytes from each of the three servers in every counted trial
through both proxies. Closing the sending side immediately after writing
sometimes cut the echo short through nginx. Every short echo matched a
prefix of the expected bytes.

| Proxy | Full echo when counted | Full echo with early FIN | Origin writes two bytes after EOF |
|---|---:|---:|---|
| Go 1.27.5 | 27/27 | 18/18 | Both received |
| nginx 1.31.12 | 27/27 | 5/18 | Neither received |

The [90 observations](upgrade.csv) include three trials per pair and
proxy. Native Rattle always counts the echo, so only C# and Blood sent
an early FIN. The [two-byte control](after-fin.txt) waits for origin
EOF before replying. The [same limitation on RC2](../../75667cb5/interop/)
appeared in a different fraction of attempts. The count alone cannot
show that the relay improved. Keep the [application completion rule](../../../../spec/UPGRADE-RELAY.md).

## What else crossed the connection?

* [Direct uploads](trailers.txt) passed on all nine pairs with zero,
  one and three trailers. The server reported the expected count and
  each subsequent GET received 204. Separately, each client passed 16
  trailer section cases, one early reply and 11 refused announcements
  against the scripted peer.
* [All 33 nginx CONNECT results](connect.csv) matched the [recorded
  expectations](../../../../comparison/connect/results.csv). Three wire
  observations saw a closing 200 after two persistent responses. Strict
  mode declined all nine tunnels. Compatibility mode checked HEAD,
  echo and the next GET on all nine. Nine denials and three unavailable
  origins were refused as expected.

## Reproduce on the same files

We used Linux x86-64, Python 3.12.14, .NET 11.0.1 and private loopback.
Start with [36afed90](https://github.com/davidfowl/wirelab/tree/36afed90a746b7d270e275e4166d9ff14231e6fb).
After [verifying both builds](../), place the first set of files from
each ZIP at the paths in [SHA256SUMS](SHA256SUMS). Restore execute
permission to the native programs. Use the separate archived Rattle
verdict files. We reused both [RC2 proxy binaries](../../75667cb5/interop/SHA256SUMS).
The manifest covers all 30 first-build outputs and both proxies.
Only the examples and library checks ran. We used the archived library
checks as clients. Codex reviewer `rc3_pairs_review` checked those
dependencies in source.

Set `record` to this evidence directory's absolute path. Run in a clean
candidate checkout. The [CSV checker](../../75667cb5/interop/check.py)
uses the same expectations for both revisions in results mode.

```bash
set -eu
source env.sh
export DOTNET_PROCESSOR_COUNT=2
unset BLOOD_CHECKS BLOOD_EXAMPLE RATTLE_EXAMPLE RUST_CHECKS RATTLE_EXE PYTHONOPTIMIZE PYTHONPATH
out=$(mktemp -d)
nginx="$PWD/peers/nginx/objs/nginx"
sha256sum --quiet -c "$record/SHA256SUMS"
python3 -B tools/netns.py python3 -Bu -m tests.library.upload_trailers > "$out/trailers.txt"
diff "$record/trailers.txt" "$out/trailers.txt"
sha256sum --quiet -c "$record/SHA256SUMS"
python3 -B tools/netns.py python3 -Bu -m comparison.connect.run --nginx "$nginx" > "$out/connect.csv"
sha256sum --quiet -c "$record/SHA256SUMS"
python3 -B tools/netns.py python3 -Bu -m comparison.upgrade.run \
    --nginx "$nginx" --go-proxy "$PWD/peers/go-proxy" --trials 3 \
    > "$out/upgrade.csv" 2> "$out/upgrade.log"
sha256sum --quiet -c "$record/SHA256SUMS"
python3 -B evidence/server_build/75667cb5/interop/check.py --results "$out"
```

The live drivers check byte order and content. A saved length alone
cannot establish either. This covers the named exchanges on loopback.
[Interoperability #8](https://github.com/davidfowl/wirelab/issues/8)
still needs the actual deployment path on these artifacts. Standalone client applications remain outside this check.

## Do the stores agree with the reference servers?

**All 255 RC3 cases passed** on 30 December 2026. The [same driver](../../../../comparison/boundary/run.py)
expects some differences. For example, the client can offer to receive
trailers on the first GET and omit the offer on the second. Each WireLab
store sent trailers only on the first reply. A connection-wide decision
would have given the wrong result on the second GET.

| Origin | Source of observations | Extension PUT | Response trailers on the offer tests | HEAD and 205 framing in the length tests |
|---|---|---|---|---|
| C#, Blood, native Rattle | RC3 archives, 85 cases each | 400, close, fresh GET 404 | Only when offered | Length, length |
| Kestrel | Saved | 201 | Never | Length, length |
| Go | Saved | 201 | Always | Length, length |
| Node | Saved | 201 | Always | No length, chunked |
| nginx | Saved | 201 | Always | Length, length |

The extension refusal is [local policy](../../../../comparison/boundary/#current-store-policy).
Each accepted PUT returned 201 and the following GET returned the three
expected bytes. Request trailer delivery inside nginx remains unobserved.

Each store ran 35 PUT cases, four pipelines, two replacements, three
bodyless replies, 12 length cases, two empty uploads, two repeated-field
cases, five trailer cases, four offer pairs and 16 eight-request histories.
Lean rejected retaining the old value after replacement. TLC rejected
carrying an offer to the next request, copying a promise and stalling
the relay. These controls check the models used to generate examples.
The server runs check only the emitted cases.

For [#457](https://github.com/davidfowl/wirelab/issues/457) we checked that
the driver, its request helpers, Lean models and TLC inputs were unchanged
since [RC2](../../75667cb5/interop/origins/). The eight reference files
matched [their hashes](../../75667cb5/interop/origins/SHA256SUMS).
We reused the [recorded observations](../../819e2e5d/interop/boundary.txt)
for those four servers. Only the three candidate stores ran live.
Client replays and deployed intermediaries are separate checks.

### Repeat the server comparison

Use the first archived files as above, the [pinned tools](../../819e2e5d/interop/toolchains.txt)
and the matching `TLC_JAR`. Set `record` as above. The nine files include
the separate Rattle verdict. The first two output lines omit local runtime
paths. The resulting 67 lines matched the earlier report after selecting
the model results and the three stores and excluding the client replays.
Their SHA-256 was `b2ed33b78ffd4cc7bc91fced4b151f4f46f4ea4d0b681b61e56e043dd86c0966`.
The summary cannot show identical response bytes across revisions.

```bash
set -eu
source env.sh
export DOTNET_PROCESSOR_COUNT=2 TLC_JAR
out=$(mktemp -d)
grep -E '  (comparison/boundary/|src/rattle/bazel-bin/store)' "$record/SHA256SUMS" > "$out/stores"
test "$(wc -l < "$out/stores")" = 9
sha256sum --quiet -c "$out/stores"
cmp src/rattle/bazel-bin/store src/rattle/bazel-bin/store.verdict
python3 -B tools/netns.py python3 -Bu comparison/boundary/run.py \
    --libraries-only --histories --offers > "$out/raw" 2>&1
sha256sum --quiet -c "$out/stores"
sed -E '1,2s/ \[.*\]$//' "$out/raw" > "$out/observed"
awk 'NR <= 2 || (NR >= 6 && NR <= 13) || (/^(C#|Blood|Rattle) / && !/ client$|section replays/)' \
    "$record/../../819e2e5d/interop/boundary.txt" > "$out/expected"
diff -u "$out/expected" "$out/observed"
```

Inspect any difference. A different trace to the same TLC violation
or a change in field order can change the report without failing a case.
