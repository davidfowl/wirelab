# Should the request loop get full optimization on first use?

[CPU #295](https://github.com/davidfowl/wirelab/issues/295) ·
[Previous two-method trial](../early_tier/)

## Decision before measurement

Every C# connection enters [Wire.Session](https://github.com/davidfowl/wirelab/blob/af1ead2198aa13c71e286088e3499e8ffdc15748/src/csharp/Server.cs#L741-L1025).
It starts the first read, parses requests, coordinates the application
and awaits each reply. The [earlier caller study](../../representations/wire/headers/)
measured 16,019 bytes of optimized machine code for Session. The
[tiered JIT thread](../cpu/) was busier early in server life. Neither
measurement tells how much CPU went into compiling this method.

Try AggressiveOptimization on Session alone in a temporary copy. Expect
less early CPU per GET if that saves a costly second compilation. It
could also raise startup CPU or lose later profile feedback. Keep all
method bodies identical, with the existing runtime async, cancellation,
admission, response, slot and socket ownership rules. Retain the
blocking-handler probe. Stop before any timing comparison if the
first Session listing in the stock store already shows FullOpts or
the altered build fails to switch tiers. Native Blood and Rattle do
not use this .NET JIT.

Use the unchanged [short store comparison](../early_tier/run.py) and
[CPU rule](../early_tier/report.py). Run stock, early, early, stock.
Each launch serves four concurrent senders, a 64 KiB stored response
and 4,096 checked GETs after each of two warmups of 1,024 and 8,192.
The slower candidate has to beat the faster stock by at least 10%
and more than the stock spread in each window and for lifetime CPU
including setup and both warmups. Observe client CPU, runnable wait
and latency separately and record server PSS. Keep any failures.

## What is isolated?

The [builder](build.py) makes a single Release store host and two
Http11 libraries from af1ead21, then copies the same host to both.
It reuses [the PE inspector](../early_tier/Inspect.cs.in) with one
allowed method instead of two. This checks metadata order, names,
signatures, method attributes and body bytes, including exception
regions. Matching IL does not check all other metadata, machine code
or runtime scheduling. Comparing the original with itself must fail
the expected-change check with exit 42.

The [control](control.py) asks for JIT listings only on separate
launches of the actual store. Each size starts fresh, stores a value
and checks two GETs on one connection. Keep only Session headings.
A first listing does not say which code ran during later measured
requests. Startup includes the readiness connection and seed PUT.
One Session handles multiple GETs before the connection retires.

In separate launchers using the same libraries, hold a synchronous
handler for two seconds and require eight warmed connections to
answer in that window. Check both default and single-socket-thread
settings. The [existing protocol](../DISPATCH.md) excludes new accepts.
This candidate changes no concurrency rule.

The [capture](capture.py) requires the two size and callback controls
against its exact library and host digests. The [report](report.py)
uses [Separation.lean](../../scale/kestrel/fields/replies/Separation.lean)
on the observed integer CPU totals. Its theorem applies to equal request
counts and assumes truthful process clocks. The two stock starts give
a noise control. This cannot establish significance. Matched tiered JIT
thread time can include unrelated methods and omit compilation on other
threads. Aggregate client runnable wait may exceed elapsed time.
Sampled proportional set size can miss peaks and cannot attribute
allocations. The middle two launches run back to back on a variable host.

[Release output](build.txt) records 906 identical method bodies, the
single flag change and the unchanged control. All three builds had
zero warnings. The inspector rejected stock versus stock with exit 42.

Codex root independently ran both PE checks against those libraries
at 77b308d0 and raised a useful objection. Did we optimize a wrapper
that launches a state machine? In both DLLs the
[pinned inspector](https://github.com/davidfowl/wirelab/blob/af1ead21/verification/inspect/Program.cs#L417-L437)
resolved the async declaration and implementation to Wire.Session,
token 100663386 within each module. It would reject ambiguous async metadata
by construction. [The recorded bodies](layout.jsonl) have 2,793 IL
bytes with the same digest and the runtime async bit. The flag difference
is 512. [The check](layout.py) also requires the two Fill, three
RequestLine and eleven AsyncHelpers call sites. This trusts the
inspector and runtime. Reversing a synthetic symbol list still passes
the counts. The PE comparison separately requires unchanged body bytes.

Codex root also reproduced both inspector outputs independently and
found the entire body objects equal. The [actual store listings](control.jsonl)
started with Instrumented Tier0 in both stock processes and FullOpts
in both early processes. The 3-byte and 64 KiB controls each completed
the two GETs. On each library, all 8 default and all 8 single-socket-thread
probes completed while the separate handler was held. These are
short progress checks. We did not run the full dispatch matrix, the
portable suite, Native AOT or sustained traffic.
