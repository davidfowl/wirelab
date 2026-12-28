[Implementation verification](../README.md) / [#288](https://github.com/davidfowl/wirelab/issues/288)

# Does an await do what the C# proofs assume?

With runtime async, an await compiles to one call to `AsyncHelpers.Await`. The proofs read that call but not what happens inside it. They assume that the caller continues once, after the operand has completed, with its locals intact, and that a failure or cancellation surfaces at the call.

Build `src/csharp` and `src/csharp/Http11` in Release. Then run:

```bash
python verification/runtime_await/check.py
```

[The program](Program.cs) runs each kind of await that `Direct.dll` or `Http11.dll` uses:

- `Task` and `ValueTask`, with and without a result, including ones backed by a reusable source.
- Calls to another runtime async method, where the runtime can skip the task.
- `ConfigureAwait(false)`, `ConfigureAwait(SuppressThrowing)` and `Task.Yield()`.

Except for the yield, each one runs with an operand that has completed and one that has not, and with a result, an exception and a cancellation. [The await sits](Form.cs.in) in a `try` with a filter and a `finally`, in a `finally`, and in a `catch`. Every case runs with tiered compilation and again fully optimized.

The program also fails if:

- a tested method is not marked runtime async in its metadata,
- either assembly awaits something in a way that has no test here,
- the runtime refuses to compile one of their runtime async methods.

[check.py](check.py) then breaks the tested methods in one way at a time and requires each broken build to fail with its own message.

## Which valid method does .NET 11 reject?

```csharp
static Task<int> F() => Task.FromResult(1);
static async Task M() { await (Task)F(); }
```

On 11.0.1 this throws `InvalidProgramException` before `M` runs. The runtime leaves the unused `int` on the stack. It is [dotnet/runtime#135215](https://github.com/dotnet/runtime/issues/135215), [fixed for .NET 12](https://github.com/dotnet/runtime/pull/137251). On 26 December 2026 the `release/11.0` branch did not have that fix's test. `await F()` works.

No method in our two assemblies is rejected. One altered build uses the cast, so it stops failing when a runtime with the fix is pinned.

## What does this leave out?

These are tests on one runtime, operating system and processor type. They sample the contract and do not prove it. They do not cover a caller's `SynchronizationContext` ([what we know](../../bench/csharp/runtime_async/README.md)) or streams' own async code.
