"""Keep the complete head and quota loop together in a disposable export."""
from pathlib import Path
import sys

from ..edit import PIN


def edit(tree, arm):
    if arm == "stock":
        return
    if arm != "step":
        raise ValueError(arm)
    path = tree / "src/csharp/Server.cs"
    source = path.read_text()
    loop = source.index("    async Task Session(")
    first = source.index("                bool buffer = handling == BodyHandling.Buffer;", loop)
    end = source.index("                if (!await response) return;", first)
    catch = source.index("            }\n            catch (Exception ex)", end)
    if source[end:catch].strip().splitlines() != ["if (!await response) return;", "                if (head.Close) return;"]:
        raise ValueError("review response exits")
    # Pass the result of the admission decision. Keep the pending handler
    # and its reservation under the one original outer finally.
    call = """                if (!await FinishExchange(app, head, headers, timeout, handling, mode, length,
                        sendContinue, allowed, used)) return;
"""
    tail = source[first:end].replace("LastReply(close || allowed,", "LastReply(head.Close || allowed,")
    if tail.count("LastReply(head.Close || allowed,") != 1:
        raise ValueError("review close decision")
    section = "".join(line[4:] for line in tail.splitlines(keepends=True))
    helper = """
    async ValueTask<bool> FinishExchange(ServerApplication app, RequestHead head, HttpField[]? headers,
        CancellationTokenSource timeout, BodyHandling handling, Mode mode, int length,
        bool sendContinue, bool allowed, uint used)
    {
        bool committed = false;
        try
        {
""" + section + """            return await response && !head.Close;
        }
        catch (Exception ex) when (committed && ex is (InvalidDataException or Rejection))
        {
            // The reply has started. The caller must not write another.
            return false;
        }
    }
"""
    if not source.endswith("}\n"):
        raise ValueError("review Wire closing brace")
    path.write_text(source[:first] + call + source[catch:-2] + helper + "}\n")


if __name__ == "__main__":
    edit(Path(sys.argv[1]), "step")
