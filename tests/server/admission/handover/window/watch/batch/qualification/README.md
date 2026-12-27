# Can the refill watcher pass the public Blood checks?

**Update after #291.** The [trial with parked uploads and replies](parked/)
missed one admission deadline and lost two reused requests. The public
results below apply to the earlier revision. The candidate remains
outside the shipping listener.

## Expected behavior before the run

RFC 9112 §9.5 permits asynchronous close. Our stricter [local policy](../../../../../../../../spec/CONNECTIONS.md)
requires progress without cutting a busy request. Preserve the existing
one-second admission and no-loss checks. The [candidate](../build.py)
changes retirement and refill on a full listener. Its 600 ms protection
after a handover and its 64-attempt ceiling must coexist with all ordinary
public listener behavior.

Check the actual example, store and public adapter in a disposable
copy. Require the whole portable servers-only run to pass. Keep
capacity tests with eight explicit places, then separately test
the default 512 connections with eight workers. A complete response
and another request on the same socket establish progress and reuse.
A completed handshake alone says nothing about availability.
Keep every failure and separate an unchanged-policy failure from a
failure introduced by the candidate. Keep deliberately altered builds
out of the ordinary results.

## What passed?

The candidate passed all six required [portable server profiles](servers.json)
on Linux x86-64 with Blood 0.0.19 and Python 3.12.14. The manifest
reported 374 schedules across server, storage, stream, admission, pressure
and shutdown. It separately recorded 3,486 server handoffs and 48 request
body schedules. Five profiles remain untested in this mode, including EOF.
This does not qualify the client.

[Public checks](public.txt) used ordinary builds of the example, shared
store and adapter on `4ad15359`. The watcher matched the earlier
[departure trial](../departures/) byte for byte (SHA-256
`e5cdfa59cc138de50c4482c6906afa2f3b07a6315942378e28789d6ece11996e`).
The first attempt omitted the workspace declaration and could not resolve
the package. The example then built in a smaller workspace. Its lint run reported
three unwired exports. Including all workspace members resolved those
warnings in the adapter builds. Lint still advises renaming a shadowed
`limit` in the candidate. The first native test run had one
`std.sys.IoError` in the pool cancellation test inside the network
sandbox. With loopback available, 29 tests passed, first with 17 cached,
then all 29 with verdict caching disabled.

| Public example | Outcome |
|---|---|
| Default of 512, one free | All 511 peers reused their connections after an independent GET on each of three fresh processes |
| 512 idle | The newcomer got a complete reply in 61.01 ms after GETs and 51.12 ms after silence |
| 511 partial heads and one idle | Each partial request finished. EOF at 236.07 ms, waiter reply in 235.80 ms |
| 513 places, test expecting 512 | Free-place test passed. Saturation check detected zero retirements |
| Explicit eight places | All eight busy clients finished, slowest queued reply 165 ms. Descriptor delta zero after 400 waits and 160 connections |

The [public driver](public.py) leaves the 512 limit implicit. The earlier
eight-slot isolation check forces the worker and connection limits to
coincide. Do not attempt to hold 512 simultaneous body readers while
waiting for a 100 response from every one. Eight slow bodies can occupy
all workers on this revision. That work belongs to
[#291](https://github.com/davidfowl/wirelab/issues/291). In contrast,
the 160-head test passed. Its 1,029 ms elapsed from the first connection
includes opening and sending the other partial heads. It cannot measure
the fresh GET alone. These runs shared a CPU quota with other builds.

Reviewer `root` rebuilt the example independently at `2ef10b17`.
All three 511-client reuse trials passed. The two full-idle times were
163.85 and 56.52 ms. With 511 partial heads the waiter got a reply in
196.44 ms. The eight-slot run passed. The reviewer also replayed eight
tests and 28 Lean decisions at
`f23da044`. Using the same independently built example with the
513-place control again exposed zero retirements. The reviewer noted
that the default saturation checks alone permit 64 closures for one waiter at 512 slots.
The [separate departure replay](../departures/) checks actual closures.

## What would break on integration?

Two targets of the [idle changes](../../../../../../../../evidence/check-idle-slots.py)
moved. The old queue condition occurs twice. The old batch share is
gone. The [disposable control builder](controls.py) removes both queue
guards in the no-waiter case. The excessive-close case uses the
original batch loop with its full-table fault and the bounded wait.
Raising only the budget would still stop after a single refill.
The shipping checker remains unchanged.

All seven altered idle builds and all five handover changes were
[caught](controls.txt). The early retirement ran at 67.80 ms and
the disabled retirement delayed a reply to 9.45 s. Ignoring demand
closed a peer with no waiter. The batch closed eight for one arrival.
Treating a partial request as idle delayed service to ten seconds.
An unclosed poller left 122 extra descriptors. The shortest-wait
change and the handover changes failed their original checks.

The [original poll check](../../test_watch.py) also failed when it tried
to patch a watcher already using the new time sample. The builder now
keeps a digest-checked preimage in the disposable tree. Verify both
historical wait variants against it. Separately compare the installed
candidate to the complete transformation and check the original poll.
[Controls](test_controls.py) corrupt the preimage, omit the transformation
and bypass the poll. All three changes must fail. The initial disposable
fixture omitted the bench helper and its first mutation test imported
the wrong probe. After both fixes all 42 targeted tests passed.

Do not copy the generated watcher alone into the live server. First agree
with #270 and #291 on the accepting and parking paths. Review the eligible
states again after any new body parking. Update the live idle changes,
the historical build inputs, the listener policy and architecture
together. Rerun the full project server checks before shipping.
[#303](https://github.com/davidfowl/wirelab/issues/303) remains open.

## Reproduce

Start from the repository root. The host denied `unshare`. The captured
runs used private loopback with ports 18097, 18107 and 18126 reserved.
On such a host omit the namespace wrapper after coordinating those ports.
These are bounded functional runs. The altered builds take several minutes.

```sh
source env.sh
m=tests.server.admission.handover.window.watch
q=$m.batch.qualification
out=$(mktemp -d)
python -B -m unittest "$m.test_watch" "$q.test_controls"
python -B -m "$q.build" "$out/candidate"
python -B -m "$q.controls" "$out/candidate"
cd "$out/candidate"
python tools/netns.py bash -c 'cd src/blood && BLOOD_NO_VERDICT_CACHE=1 blood test --engine native'
python tools/netns.py python conformance/suite.py conformance/project.json --servers-only Blood > "$out/servers.json"
for which in defaults extra isolated overlapping
do
  python tools/netns.py python -B -u -m "$q.public" "$which"
done
for which in idle_slots quiet_connections slow_heads consumers handlers boundaries startup address_limit teardown
do
  python tools/netns.py python -B -u -m "tests.library.$which" blood
done
python tools/netns.py python -B -u -m tests.server.admission.handover.check blood --controls
python tools/netns.py python -B -u evidence/check-idle-slots.py blood
```
