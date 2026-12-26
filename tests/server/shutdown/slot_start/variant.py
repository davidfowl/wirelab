"""Apply a launch barrier to a disposable copy of the server only."""
from tests.server.admission.probe import instrument, ROOT

LOOP = """for (int i = 0; i < slots.Length; i++) slots[i] = ConnectionSlot(i);
        await Task.WhenAll(slots);"""

GATED = """int launched = 0;
        Task pool;
        try
        {
            for (int i = 0; i < slots.Length; i++)
            {
                slots[i] = ConnectionSlot(i);
                // Successful setup cannot finish until publication.
                if (slots[i].IsCompleted) await slots[i];
                launched++;
            }
            pool = Task.WhenAll(slots);
        }
        catch
        {
            ready.SetResult(false);
            for (int i = 0; i < launched; i++) await slots[i];
            throw;
        }
        ready.SetResult(true);
        await pool;"""


def apply(path, arm, hooks):
    if path.resolve() == (ROOT / "src/csharp/Server.cs").resolve():
        raise ValueError("expected disposable sources")
    if arm not in ("stock", "inline", "async"):
        raise ValueError("unexpected launch policy")
    if arm != "stock":
        option = "TaskCreationOptions.RunContinuationsAsynchronously" if arm == "async" else ""
        declaration = "async Task ConnectionSlot(int index)"
        setup = "var slot = idle.Add(index);"
        instrument(path, [
            (declaration, f"var ready = new TaskCompletionSource<bool>({option});\n        " + declaration),
            (setup, setup + "\n            if (!await ready.Task) return;"),
            (LOOP, GATED),
        ])
    if hooks:
        instrument(path, [
            ("var slot = idle.Add(index);", 'Hooks.Fail("setup", index); var slot = idle.Add(index);'),
            ("slots[i] = ConnectionSlot(i);",
             '{ Hooks.Fail("invoke", i); slots[i] = ConnectionSlot(i); Hooks.Tasks.Add(slots[i]); }'),
            ("try { accepted = await listener.AcceptAsync(accepting); }",
             "try { Interlocked.Increment(ref Hooks.Attempts); accepted = await listener.AcceptAsync(accepting); }"),
        ])
