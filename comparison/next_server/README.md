# How much easier is the next HTTP/1.1 server?

**In this one pair we could not measure a saving.** Both servers passed the
gate at the first try and all 80 checks that neither builder knew about.
The builder with our material finished sooner, but most of that gap was
one incident that the shared machine may have caused.

[#332](https://github.com/davidfowl/wirelab/issues/332) asks what our
specification, models, proofs and tests save someone who starts again.
Two builders wrote [the same small server](TASK.md) in Java, a language in
which this project has written no server. They worked at the same time, on
one machine, and neither saw our server code.

| | Gets |
| --- | --- |
| Builder R | RFC 9110 and RFC 9112 |
| Builder K | The same, and `spec/`, `lean/`, `tla/`, `vigil/`, `conformance/`, `tools/` and [the list of faults our tests catch](../../evidence/MUTATION.md) |

Both stopped at [the same gate](gate.py): the `server` and `storage` profiles
and 1,000 quiet connections. Then [80 checks](holdout.py) ran that neither
was told about. **They were fixed and committed before either builder
started.**

| Checks | Rows | What a failure means |
| --- | ---: | --- |
| Valid requests | 33 | The reply is wrong, or the next request does not get its own |
| Requests to refuse | 12 | A 2xx for something the RFCs call invalid |
| Content with no clear end | 20 | A 2xx, or a second reply to bytes that may be content |
| Content after which the connection must close | 2 | The next request is served |
| Other clients | 13 | The server stops serving them, or waits for one without end |

A row has one answer under the RFCs or keeps the server up. Where our
servers only made a choice, there is no row, since only builder K could
know it. Each of C#, Blood and Rattle passes all 80. A
[careless server](careless.py) passes 32.

## What happened

28 December 2026, commit 989cf935 for the task and the checks, the same AI
model for both. [R](rfc/) and [K](kit/) hold the code, the builders' tests
and their notes as they were handed in.

| | R, RFCs only | K, with our material |
| --- | ---: | ---: |
| Set-aside checks passed, [three runs](holdout.jsonl) | 80, 80, 80 | 80, 80, 80 |
| Gate runs, and failed ones | 4, 0 | 4, 0 |
| First pass of the gate | 7 min 7 s | 7 min 17 s |
| Finished | 32.7 min | 18.2 min |
| Written by the model, in tokens | 91,000 | 73,000 |
| Lines of Java | 1,507 | 1,370 |

**The time is not evidence for us.** Both reached the gate together. R then
spent about 15 minutes on connections that were reset while the kernel had
run out of TCP memory. K was load testing under the same kernel at the time.

**The checks were too easy to tell them apart.** They catch 48 faults in the
careless server and none in either of these. A builder that has read about
HTTP before needs no table to refuse `Content-Length: +5`.

## Which piece caught which mistake?

| Mistake, before hand-in | Found by | Did our material have it? |
| --- | --- | --- |
| R gave uploads memory piece by piece. With 700 stalled ones, each held what the next needed. | Its own load test | Yes. [credit.vigil](../../vigil/models/credit.vigil) takes the whole charge first. K read it and did so in its first version. |
| R and K filled the kernel's TCP memory with large socket buffers. | Their own load tests | In part. [CONNECTIONS.md](../../spec/CONNECTIONS.md) says these buffers can hold megabytes for a peer that stops reading. It does not say to bound them. |
| K timed an upload from a field it had not set, so a valid one could get 408. | Its own load test | No |

After hand-in we also ran the 113 cases of
[rfc9112.py](../../tests/library/rfc9112.py), which include our own
choices. K differs from us in 7 and R in 9 ([list](choices.json)). One is a
bug: K answers 417 to `Expect: , 100-continue ,`, though
[RFC 9110 §5.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1) says to
skip empty members. The set-aside checks have that rule only for `Connection`.

Neither builder ran Lean, TLC or Vigil. K read the Vigil models as text and
ran one kit check beyond the gate, for `100 Continue`.

## What we changed because of K's notes

- **It took long to find a rule** among evidence and history. The kit now
  says [what to read first](../../conformance/README.md#start-a-new-server).
- **Two pages gave different answers** for a long request line.
  [SECTIONS.md](../../spec/SECTIONS.md) meant a field line and now says so.
- K followed the RFC and accepts chunk extensions. We
  [refuse them on purpose](../../spec/NOT-SUPPORTED.md). It is a choice.

## What this does not show

One pair is an example, not a rate. Both builders knew HTTP from training
and may have seen this repository. The task is small: no streaming, no stop,
no upgrade and no client. Those are where our models say most, so a next
pair should start there and run on separate machines.
Both builders also saw this repository's general instructions, and were told
to ignore them. Their recorded commands read no other project files.

## Run it again

```sh
(cd comparison/next_server/kit && ./build)
python tools/netns.py python -B comparison/next_server/gate.py conformance /tmp/gate.log -- comparison/next_server/kit/server
python tools/netns.py python -B -m comparison.next_server.holdout /tmp/kit.json -- comparison/next_server/kit/server
```
