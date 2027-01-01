[Server RC11](../) · [Operations #10](https://github.com/davidfowl/wirelab/issues/10) · [RC10's rehearsal](../../b9923a21/rollout/)

# Did changing to RC11 and back interrupt clients?

**No. All 144,000 scheduled requests completed.** The [12-minute run](https://github.com/davidfowl/wirelab/actions/runs/53175969365)
on 1 January 2027 sent 200 requests a second through nginx. It started on
RC10, changed to RC11 after 30 seconds, and after 660 seconds changed back
to a fresh RC10. No request was refused, retried, skipped or lost. Clients
checked the bytes of every reply and the checksum of every upload.

| Change | Reload to first reply from the new server | Reload to exit of the old one | Steady replies in between |
|---|---:|---:|---:|
| RC10 to RC11 | 103.9 ms | 125.5 ms | 25 |
| RC11 to fresh RC10 | 103.1 ms | 124.6 ms | 25 |

At each change a client held an unfinished upload on the old server. That
server finished it and returned its whole upload budget before it stopped.
Vigil accepts [both orders of events](switches.trace).

99% of replies were checked within 3.3 ms of their scheduled time, and
within 3.5 ms in the worst half minute. The slowest small GET took 30.7 ms.

| Server | Requests from nginx | Requests it counted as completed | Peak memory |
|---|---:|---:|---:|
| First RC10 | 6,018 | 6,020 | 68.0 MiB |
| RC11 | 126,000 | 126,002 | 70.6 MiB |
| Fresh RC10 | 11,986 | 11,987 | 69.9 MiB |

Each server counted exactly the requests it was sent: those from nginx,
four of which are extra probes, and five that the driver sent directly to
check the upload budget. Every other outcome was zero on all three.

## What does this not show?

nginx, the servers and the clients shared one GitHub machine with four
CPUs, so the delays are no result for separate hosts. The traffic is
steady, with no slow clients or bursts. RC10 is the fallback here because
it is the previous candidate. Nobody has approved a fallback, and the real
deployment tools have not been used. Losing the supervisor or the whole
machine was [tested on RC10](../../b9923a21/rollout/) and not on RC11.

## Repeat or recheck it

```sh
gh workflow run origin-rollout.yml -R davidfowl/wirelab --ref main -f rc11=true
python3 -B -m evidence.server_build.d994cb7c.rollout.replay
```

The first line needs the archives, which GitHub keeps until 31 January
2027. The second rechecks the [recorded turns](traffic.json.gz) without a
server. [Its tests](test_run.py) remove one request from nginx's log and
change one outcome, and it rejects both.
