# How many workers must start before enqueueing?

[Credits.tla](Credits.tla) models the on-demand path in
[BlockingWorkers](../../../../../../examples/blocking/BlockingWorkers.cs).
Three submissions compete for two credits. Each reserves one or is
refused immediately. Before publishing a job, its submitter starts enough
workers to cover all outstanding reservations. Startup can fail partway,
returning that credit and keeping the workers already started. A running
job returns its credit on exit.

## Replay

Run in this folder with Java and the TLC jar.

```sh
bash check.sh /path/to/tla2tools.jar
```

TLC 2.19 (5a47802) explored 574 distinct states to depth 16. Free plus
outstanding credits always totaled two, worker count never exceeded two,
and queued plus running jobs never exceeded started workers. Every
submission eventually settled and both credits came back.

The [script](check.sh) also requires a failure when the target is queue
length plus one. In the shortest trace, job 1 reserves and sizes, then
job 2 reserves and sizes. Neither has published yet. Both see an empty
queue and target one worker. Publishing both jobs violates coverage at
state 7. The same formula also misses jobs already running.

## Limits

Startup and the credit snapshot form one abstract step. The model
assumes accurate counts, surviving workers and no concurrent disposal.
Weak fairness of Step excludes endless pauses while progress is possible.
Every step advances one of three jobs, so this assumes even blocking
calls eventually exit. The check gives no latency bound or guarantee
about the .NET memory model, thread creation or compiled code.
