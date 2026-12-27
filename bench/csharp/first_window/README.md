# How much does the first wait cost on a new socket?

## Expectation before running

The [all-server request run](../../scale/hyper/#where-should-we-spend-the-next-cpu-budget)
reported 300.56 µs for C# on closing GETs against 28.81 on reused
sockets. This includes accept and close. It does not isolate any one
cause. Test a first receive before creating the linked source for
idle retirement. This could remove an empty receive and allocation
when the GET is already queued. Empty sockets pay a speculative rent
and return instead. Do not use the shortcut on reused sockets.

RFC 9112 §§9.3 and 9.3.2 require ordered responses and preserving
pipelined suffix bytes. The local rules require a single head deadline,
a cancellation check before receiving, no idle retirement of a positive
read and returning a cleared input lease before an empty peer parks.
No change to acceptance, socket registration, handler or disconnection.

Use the #294 single-client Go requests driver, one warmup then 80
measured GETs, short and churn, six rounds with two launches per mode.
For a CPU win in every round both candidates must beat the cheaper
stock copy by at least 10% and more than the stock spread. Require the
unchanged reused path as a control and check bytes allocated in separate
runs. Include CPU and scheduling for the driver separately.
