[Connection progress](../../../../spec/CONNECTIONS.md) / [#167](https://github.com/davidfowl/wirelab/issues/167)

# Does the first byte keep the origin connection busy?

**Only if the origin sees it.** The [split driver in #165](https://github.com/davidfowl/wirelab/issues/165) completed every measured request. It sent the next request's first byte directly to the server. Here we give that byte to a relay and change only what the relay sends upstream.

## Follow one connection

A downstream client sends a GET for `/` immediately followed by `G`. It receives a complete 200 with `Hello World!`. Later it finishes the second GET for `/second`. That path returns 404 with `Not found`, so delivering the first reply twice fails the check. Both requests share one downstream TCP connection throughout.

The [fixture](run.py) keeps all other listener slots occupied. Each has already returned 200 and received a partial second request. Another client now connects and requests a closing 200. The two successful histories have different orders.

| Observation | Hold the G at the relay | Send the G with the first GET |
|---|---|---|
| Old upstream | The relay observes EOF | No data or EOF observed on this socket or the waiter for 300 ms after the waiter sends |
| Waiter | Verify its 200 and EOF before releasing the suffix | Read its 200 and EOF after the second downstream response |
| Second GET | Send it once in full on a new connection | Send only the suffix on the original connection |
| Downstream | Verify 404, exact body and EOF | Verify 404, exact body and EOF |
| Other connections | Finish every held request and verify 200 and EOF | Same |

The fresh connection is possible because the relay has sent **none** of the second GET upstream. The stale control deliberately attempts that write on the retired connection instead. On both servers sendall returned normally, then the read produced EOF. No second status arrived. No request is retried. This is a scripted transport experiment with fixed messages, not a general proxy implementation. RFC 9112 [§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) and [§9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) cover persistence and closing. The capacity, eviction rules and test thresholds are local policy.

## What ran

Both examples used the sources at fbca92d. Each row gives milliseconds from starting the waiting client's connection attempt through verifying its reply. These are single schedules. The forward case deliberately delays **reading** that reply. The time of acceptance is unknown.

| Public example | Held slots | Hold | Forward | Stale |
|---|---:|---:|---:|---:|
| [.NET 11](csharp.json) | 127 of 128 | 114.513 | 305.973 | 106.346 |
| [Blood](blood.json) | 7 of 8 | 100.360 | 302.442 | 102.573 |

Native Rattle still needs a verified compiler and listener capture. The runner checks the native target against its verdict and does not use the compatibility build. Each capture includes binary hashes, monotonic timestamps in ns and hex data for the observed requests and responses. The live driver checks every held connection before emitting the final count. Replay trusts that count and the observations of silence and EOF.

The one-second idle admission limit applies to the held and stale cases. The interval from first upstream send attempt to observed EOF must be at least 100 ms for Blood and Rattle. For C# the lower bound is [99,000,001 ns](../busy_gap/report.py) because the server truncates millisecond timestamps. That interval only bounds the server's idle time from above. The forward observation covers a finite quiet window and cannot show that the watcher ran. The driver exercises one specific segmentation. A write can be split by TCP.

At 679a35c reviewer `measure` independently built both examples and repeated all six live schedules, Lean and TLC. The reviewer also found that replay accepted LF-only heads and exactly 99 ms on C#. Two regression tests now check those cases. The stricter replay accepts both independently collected traces.

## Compare specification and trace

[PrefixRelay.tla](PrefixRelay.tla) abstracts the pinned slots away. It has one reusable slot, two downstream requests, one relay, one waiter and a single pressure scan after eligibility. It assumes reliable ordered delivery on live connections, no expiration of a partial head during the exercise and weak fairness of the combined work action. Only finitely many actions can advance each history. It models no wall time.

The [TLC runner](model.py) explored 33 distinct states. It checks progress, request and reply order, protection of a prefix received upstream and absence of repeated attempts. To obtain a terminating trace per policy, it asks TLC to refute the claim that completion is unreachable. It projects each trace onto observable events and compares their order with both TCP captures. Sending a response and observing it are distinct. The runner cannot reconstruct hidden worker events from the wire.

* A downstream prefix alone fails to prevent retirement at the scan. The held TCP case reproduces the subsequent EOF.
* Retiring an active origin fails the protection check. Trying the stale connection after EOF fails at the second send.
* An extra attempted send can leave both parsed request and reply sequences unchanged. With the attempt invariant removed, all 24 reachable states of the altered forward model pass. Restoring it catches the duplicate. The [replay tests](test_replay.py) inject an extra send record and change timing, reply identity and individual fragments.

[Lean](Prefix.lean) proves the routing decision for arbitrary nonempty prefixes. A request must arrive intact on one stream. Merely concatenating the old and new streams would accept a lone G followed by a suffix on a different connection. [The bridge](proof.py) feeds the recorded request fragments into Lean and checks that this altered routing fails. It assumes successful ordered writes, accurate connection identification and a faithful record. No proof connects the server's parser or the operating system to these actions.

## Reproduce

From the repository root with Lean 4.19.0 and the pinned TLC jar at `../scratch/tla2tools.jar` or `TLC_JAR`:

```sh
source env.sh
pkg=tests.server.admission.prefix_relay
dir=tests/server/admission/prefix_relay
python -m unittest "$pkg.test_replay"
python -m "$pkg.run" --replay "$dir"/{blood,csharp}.json
python -m "$pkg.proof" "$dir"/{blood,csharp}.json
python -m "$pkg.model"
```

For fresh captures use SDK 11.0.101, Blood 0.0.19 and the native Rattle bootstrap. If the host denies network namespaces, coordinate exclusive use of ports 18096–18098 and omit the launcher.

```sh
dotnet build examples/csharp -c Release
(cd examples/blood && blood check && blood build -o hello)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello)
export RATTLE_EXAMPLE=src/rattle/bazel-bin/hello
work=$(mktemp -d)
for name in csharp blood rattle; do
  python tools/netns.py python -m "$pkg.run" --capture "$name" --keep "$work/$name.json"
done
python -m "$pkg.run" --replay "$work"/*.json
python -m "$pkg.proof" "$work"/*.json
```
