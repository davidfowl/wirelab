[Vigil](../README.md) / **Facts about the machine**

# Facts about the machine

## How do I state a fact once and reuse it?

Two constructs. `use "file.vigil"` brings in a module. A `routine` is behaviour with a name: it is written once and expanded into every process that says `do NAME(args)`, and its waits keep their five answers.

This is all of what a processor is, from [std/cpu.vigil](../std/cpu.vigil):

```
policy cores = 2
pool core = cores

routine compute(d)
  wait run_queue
    owner scheduler
    holds outer                          -- whatever the caller already holds
    on take core
    forever "a thread waits its turn for a processor"
  sleep d "was computing on a core"
  give core
```

A model that wants time slices or priorities supplies its own `routine compute(d)` instead of using this file. Nothing else changes.

A module can also leave a hole for its user. [std/thread_per_connection.vigil](../std/thread_per_connection.vigil) states one fact, that the wait for the next request `holds thread`, and calls `do handle(id, what)` for the rest:

```
proc Owned(id) daemon
  wait a_thread
    owner listener
    holds nothing
    on take thread
    forever "a connection is not served until a thread is free for it"
  loop
    wait request
      owner thread
      holds thread                       -- the fact
      on recv up[id] as what
      forever "the thread stays with its connection while the client thinks"
    if what == "eof"
      break
    do handle(id, what)                  -- supplied by whoever uses this module
  give thread
```

[std/event_loop.vigil](../std/event_loop.vigil) states the other view: something watches every connection while holding nothing and queues an event, and a few loop threads take events one at a time. It is the idea behind epoll, kqueue and completion ports, and names none of them.

| Module | The fact |
| --- | --- |
| [connection.vigil](../std/connection.vigil) | A connection is two ordered queues |
| [cpu.vigil](../std/cpu.vigil) | There are fewer processors than things that want one |
| [threads.vigil](../std/threads.vigil) | A fixed number of threads, handed out in order |
| [thread_per_connection.vigil](../std/thread_per_connection.vigil) | A connection owns a thread from accept to close |
| [event_loop.vigil](../std/event_loop.vigil) | Nobody owns a thread; events queue for a few loops |
| [crash.vigil](../std/crash.vigil) | A process stops where it is; what it held is taken back, or is gone |
| [supervisor.vigil](../std/supervisor.vigil) | Something looks every so often and starts again what is not running |
| [http.vigil](../std/http.vigil) | A listener with places, workers, idle, head and write timeouts, and a memory limit on replies that wait for a slow client. The numbers are the defaults of WireLab's servers. |

Each module carries its own scenarios, marked `local` along with the procs they need, so `check std/*.vigil` verifies the library itself.

## How do I test a design without building it?

[designs.vigil](../models/designs.vigil) uses both world views and the processor, says what a request costs, and runs the same clients against each. It is 100 lines and contains neither design.

```
use "../std/cpu.vigil"
use "../std/thread_per_connection.vigil"
use "../std/event_loop.vigil"

routine handle(id, what)
  if what == "HEAVY"
    do compute(heavy)
  else
    do compute(cpu)
  send down[id] <- what
```

| Scenario | A thread per connection | Event loop |
| --- | --- | --- |
| Four connections that mostly think, three threads against one | The fourth waits 41 ms for a thread nobody is using | Nobody waits |
| One request that needs 40 ms of processor, then two ordinary ones | The ordinary ones take 2 ms | They take 42 ms, behind it on the loop thread |
| 300 connections thinking 100 ms between requests | On 32 threads: median 796 ms to be accepted | On 8 threads: 2 ms a request |
| The same, with too few threads for the processor time needed | | On 2 threads: 118 ms median. An idle connection is free; processor time is not. |

Each design has a scenario it handles and one that breaks it, and each of those is an `expect` in the file.

## What must still be true after a crash?

The language has one statement for this, `stop NAME(args)`, and one rule: nothing held vanishes. What the stopped process held passes to whoever stopped it. What a crash means is a fact, and [std/crash.vigil](../std/crash.vigil) states two.

```
proc Crash(victim, id, at)               -- the system takes back what it held
  sleep at
  stop victim(id)
  give all

proc CrashStranded(victim, id, at)       -- what it held is gone for good
  sleep at
  stop victim(id)
```

The first is a process that dies under an operating system. The second is a thread that dies holding a lock, and the checker reports it as a `leak` and carries on to show what follows.

[crash.vigil](../models/crash.vigil) has a server with a thread per connection, one thread and one core. The handler dies before it computes, while it computes, or after it has replied, and all three are tried.

```
ok   a crash, reclaimed, and a client that asks once: it is told nothing, and gives up in time
     settled_soon: worst case 20ms of 50ms allowed
   ✗ every_request_answered (as expected): asked(1) at 0ms was never followed by answered(1)
ok   a crash, reclaimed, and a client that asks again
     settled_soon: worst case 24ms of 50ms allowed
ok   a crash that strands the thread: asking again finds nobody to serve it
   ✗ leak (as expected): CrashStranded("Owned", 1, 0) ended still holding thread
   ✗ threads_return (as expected): finally threads_return is false at 40ms
   ✗ every_request_answered (as expected): asked(1) at 0ms was never followed by answered(1)
```

A model restarts what crashed by spawning it again, and `alive(NAME, args)` says whether it is running. [std/supervisor.vigil](../std/supervisor.vigil) is that fact: it looks every so often, so a crash goes unnoticed for up to that long.

[restart.vigil](../models/restart.vigil) kills the one loop thread of an event loop before a request, while handling it, or afterwards.

| Scenario | Outcome |
| --- | --- |
| Nobody restarts it | The request is never answered, whatever the client does |
| Restarted within 10 ms, the client asks once | Answered if the request was still in the queue. Lost if the loop died while handling it. |
| Restarted within 10 ms, the client asks again after 30 ms | Always answered, within 34 ms |

That is a statement any implementation of this design can be held to: a queued request survives a restart, and the one in hand does not.
