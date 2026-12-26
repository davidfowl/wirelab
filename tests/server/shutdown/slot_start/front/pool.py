"""One owner for the parked workers. Only transform disposable .NET builds."""
from pathlib import Path

from ..variant import ROOT, instrument

HERE = Path(__file__).parent
AGGREGATE = "pool = PoolJoin.Drain(slots, launched, rollback: false);"


def configure_pool(src):
    server = src / "Server.cs"
    if server.resolve() == (ROOT / "src/csharp/Server.cs").resolve():
        raise ValueError("expected disposable sources")
    worker = "async Task ConnectionSlot(int index)"
    call = "slots[i] = ConnectionSlot(i);"
    rollback = "for (int i = 0; i < launched; i++) await slots[i];"
    changes = [
        (worker, """[AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder))]
        async ValueTask ConnectionSlot(int index)"""),
        ("new Task[settings.MaxConnections]", "new ValueTask[settings.MaxConnections]"),
        ("if (slots[i].IsCompleted) await slots[i];", """if (slots[i].IsCompleted)
                {
                    await slots[i];
                    throw new InvalidOperationException("slot exited before publication");
                }"""),
        ("pool = Task.WhenAll(slots);", AGGREGATE),
    ]
    source = server.read_text()
    if rollback in source:  # The skipped-join control has already removed it.
        changes.append((rollback, "await PoolJoin.Drain(slots, launched, rollback: true);"))
    elif 'Hooks.BeforeExit(index)' not in source:
        raise ValueError("missing rollback")
    if "Hooks.Tasks.Add" in source:
        # No AsTask conversion and no second observation of a recycled source.
        # These markers report reaching finally in fault-injection builds only.
        changes += [
            (call + " Hooks.Tasks.Add(slots[i]);", call),
            ('Hooks.Fail("setup", index);', """var exited = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            Hooks.Tasks.Add(exited.Task);
            try
            {
            Hooks.Fail("setup", index);"""),
            ("""        }
        var slots = new ValueTask""", """            }
            finally { exited.SetResult(); }
        }
        var slots = new ValueTask"""),
        ]
    instrument(server, changes)
    with server.open("a") as output:
        output.write("\n" + (HERE / "PoolJoin.cs.in").read_text())
