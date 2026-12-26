# Can two workers each think they should yield?

**Yes, in the experimental ranked policy.** Keep it out of the library.
The [earlier decision proof](../Grace.lean) assumes one stable snapshot.
In [#212](https://github.com/davidfowl/wirelab/issues/212), two workers
can use different times with identical idle marks. A single queued
client then gets two connections retired on its behalf. This controlled
schedule tests the candidate. It establishes no rate for ordinary traffic.

## Follow one counterexample

A client has already received a reply. Another client is silent. Six
other connections each have a pending GET starting with G. There is one
waiter and eight occupied slots. The [disposable builds](build.py) all
pause for at least 500 ms after selection, before the final receive.
A separate poller times the pause. Both idle clients remain silent
until the experiment checks which sockets closed.

| First ranked run | ms from the answered client's idle mark |
| --- | ---: |
| Silent worker selected while the older wait is protected | 141.5 |
| Older worker reached its post-reply floor | 300.0 |
| Older worker selected while the silent worker still waits | 341.9 |
| Silent worker logged retirement | 642.1 |
| Waiter reply verified | 642.7 |
| Older worker logged retirement | 842.5 |

The first worker has yet to publish a closing mark when the second
checks priority. Neither has released a slot. The later scan now
prefers the answered peer because its wait began earlier.

| Policy | Older only | Younger only | Both |
| --- | ---: | ---: | ---: |
| Stock, 100 ms | 4 | 0 | 0 |
| Age, 300 ms after a reply | 4 | 0 | 0 |
| Ranked, skip protected older peers | 0 | 0 | 4 |
| Due, order by eligibility time then slot | 0 | 4 | 0 |

[Replay](report.py) exits 1 for the four double closures. All 16
waiters received the expected 200. The driver checks all six prefix
completions and surviving connections. Replay checks both selections
under full occupancy, the stored marks, minimum holds, retirement,
release samples and socket observations. It requires the observed
single-read widths for complete requests. A differently segmented
capture may fail these checks. Workers log leave before releasing and
accept before taking a slot. A selection log follows its clock sample.

## What the models establish

[Overlap.tla](Overlap.tla) models two variable workers, six fixed active
slots and one waiter. The answered wait starts at 0 ms, the silent one
at 25 ms. Worker choices use either 150 or 300 ms. Each scan is atomic.
Selection, retirement, release and acceptance are separate. No new bytes
arrive, the last receives find nothing, and the first retirement blocks
new selections. Previously selected workers can finish. The free set
records releases cumulatively. Weak fairness of Work suffices because
each transition advances a finite state component. Only a completed
history can stutter forever under fairness. Deadlock checking stays on.

The exhaustive progress runs reached 10 stock, 6 age, 28 ranked and
10 due states. All finished under these assumptions. Only ranked broke
the one-selection and one-release bounds. TLC found the violations
after visiting 8 and 26 distinct states respectively. [The bridge](bridge.py)
matches the choice order around the threshold and the final released
set to all four double closures. Acceptance can interleave differently.
The projection does not identify the exact clock samples or establish
every hidden transition.

[Lean](Order.lean) proves that ordering by idle start plus floor, with
a slot tie break, prevents two different winners at any two scan times
for the same two marks. It checks ties, early eligibility and the
counterexample. It assumes one place to give up and stable inputs.
The mapping to Blood is manual. Changing marks, larger groups, traffic
during the pause and ordinary busy-client performance remain open.
The due variant is a comparison only. Keep #4 open.

## Repeat from the root

Use Blood 0.0.19, Lean 4.19.0 and the pinned TLC jar. The [driver](run.py)
uses the shared exclusive loopback port lock on hosts without network
namespaces. Keep Python assertions enabled. Use a fresh capture path.

```sh
source env.sh
d=tests/server/admission/blood_grace/overlap
m=tests.server.admission.blood_grace.overlap
lean "$d/Order.lean"
python -B -m unittest "$m.test_report"
python -B -m "$m.model"
python -B -m "$m.bridge"
python -B -m "$m.report"
python -B -m "$m.run" ../new-overlap.jsonl
python -B -m "$m.report" ../new-overlap.jsonl
```
