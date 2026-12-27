# Can the second owner start while the first is still away?

[Lead.tla](Lead.tla) starts at the first ordinary handoff in the
[disposable watcher](../build.py). Two distinct eligible returners
have old enough connections, empty heads and no upload. Both see
one queued peer. No accept intervenes. The listener stays full unless
vacancy, shutdown or handback overrides a held grant.

Run from the repository root with pinned TLC 2.19.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B -m bench.blood.drain_overlap.model.model
```

The first worker stays off the table for at least 35 ms. It may
return an ordinary seat, claim and then publish a drain, or remain
away. The second report arrives at 5 or 35 ms. Joining holds it
for up to 750 ms. Its own deadline is later. Read the marked seat
before relying on a claim or visible drain, both when joining and
when granting. Publication can occur between these observations.

TLC checked 346 distinct states. Without an override, the second
owner cannot be released during the marker window while its predecessor
is off the table or visibly draining. A failed join counts as release
because that report can run as ordinary work. The runner also requires
the following counterexamples and witnesses.

| Variation | Reachable schedule |
| --- | --- |
| No first marker | At 5 ms the second report sees no drain and runs unprotected. |
| Sample claim before seat at join | At 35 ms read no claim, publish the closing seat, see the seat present and miss the drain with the stale claim. |
| Read drain before seat at grant | At 35 ms read no drain, publish, then see the seat present and release. |
| Corrected orders | Release with the first worker still absent at 100 ms or at its shorter 60 ms deadline. |
| Visible drain | A drain published at 35 ms can defer release to 135 ms. |
| Treat readiness as a count | Two positive polls exceed the one actual waiter. Neither observation reserves a peer. |

Logical time advances between checks. The model samples a few wake
times and combines the claim and drain lookup after the seat read.
Before marker expiry a still absent worker already blocks release.
Assume no slot reuse, no competing drain or work above this pair and
no claim expiry during a visible drain. Weak fairness excludes endless
stuttering, so the release decision eventually occurs. This does not
establish scheduler delay, worker completion, reply-time eligibility,
or a client deadline.
