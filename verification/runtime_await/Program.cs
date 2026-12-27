// Test what the proofs assume about one call to AsyncHelpers.Await (#288):
// the caller continues once, after the operand has completed, with its
// locals intact, and a failure surfaces at the call. check.py builds this.
using System.Collections.Concurrent;
using System.Reflection;
using System.Reflection.Emit;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Threading.Tasks.Sources;

const BindingFlags All = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static | BindingFlags.Instance | BindingFlags.DeclaredOnly;
var opcodes = typeof(OpCodes).GetFields().Select(f => (OpCode)f.GetValue(null)!).ToDictionary(o => (ushort)o.Value);

// Every probe must be runtime async itself, or it tests something else.
var covered = new HashSet<string>();
foreach (var type in Forms.All.Select(f => f.Type).Append(typeof(Inner)))
    foreach (var method in type.GetMethods(All))
    {
        var awaits = Awaits(method).ToList();
        if (((int)method.MethodImplementationFlags & 0x2000) == 0 || method.IsDefined(typeof(AsyncStateMachineAttribute)) || awaits.Count == 0)
            throw new InvalidDataException($"{type.Name}.{method.Name} is not runtime async");
        covered.UnionWith(awaits);
    }

// Every form that the library awaits must have a probe.
foreach (string path in args)
{
    var used = Assembly.LoadFrom(Path.GetFullPath(path)).GetTypes().SelectMany(t => t.GetMethods(All)).SelectMany(Awaits).ToHashSet();
    if (used.Count == 0) throw new InvalidDataException($"found no await in {path}");
    if (used.Except(covered).FirstOrDefault() is { } missing) throw new InvalidDataException($"no probe covers {missing} in {path}");
}

// The runtime must accept every async method, here and in the library.
// 11.0.1 rejects one that awaits a Task<T> call as a plain Task (dotnet/runtime#135215).
int accepted = 0;
foreach (var assembly in args.Select(path => Assembly.LoadFrom(Path.GetFullPath(path))).Prepend(typeof(Forms).Assembly))
    foreach (var type in assembly.GetTypes())
        foreach (var method in type.GetMethods(All))
        {
            if (((int)method.MethodImplementationFlags & 0x2000) == 0) continue;
            var arguments = type.GetGenericArguments().Concat(method.GetGenericArguments()).Select(_ => typeof(object).TypeHandle).ToArray();
            try { RuntimeHelpers.PrepareMethod(method.MethodHandle, arguments); }
            catch (InvalidProgramException error) { throw new InvalidDataException($"the runtime rejects {type}.{method.Name}", error); }
            if (assembly != typeof(Forms).Assembly) accepted++;
        }

int cases = 0;
var finished = new List<(string Name, Log Log, string Trace)>();
foreach (var form in Forms.All)
    foreach (bool late in form.Gated ? new[] { false, true } : [true])
        foreach (var outcome in form.Gated ? Enum.GetValues<Outcome>() : [Outcome.Result])
        {
            bool fails = form.Throws && outcome != Outcome.Result;
            string name = $"{form.Type.Name}, {(late ? "suspended" : "completed")}, {outcome}";
            foreach (bool accept in new[] { true, false })
                await Check($"{name}, filter {accept}", (o, l) => form.Body(o, l, accept),
                    !fails ? "before after finally locals" : accept ? "before filter caught finally locals" : "before filter finally",
                    fails && !accept ? Ending.Operand : Ending.Normal, form.HasResult && !fails ? Operand.Value : Operand.Unset);
            foreach (bool earlier in new[] { true, false })
                await Check($"{name}, finally after {(earlier ? "an exception" : "no exception")}", (o, l) => form.Cleanup(o, l, earlier),
                    fails ? "before" : earlier ? "before after" : "before after end",
                    fails ? Ending.Operand : earlier ? Ending.Earlier : Ending.Normal);
            await Check($"{name}, catch", form.Recover, fails ? "before" : "before after", fails ? Ending.Operand : Ending.Earlier);

            async Task Check(string what, Func<Operand, Log, Task> start, string expected, Ending ending, int value = 0)
            {
                var operand = new Operand(outcome, late);
                var log = new Log(++cases);
                if (!late) operand.Finish();
                var task = start(operand, log);
                if (!late) Require(task.IsCompleted, "suspended on a completed operand");
                else if (form.Gated)
                {
                    Require(!task.IsCompleted && log.Trace == "before", $"continued before its operand completed: {log.Trace}");
                    // Only the suspended method still refers to its locals.
                    GC.Collect();
                    GC.WaitForPendingFinalizers();
                    await Task.Run(operand.Finish);
                }
                await Task.WhenAny(task, Task.Delay(TimeSpan.FromSeconds(10)));
                Require(task.IsCompleted, "never continued");
                Require(log.Trace == expected, $"ran {log.Trace}, expected {expected}");
                if (log.Seen != null) Require(operand.Owns(log.Seen), $"the filter saw {log.Seen.GetType().Name}, not the operand's failure");
                Exception? error = null;
                try { await task; } catch (Exception e) { error = e; }
                Require(ending switch
                {
                    Ending.Normal => error == null,
                    Ending.Earlier => ReferenceEquals(error, log.Earlier),
                    _ => operand.Owns(error) && task.IsCanceled == (outcome == Outcome.Cancellation)
                }, $"ended with {error?.GetType().Name ?? "no exception"}, status {task.Status}, expected {ending}");
                if (task is Task<int> { IsCompletedSuccessfully: true } result)
                    Require(result.Result == value, $"returned {result.Result}, expected {value}");
                finished.Add((what, log, expected));
                void Require(bool ok, string message) { if (!ok) throw new InvalidDataException($"{what}: {message}"); }
            }
        }

// A second continuation could come late. Look at every trace again.
await Task.Delay(100);
foreach (var (name, log, trace) in finished)
    if (log.Trace != trace) throw new InvalidDataException($"{name}: ran again later: {log.Trace}");
Console.WriteLine($"{cases} cases over {Forms.All.Length} forms passed on {RuntimeInformation.FrameworkDescription}. They cover all awaits in {args.Length} libraries, whose {accepted} async methods the runtime accepts.");

IEnumerable<string> Awaits(MethodInfo method)
{
    if (method.GetMethodBody()?.GetILAsByteArray() is not { } il) yield break;
    for (int i = 0; i < il.Length;)
    {
        ushort code = il[i++];
        if (code == 0xfe) code = (ushort)(0xfe00 | il[i++]);
        var kind = opcodes[code].OperandType;
        if (kind == OperandType.InlineMethod)
        {
            var target = method.Module.ResolveMethod(BitConverter.ToInt32(il, i), method.DeclaringType!.GetGenericArguments(), method.GetGenericArguments())!;
            // HandleAsyncEntryPoint waits for Main and is no await.
            if (target.DeclaringType == typeof(AsyncHelpers) && target.Name != "HandleAsyncEntryPoint")
                // The result type does not matter. The type of a custom awaiter does.
                yield return target.Name == "Await" && target.IsGenericMethod ? ((MethodInfo)target).GetGenericMethodDefinition().ToString()! : target.ToString()!;
        }
        i += kind switch
        {
            OperandType.InlineNone => 0,
            OperandType.ShortInlineBrTarget or OperandType.ShortInlineI or OperandType.ShortInlineVar => 1,
            OperandType.InlineVar => 2,
            OperandType.InlineI8 or OperandType.InlineR => 8,
            OperandType.InlineSwitch => 4 + 4 * BitConverter.ToInt32(il, i),
            _ => 4
        };
    }
}

enum Outcome { Result, Failure, Cancellation }
enum Ending { Normal, Earlier, Operand }

record Form(Type Type, Func<Operand, Log, bool, Task<int>> Body, Func<Operand, Log, bool, Task> Cleanup, Func<Operand, Log, Task> Recover,
    bool HasResult, bool Throws, bool Gated);

// What a probe waits for: a task, a value or a reusable source.
sealed class Operand(Outcome outcome, bool late) : IValueTaskSource, IValueTaskSource<int>
{
    public const int Value = 42, Unset = 7;
    readonly TaskCompletionSource<int> gate = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly CancellationToken token = new(true);
    readonly IOException failure = new("operand");
    ManualResetValueTaskSourceCore<int> core = new() { RunContinuationsAsynchronously = true };

    public bool Late => late;
    public Task<int> Task => gate.Task;
    // Not a cast at the await: .NET 11.0.1 rejects that (dotnet/runtime#135215).
    public Task PlainTask => gate.Task;
    public ValueTask Plain => !late && outcome == Outcome.Result ? default : new(gate.Task);
    public ValueTask<int> Counted => !late && outcome == Outcome.Result ? new(Value) : new(gate.Task);
    public ValueTask Source => new(this, core.Version);
    public ValueTask<int> CountedSource => new(this, core.Version);

    public void Finish()
    {
        switch (outcome)
        {
            case Outcome.Result: gate.SetResult(Value); core.SetResult(Value); break;
            case Outcome.Failure: gate.SetException(failure); core.SetException(failure); break;
            default: gate.SetCanceled(token); core.SetException(new OperationCanceledException(token)); break;
        }
    }

    public bool Owns(Exception? error) => outcome == Outcome.Cancellation
        ? error is OperationCanceledException cancelled && cancelled.CancellationToken == token : ReferenceEquals(error, failure);

    int IValueTaskSource<int>.GetResult(short version) => core.GetResult(version);
    void IValueTaskSource.GetResult(short version) => core.GetResult(version);
    public ValueTaskSourceStatus GetStatus(short version) => core.GetStatus(version);
    public void OnCompleted(Action<object?> next, object? state, short version, ValueTaskSourceOnCompletedFlags flags) =>
        core.OnCompleted(next, state, version, flags);
}

sealed class Log(int seed)
{
    readonly ConcurrentQueue<string> steps = new();
    public readonly InvalidOperationException Earlier = new("earlier");
    public int Seed => seed;
    public Exception? Seen;
    public string Trace => string.Join(' ', steps);
    public void Add(string step) => steps.Enqueue(step);

    public bool Filter(Exception error, bool accept)
    {
        Seen = error;
        Add("filter");
        return accept;
    }

    public void Locals(int number, string text, (int Low, long High) pair, ReadOnlyMemory<byte> bytes) =>
        Add(number == seed && text == "text " + seed && pair == (seed + 1, (long)seed << 40) && bytes.Span.SequenceEqual((ReadOnlySpan<byte>)[2, 3])
            ? "locals" : "changed-locals");
}

// The runtime can call one runtime async method from another without a task
// between them. The library does this almost everywhere.
static class Inner
{
    public static async Task Plain(Operand operand) => await operand.PlainTask;
    public static async Task<int> Counted(Operand operand) => await operand.Task;
    public static async ValueTask PlainValue(Operand operand) => await operand.Plain;
    public static async ValueTask<int> CountedValue(Operand operand) => await operand.Counted;
}
