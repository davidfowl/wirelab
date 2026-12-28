"""Split the connection loop from an active exchange in a temporary source export."""
from pathlib import Path
import sys
from textwrap import indent, dedent

from ...first_fill.writer.reconnect.frames.edit import PIN


def edit(tree, arm):
    if arm == "stock":
        return
    if arm != "step":
        raise ValueError(arm)
    path = tree / "src/csharp/Server.cs"
    source = path.read_text()
    loop = source.index("    async Task Session(")
    locals_at = source.index("            bool committed = false;", loop)
    setup = source.index("                // RFC 9112 §9.5", locals_at)
    start = source.index("                var line = await RequestLine(true);", setup)
    end = source.index("            }\n            catch (Exception ex)", start)
    cleanup = source[end:].removesuffix("        }\n    }\n}\n")
    if cleanup == source[end:] or source[start:end].count("return;") != 4 or cleanup.count("return;") != 1:
        raise ValueError("review Session exits")
    # Keep the single debit inside the original request path. Zero is a
    # terminal result, since a successfully served request has debited one.
    step = source[locals_at:setup] + """                using var pendingHead = registration;
""" + source[start:end] + """                return used;
""" + cleanup
    step = indent(dedent(step.replace("return;", "return 0;")), "        ")
    # Until the first fill succeeds, the loop owns the registration. From
    # entry to the helper its original using scope owns it. Do not handle a
    # failure writing a rejection as if it were a new request.
    initial = source[setup:start].replace("using var pendingHead =", "pendingHead =")
    path.write_text(source[:locals_at] + """            bool entered = false;
            CancellationTokenRegistration pendingHead = default;
            try
            {
                try
                {
""" + indent(initial, "    ") + """                    entered = true;
                    used = await ExchangeStep(timeout, createApplication, used, pendingHead);
                    if (used == 0) return;
                }
                finally
                {
                    if (!entered) pendingHead.Dispose();
                }
            }
            catch (Exception ex) when (!entered && ex is (InvalidDataException or Rejection))
            {
                await WriteError(ex is Rejection r ? r.Status : 400);
                return;
            }
        }
    }

    async ValueTask<uint> ExchangeStep(CancellationTokenSource timeout,
        Func<ServerApplication> createApplication, uint used, CancellationTokenRegistration registration)
    {
""" + step + "    }\n}\n")


if __name__ == "__main__":
    edit(Path(sys.argv[1]), "step")
