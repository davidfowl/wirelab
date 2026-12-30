[Server RC2](../) / [Interoperability](https://github.com/davidfowl/wirelab/issues/8)

# Can all nine pairs switch protocols behind a proxy?

**Yes, when the client waits for the expected echo.** On 30 December 2026
each client reached each server through Go and nginx three times. All 54
exchanges echoed all 262,171 bytes after Upgrade. Closing the sending
side immediately after writing gave different results.

| Proxy | Wait for the whole echo | Early FIN, RC2 | [Early FIN, RC1](../../819e2e5d/interop/upgrade.csv) |
|---|---:|---:|---:|
| Go | 27/27 | 18/18 | 18/18 |
| nginx | 27/27 | 2/18 | 3/18 |

[All 90 observations](upgrade.csv) include the finish mode. Rattle counts
the full echo internally, leaving two clients in the early-FIN column.
The [Upgrade driver](../../../../comparison/upgrade/run.py) requires
responses in order on one client connection, verifies all counted bytes
and checks that any partial echo is an exact prefix. Its [independent
control](after-fin.txt) waits for EOF at the origin before writing two
bytes. The client received both through Go and neither through nginx.

The same [half-close limitation](../../../../spec/UPGRADE-RELAY.md)
appears on both candidates. A difference of one complete response in
18 attempts does not identify a regression. For a protocol that requires
a reply, use its application completion rule before closing the send side.

The [33 nginx CONNECT outcomes](connect.csv) matched the [original
expectations](../../../../comparison/connect/results.csv) byte for byte.
The three strict clients declined a closing 200. In compatibility mode
each client completed the tunnel through each origin and verified the
successor. Expected 403 and unavailable-origin 502 outcomes are included
in the 33 checks.

See the [seven-origin matrix](origins/) for the separate store and client replay results.

## Inputs and scope

The three ZIP digests came from [release build 52603273178](https://github.com/davidfowl/wirelab/actions/runs/52603273178).
Each archive's JSON matched its checked-in record. All 24 extracted build
outputs matched their recorded hashes. The proxy comparison runs only the
examples and library checks. [The input manifest](SHA256SUMS) covers
those files, two proxies and two independent verdict files.

| Artifact ID | Language | ZIP SHA-256 |
|---|---|---|
| 18180615012 | [.NET](../dotnet.json) | `798ba3c93b4442378c9ec9686bbe6208e08e4cd8fee2a2e37a6ca2ca59433752` |
| 18180434583 | [Rattle](../rattle.json) | `98bf27f85b2d13985ec19d6592382582960197474d0c8cfa38cd0823ec2414c7` |
| 18178628319 | [Blood](../blood.json) | `e5e9b2dc08cc8b03611d4842c8507ccf88775717b6d4c5a93461469ed8697030` |

The archives contain the Rattle executables. The drivers also require
their `.verdict` files. We generated those separately from RC2 source
with Bazel 9.3.1's action graph, using cached compiler, standard library
and unchanged library dependencies. We ran Interface, Bodies, Contracts,
Theorem and Typing for `http11`, then Bodies, Theorem, Verdict and Publish
for `hello` and `handler_checks`. The compiler SHA-256 was
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.
This checks the two binaries against a separate compilation with shared
dependencies. The workflow archives were the programs under test.

The comparison ran on Linux x86-64 with Python 3.12.14, .NET 11.0.1
and `DOTNET_PROCESSOR_COUNT=2`. The Go 1.27.5 reverse proxy and
nginx 1.31.12 executables matched the [RC1 manifest](../../819e2e5d/interop/SHA256SUMS).
We used only private loopback networks. These runs cannot establish the
behavior of a deployed proxy chain.

## Reproduce

Use a checkout of [the full RC2 revision](https://github.com/davidfowl/wirelab/tree/75667cb571a8f8fa99d47833510e2714583e484d)
with its build tools. Set `check` to the absolute path to [check.py](check.py)
in this evidence checkout. Download each artifact into a separate
directory, verify the ZIP digests above, then copy the contents under
`tests/library`, `examples` and `src/rattle/bazel-bin` into the corresponding
directories of the RC2 checkout. Restore execute permission on Linux.
Supply both native verdict files from a separate RC2 build in
`src/rattle/bazel-bin`. The [RC1 build instructions](../../819e2e5d/interop/BUILD.md)
describe the proxy builds. Place their matching binaries at the paths
below. The input check requires exactly the recorded hashes.

```bash
set -eu
source env.sh
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
python3 -B "$check" --inputs . > "$out/SHA256SUMS"
nginx=$PWD/peers/nginx/objs/nginx
python3 -B tools/netns.py python3 -Bu -m comparison.connect.run \
    --nginx "$nginx" > "$out/connect.csv"
sha256sum --quiet -c "$out/SHA256SUMS"
python3 -B tools/netns.py python3 -Bu -m comparison.upgrade.run \
    --nginx "$nginx" --go-proxy "$PWD/peers/go-proxy" --trials 3 \
    > "$out/upgrade.csv" 2> "$out/upgrade.log"
sha256sum --quiet -c "$out/SHA256SUMS"
python3 -B "$check" --results "$out"
```

Run `python3 -B "$check"` with no arguments to check the saved CSV files.
It rejects missing or duplicate combinations, incorrect counted lengths
and changed CONNECT outcomes. The live drivers also compare echoed bytes
and the order of requests. The CSV files alone cannot establish those.
