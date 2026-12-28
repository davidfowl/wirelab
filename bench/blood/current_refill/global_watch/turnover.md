# Where does the last handoff spend the remaining budget?

In the [plain two-watch reverse](service.md), the first final suffix
was attempted at 992.023 ms but the waiter finished at 1014.409 ms.
That capture cannot locate the delay. Keep the one-second limit and
the same eight incumbents, pauses, requests and slots.

RFC 9112 §9.6 permits an announced close at a response boundary.
The listener shuts down output, waits for peer EOF or a drain limit,
then publishes a vacancy before using that same slot again. A waiter
must get a verified reply after a real vacancy. Identify the previous
occupant by its watch, place and acceptance stamp. The earliest
client to attempt a suffix need not own the seat the waiter receives.
Check every association against the announced close on the old
connection. Keep send, verification and socket close clocks separate
where they overlap. Preserve ambiguous or failed captures.

Compare the unmodified guarded example with marks in both orders.
Look for a delay between vacancy publication and the accept call
large enough to justify changing how the watch wakes up.

## Result

The watch reached the successful accept call in **3.4–9.7 µs** from
the vacancy mark. Even at four watches with one of the longer
accepts, only 160 µs separated vacancy and accept return. Keep
the wake path. Test the cost of polling while no seat is eligible.

Four of six plain and four of six marked waits missed. In each
miss, even the earliest last suffix was attempted after one second.
This does not resolve the earlier 22.386 ms observation. Retain it.
Rows below pair the guarded public example with the diagnostic.
Both have client tracing. Wait and process CPU per wave are in ms,
server high water RSS in KiB. Each cell shows plain then marked.

| Order | Watches | Wait | Server CPU | Driver CPU | Peak |
|---|---:|---:|---:|---:|---:|
| Forward | 1 | 1206.422 / 1107.941 | 185 / 146 | 262 / 174 | 2708 / 2812 |
| Forward | 2 | 993.710 / 997.280 | 59 / 90 | 55 / 104 | 2832 / 2924 |
| Forward | 4 | 1110.705 / 1056.886 | 234 / 143 | 210 / 131 | 3132 / 3204 |
| Reverse | 4 | 1090.916 / 1002.153 | 189 / 88 | 190 / 65 | 3144 / 3184 |
| Reverse | 2 | 1175.199 / 1075.870 | 242 / 159 | 229 / 152 | 2848 / 2912 |
| Reverse | 1 | 993.314 / 996.242 | 63 / 46 | 88 / 61 | 2748 / 2804 |

[Forward](turnover.jsonl.gz) and [independent reverse](turnover-reverse.jsonl.gz)
marked times in µs. Each column ends at the named observation and
begins at the previous one. Start at the first final suffix attempt.

| Order | Watches | Owner output shutdown | Vacancy | Accept entry | Accept return | Waiter output start | Waiter verified |
|---|---:|---:|---:|---:|---:|---:|---:|
| Forward | 1 | 692 | 3170 | 6.6 | 154 | 36 | 494 |
| Forward | 2 | 803 | 806 | 3.4 | 11 | 36 | 231 |
| Forward | 4 | 556 | 1574 | 4.7 | 155 | 21 | 567 |
| Reverse | 4 | 252 | 534 | 4.8 | 11 | 14 | 187 |
| Reverse | 2 | 2756 | 1643 | 9.7 | 12 | 41 | 2966 |
| Reverse | 1 | 280 | 365 | 5.1 | 10 | 11 | 147 |

In the two-watch forward wave the previous occupant sent its
final suffix 306 µs after another client. In reverse two clients
received an announced close. Using the first sender or assuming
only one close can misidentify the owner.

## Limits

[The build](turnover_build.py) records shutdown after the write-side
shutdown attempt and vacancy under the table lock after `leave_place`.
Acceptance timestamps bracket the successful `accept_one` inside
the socket lock through return from the lock. Earlier failed attempts
are unobserved. The table carries the exact prior lifetime to the
next accepted guest. A reply records its first and last worker
clocks as in [the previous test](service.md). Only the initial
and final requests of each owner and the waiter produce log lines.

[The replay](turnover.py) matches the eight sequential initial
requests and the final replies using a shared monotonic clock.
It checks that the previous owner received a closing reply, read EOF
and began closing its socket before the vacancy. That last condition
tests the observed path. A drain timeout would need separate analysis.
The close interval includes reading the local port, closing the
reader and socket, and returning to Python. In five cases the server
recorded vacancy before the client recorded close returning. Those
times overlap. No component alone measures runnable time or proves
kernel progress. Logging can change the schedule.

[The tests](test_turnover.py) reject a different watch, a different
lifetime, a late vacancy, reversed accept marks and missing close
information. They cannot identify a timing shift that stays within
the same bounds. The aggregate limit remains eight slots through
teardown as required by [the policy](../../../../spec/CONNECTIONS.md).

## Reproduction

Use Blood 0.0.19 on the [same pinned base](service.md) with
`$out/plain` built using `--example`. Choose fresh output files.
Use `--reverse` on capture and replay for the independent order.
Both archived orders return 1 on the unchanged deadline.

```bash
m=bench.blood.current_refill.global_watch
flock "$lock" python -B -m "$m.turnover_build" "$out/marked"
flock "$lock" taskset -c 0,1 python -B -m "$m.turnover" "$out/run.jsonl.gz" --capture "$out/plain" "$out/marked"
flock "$lock" python -B -m "$m.turnover" "$out/run.jsonl.gz"
flock "$lock" python -B -m unittest "$m.test_turnover"
```
