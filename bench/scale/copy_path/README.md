# Does the 64 KiB CPU gap depend on sendfile?

## Expectation before measurement

[Scale](../) reported a C# CPU gap at 64 KiB in both the short and
long warmups. Keep the [existing nginx baseline](../run.py) for
[#294](https://github.com/davidfowl/wirelab/issues/294) and
[#295](https://github.com/davidfowl/wirelab/issues/295). In a separate
comparison, turn off only nginx's sendfile directive. If avoiding a
copy accounts for most of the gap, disabling sendfile should raise
nginx CPU and put it near the C# controls. Otherwise the difference
requires another explanation. A configuration change can also alter
batching, buffering and system calls. It cannot isolate a copy by itself.

Use the original short case in five rotated rounds. Each process
serves four connections, 5,000 warmup GETs and 20,000 measured GETs.
Repeat both the default C# and single-process sendfile-on nginx
binaries in each round. Require each difference against both repeated
controls to exceed their spread and reach the original 10% threshold before calling it clear. Keep the
[long warmup](../csharp-watch.csv) separate.

Keep RFC 9112 §6.3 framing and the original byte checks. The PUT
must create the stored value. Every subsequent GET must report 200,
a length of 65,536, no transfer coding and the original octets.
Record client and server CPU separately, including runnable wait,
and count replacement connections. Check actual system call counts
on short, separately instrumented launches. Do not time those as
performance trials.
