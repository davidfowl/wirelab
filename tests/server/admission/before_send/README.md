# Could the client already see EOF before sending?

[Issue #150](https://github.com/davidfowl/wirelab/issues/150) follows [the idle interval experiment](../busy_gap). The ordinary .NET 11 example exposes no timestamp for a worker's retirement decision. A client can still observe whether its socket has reached EOF before it starts the next GET.

## Reproduce on Linux

Choose two different CPUs in the current affinity mask and a fresh output directory. Build before entering the network namespace. If namespaces are unavailable, run each command separately with exclusive access to port 18096.

```sh
source env.sh
dotnet build examples/csharp -c Release
python -m unittest tests.server.admission.before_send.test_run
python tools/netns.py python -m tests.server.admission.before_send.control
python tools/netns.py python -m tests.server.admission.before_send.run --keep ../scratch/paired --cpus 1 3
python -m tests.server.admission.before_send.run --replay ../scratch/paired > paired.jsonl
python tools/netns.py python -m tests.library.idle_slots csharp
python -m tests.server.admission.busy_gap.report
```

The [control](control.py) leaves the first response unread, fills the other 127 slots, then admits another client within the original one-second idle limit. On 62a6b57 admission took 92.41 ms. The oldest client verified its 200, paused, saw EOF with MSG_PEEK, sent the GET anyway 30.196 ms after verification and received EOF. This demonstrates an observable ordering. The earlier worker decision and the arrival time of the FIN remain unmeasured.

## Does the observation change the workload?

Each block uses the ordinary server with the same process meter. Run plain and observed whole GETs with separate CPUs and then a shared CPU. Reverse the order in the next block. All 128 clients issue an initial GET and 40 follow-ups. The first follow-up is immediate. The others request 30 ms sleeps. A waiter starts after 200 ms. The one-second limit for idle admission does not apply while clients are busy.

| Server revision | Incumbent replies | Waiter replies | Waiter range (ms) | Peeks | Longest peek (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| [c5cd175](results/c5cd175.jsonl) | 41,984 | 8 | 1,000.609–1,035.900 | 20,480 | 55.636 |
| [62a6b57](results/62a6b57.jsonl) | 41,984 | 8 | 997.770–1,047.823 | 20,480 | 16.304 |

All peeks would have blocked. On c5cd175 the longest observation fell inside a 91.808 ms pause. This window includes scheduling. The observer can perturb timing. Client process CPU includes the driver, while server counters include the runtime and meter. Aggregate worker wait cannot attribute a delay to a specific socket. These samples do not explain the six historical failures or close [#4](https://github.com/davidfowl/wirelab/issues/4).

The client temporarily switches to nonblocking mode and restores its timeout. A pending read leaves open the possibility of a close before the send. A socket error may be consumed by the probe. Data, errors and EOF are reported separately and make the observed workload fail. The [replay](run.py) checks each sample between the preceding sleep (or first reply) and the attempt. It rejects EOF followed by a verified reply. This assumes one outstanding GET and no unsolicited responses. The published summaries and hashes identify launches. Full validation needs the raw capture directory.

## Which sends still failed?

Reviewer `measure` built the example in a second checkout at ed63ca2. The control saw EOF before the send at a 30.243 ms pause. Both full runs failed. Other verification jobs shared this host, so these are observations under variable load. They cannot rank the two schedules.

| Capture | Replies | EOF | Never attempted | Waiter range (ms) | Peeks |
| --- | ---: | ---: | ---: | ---: | ---: |
| [First](results/reviewer150.jsonl) | 41,935 | 2 | 47 | 250.173–1,286.138 | 20,453 |
| [Repeat](results/reviewer150b.jsonl) | 41,954 | 1 | 29 | 302.059–1,378.761 | 20,451 |

All 16 waiters received replies. All three failed sends returned from sendall before the client observed EOF. Client 0 in the first shared plain run that failed paused 70.401 ms. There was no peek. Client 9 on separate CPUs paused 107.882 ms. Its nonblocking read would have blocked. The end of the observation window preceded the attempt by 521 ns. In the repeat, client 11 paused 88.993 ms including a 37.796 ms observation window. That read also would have blocked.

The syscall occurs somewhere inside the observation window. A long window can include time after the kernel returned and before Python resumed. Neither the end timestamp nor a successful local write tells us whether the server had retired the socket. The summaries retain the last observation and both send timestamps on each miss. Both replays exit 1. The reviewer also got a green replay by adding a reset error number to a pending observation. The [regression](test_run.py) rejects this contradiction.

## Repeat after the field-name change

The [8ef1c4a repeat](results/8ef1c4a.jsonl) completed all 41,984 incumbent replies and eight waiter replies (974.241–1,094.197 ms). All 20,480 reads would have blocked. The independent idle-slot suite also passed, including a maximum measured client pause of 263.08 ms in its busy case. A compiler bootstrap shared this host. This repeat cannot attribute a performance change to the field reader or supersede the three earlier misses.
