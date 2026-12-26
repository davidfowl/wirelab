"""Use the shipping gate directly. Restore the old loop only for comparisons."""
from tests.server.admission.probe import instrument, ROOT

LOOP = """for (int i = 0; i < slots.Length; i++) slots[i] = ConnectionSlot(i);
        await Task.WhenAll(slots);"""

GATE = "var ready = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);"
LAUNCH = "var launch = ready.Task;"
WAIT = "if (!await launch) return;"


def apply(path, arm, hooks):
    if path.resolve() == (ROOT / "src/csharp/Server.cs").resolve():
        raise ValueError("expected disposable sources")
    if arm not in ("stock", "inline", "async"):
        raise ValueError("unexpected launch policy")
    source = path.read_text()
    if any(source.count(text) != 1 for text in (GATE, LAUNCH, WAIT)):
        raise ValueError("expected one shipping gate")
    if arm == "stock":
        start = source.index("int launched = 0;")
        end = source.index("await pool;", start) + len("await pool;")
        instrument(path, [(GATE, ""), (LAUNCH, ""), (WAIT, ""), (source[start:end], LOOP)])
    elif arm == "inline":
        instrument(path, [(GATE, "var ready = new TaskCompletionSource<bool>();")])
    if hooks:
        if arm != "stock":
            instrument(path, [
                ("pool = Task.WhenAll(slots);",
                 'Hooks.Fail("aggregate", launched); pool = Task.WhenAll(slots);'),
                ("ready.SetResult(true);", 'Hooks.Fail("publish", launched); ready.SetResult(true);'),
            ])
        instrument(path, [
            ("var slot = idle.Add(index);", 'Hooks.Fail("setup", index); var slot = idle.Add(index);'),
            ("slots[i] = ConnectionSlot(i);",
             '{ Hooks.Fail("invoke", i); slots[i] = ConnectionSlot(i); Hooks.Tasks.Add(slots[i]); }'),
            ("try { accepted = await listener.AcceptAsync(accepting); }",
             "try { Interlocked.Increment(ref Hooks.Attempts); accepted = await listener.AcceptAsync(accepting); }"),
        ])
