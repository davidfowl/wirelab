# Which waiting replies make room?

## Expectation before measuring

The [listener policy](../../../spec/CONNECTIONS.md#what-if-the-client-reads-slowly)
ends the oldest waiting replies first when their combined charge exceeds
128 MiB. A reply contains a 6 MiB body and a small envelope. Exactly 21
such replies fit. Under RFC 9112 §§6.3 and 9.3.2 an incomplete fixed
length response cannot be followed by the pipelined reply. A surviving
peer must get the exact bytes and the next response in order.

Use the ordinary stores with one worker to order each admission.
Read each head, then get a full small response on a fresh connection
within one second before starting the next large GET. Limit the client
receive buffer so each large response must wait. With 23 parked replies
expect only peers one and two to be cut off. Require the original 21
to survive in a separate run with no excess. A disposable newest-first
selection should pass below capacity but fail on the first victim above
capacity. Keep the existing eight-worker checks and their thresholds.

A second series exercises the charge itself. At 22 clients, three
4 MiB replies then nineteen 6 MiB replies fit with room to spare.
Adding the twentieth 6 MiB reply requires removing **two** 4 MiB
replies. After one removal the bodies alone total 128 MiB and the
encoded envelopes put the sum above the limit. A count-only limit or
charging only the bodies would miss this distinction.

**Exact boundary.** The first five schedules have the same predicted
outcomes for an incorrect 127 MiB body-only rule. To distinguish it,
take twenty 6 MiB replies and a final body of 8 MiB minus 21 heads
of 81 bytes. Check the total against the actual heads. At equality all
21 must finish. A single additional body byte must end only peer one.

## Reproduce with the measured sources

Run from the project root on Linux x64 with the repository toolchains,
Blood 0.0.19 and Rattle 3237c149. The driver uses IPv4 loopback and the
Linux TCP queue snapshot. Reserve the ports exclusively when network
namespaces are unavailable, as on the measurement host. These checks
move several GiB locally. Use them separately from the fast CI suite.

```bash
source env.sh
m=tests.server.slow_replies
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
python -B -m "$m.prepare" "$out/ordinary"
python -B -m "$m.prepare" "$out/newest" --newest
for variant in ordinary newest; do
    tree="$out/$variant"
    (cd "$tree/comparison/boundary/blood" && blood build -o store)
    (cd "$tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:store)
    cmp "$tree/src/rattle/bazel-bin/store"{,.verdict}
done
for language in blood rattle; do
    bin=comparison/boundary/blood/store
    if [[ $language == rattle ]]; then bin=src/rattle/bazel-bin/store; fi
    python tools/netns.py python -B -m "$m.check" "$language" "$out/ordinary/$bin"
    python tools/netns.py python -B -m "$m.check" "$language" "$out/ordinary/$bin" --edge
    # Expect a nonzero exit with interrupted [21], expected [1].
    python tools/netns.py python -B -m "$m.check" "$language" "$out/newest/$bin"
done
```

The changed Blood build treats the initial sentinel specially to find
a first victim before comparing later deadlines. Rattle's initial
candidate is absent, so changing the comparison alone suffices. Both
select among peers already parked before the new one takes its seat.
The original crowd test counts survivors and protects the newest
arrival. It does not check the identity of the older victims.

```bash
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m unittest tests.server.slow_replies.test_replies
python -B -m tests.server.slow_replies.model
```
