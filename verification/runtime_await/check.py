"""Test what the C# proofs assume about an await in a runtime async method (#288).

Builds one set of probes for each await form and runs them on the pinned
runtime, with tiered compilation and fully optimized. Then alters the probes
and requires each altered build to fail for its own reason. The two library
assemblies must be built first."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIBRARIES = [ROOT / "src/csharp/bin/Release/net11.0/Direct.dll", ROOT / "src/csharp/Http11/bin/Release/net11.0/Http11.dll"]
# name: awaited expression, has a result, passes failures on, waits for the operand
FORMS = {
    "PlainTask": ("operand.PlainTask", False, True, True),
    "CountedTask": ("operand.Task", True, True, True),
    "PlainValueTask": ("operand.Plain", False, True, True),
    "CountedValueTask": ("operand.Counted", True, True, True),
    "PlainSource": ("operand.Source", False, True, True),
    "CountedSource": ("operand.CountedSource", True, True, True),
    "InnerTask": ("Inner.Plain(operand)", False, True, True),
    "InnerCountedTask": ("Inner.Counted(operand)", True, True, True),
    "InnerValueTask": ("Inner.PlainValue(operand)", False, True, True),
    "InnerCountedValueTask": ("Inner.CountedValue(operand)", True, True, True),
    # ServerApplication.Reservation returns a grant when a task ends, however it ends.
    "Suppressed": ("operand.PlainTask.ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing)", False, False, True),
    # ServerMetrics.ObserveAsync counts how the listener task ended.
    "ConfiguredTask": ("operand.Task.ConfigureAwait(false)", True, True, True),
    "Yield": ("Task.Yield()", False, True, False),
}
AWAIT, AFTER = "            STOREawait OPERAND;\n", '            log.Add("after");\n        }\n        catch (Exception error)'
WRAPPED = "            try { STOREawait OPERAND; }\n            catch (%s) { %s }\n"
# altered build: file, original text, new text, the message it must cause
CHANGES = {
    "generated state machines": ("Await.csproj", ";runtime-async=on", "", "PlainTask.Body is not runtime async"),
    "one generated state machine": ("Program.cs", "    public static async Task Plain(", "    [RuntimeAsyncMethodGeneration(false)] public static async Task Plain(",
                                    "Inner.Plain is not runtime async"),
    "a form without a probe": ("check.py", "Suppressed", None, "no probe covers Void Await(System.Runtime.CompilerServices.ConfiguredTaskAwaitable)"),
    "a custom awaiter without a probe": ("check.py", "Yield", None, "no probe covers Void UnsafeAwaitAwaiter[YieldAwaiter]"),
    # Fixed upstream for .NET 12. When this stops failing, remove Operand.PlainTask.
    "a method the runtime rejects": ("check.py", "PlainTask", "(Task)operand.Task", "the runtime rejects PlainTask."),
    "continue before the operand completes": ("Form.cs.in", AWAIT, "            if (operand.Late) _ = OPERAND;\n            else\n" + AWAIT, "continued before its operand completed"),
    "suspend on a completed operand": ("Form.cs.in", AWAIT, "            await Task.Delay(50);\n" + AWAIT, "suspended on a completed operand"),
    "never continue": ("Form.cs.in", AWAIT, AWAIT + "            if (operand.Late) await Task.Delay(-1);\n", "never continued"),
    "lose the result": ("Form.cs.in", AWAIT, "            await OPERAND;\n", "returned 7, expected 42"),
    "lose a failure": ("Form.cs.in", AWAIT, WRAPPED % ("IOException", ""), "Failure, filter True: ran before after finally locals"),
    "replace a failure": ("Form.cs.in", AWAIT, WRAPPED % ("IOException", 'throw new IOException("operand");'), "Failure, filter True: the filter saw IOException"),
    "lose a cancellation": ("Form.cs.in", AWAIT, WRAPPED % ("OperationCanceledException", ""), "Cancellation, filter True: ran before after finally locals"),
    "turn a cancellation into a failure": ("Form.cs.in", AWAIT, WRAPPED % ("OperationCanceledException", 'throw new IOException("cancelled");'),
                                           "Cancellation, filter True: the filter saw IOException"),
    "lose the cancellation token": ("Form.cs.in", AWAIT, WRAPPED % ("OperationCanceledException", "throw new OperationCanceledException();"),
                                    "Cancellation, filter True: the filter saw OperationCanceledException"),
    "change a local": ("Form.cs.in", AFTER, "            number++;\n" + AFTER, "changed-locals"),
    "change a reference held across the await": ("Form.cs.in", AFTER, "            bytes = new([1, 2, 3]);\n" + AFTER, "changed-locals"),
    "continue twice": ("Form.cs.in", AFTER, '            log.Add("after");\n' + AFTER, "ran before after after"),
    "continue again later": ("Form.cs.in", AFTER, '            _ = Task.Run(async () => { await Task.Delay(60); log.Add("after"); });\n' + AFTER, "ran again later"),
    "filter after the finally": ("Form.cs.in", '        catch (Exception error) when (log.Filter(error, accept)) { log.Add("caught"); }\n        finally { log.Add("finally"); }\n',
                                 '        catch (Exception error) { log.Add("finally"); if (!log.Filter(error, accept)) throw; log.Add("caught"); }\n',
                                 "ran before after locals, expected before after finally"),
    "skip the finally": ("Form.cs.in", '        finally { log.Add("finally"); }\n', "", "ran before after locals"),
    "lose the exception behind a finally": ("Form.cs.in", "if (fail) throw log.Earlier;", "if (fail) return;", "finally after an exception: ended with no exception"),
    "lose the exception behind a catch": ("Form.cs.in", "            throw;\n", "", "catch: ended with no exception"),
}


def forms(template, change=None, replacement=None):
    text, table = "using System.Runtime.CompilerServices;\n\n", ""
    for name, (operand, result, throws, gated) in FORMS.items():
        if name == change:
            if replacement is None:
                continue
            operand = replacement
        text += template.replace("NAME", name).replace("STORE", "value = " if result else "").replace("OPERAND", operand)
        flags = ", ".join(str(flag).lower() for flag in (result, throws, gated))
        table += f"        new(typeof({name}), {name}.Body, {name}.Cleanup, {name}.Recover, {flags}),\n"
    return text + "static class Forms\n{\n    public static readonly Form[] All =\n    [\n" + table + "    ];\n}\n"


def run(change=None):
    file, old, new, message = CHANGES[change] if change else (None, None, None, None)
    sources = {name: (HERE / name).read_text() for name in ("Await.csproj", "Program.cs", "Form.cs.in")}
    if file in sources:
        if sources[file].count(old) != 1:
            raise ValueError(f"{change}: the original text moved")
        sources[file] = sources[file].replace(old, new)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(ROOT / "global.json", work)
        (work / "Await.csproj").write_text(sources["Await.csproj"])
        (work / "Program.cs").write_text(sources["Program.cs"])
        # One altered build needs the attribute in this file.
        shutil.copy(ROOT / "src/csharp/FixtureAsync.cs", work)
        (work / "Forms.cs").write_text(forms(sources["Form.cs.in"], *((old, new) if file == "check.py" else ())))
        built = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"], cwd=work, text=True, capture_output=True, timeout=300)
        if built.returncode:
            raise RuntimeError(f"{change}: does not build\n{built.stdout[-3000:]}")
        reports = []
        for tiered in "10":
            done = subprocess.run(["dotnet", str(work / "bin/Release/net11.0/Await.dll"), *map(str, LIBRARIES)], text=True, capture_output=True,
                                  timeout=120, env={**os.environ, "DOTNET_TieredCompilation": tiered})
            if change is None:
                if done.returncode:
                    raise AssertionError(done.stderr)
                reports.append(("Tiered: " if tiered == "1" else "Optimized: ") + done.stdout.strip())
            elif done.returncode == 0 or message not in done.stderr:
                raise AssertionError(f"{change}: expected {message!r}, got {done.returncode} {done.stderr[:500]}")
        return "\n".join(reports) if change is None else f"caught {change}: {message}"


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(run, change) for change in (None, *CHANGES)]
        for job in jobs:
            print(job.exception() or job.result(), flush=True)
        if any(job.exception() for job in jobs):
            raise SystemExit(1)
