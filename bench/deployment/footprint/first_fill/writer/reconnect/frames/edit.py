"""Apply one private reader experiment to a clean export of the same server."""
from pathlib import Path
import sys

from ..idle.edit import PIN, edit as option

ARMS = ("stock", "idle", "caller")


def edit(tree, arm):
    if arm == "stock":
        return
    if arm == "idle":
        return option(tree)
    if arm != "caller":
        raise ValueError(arm)

    src = tree / "src/csharp"
    changes = (
        ("Wire.cs", """    async ValueTask Fill()
    {
        if (pos < end)
        {
            Arrive();
            return;
        }""", """    async ValueTask Fill()
    {
        if (!await TryFill()) throw new EndOfStreamException();
    }

    async ValueTask<bool> TryFill()
    {
        if (pos < end)
        {
            Arrive();
            return true;
        }"""),
        ("Wire.cs", """        if (end == 0) throw new EndOfStreamException();
        Arrive();""", """        if (end == 0) return false;
        Arrive();
        return true;"""),
        ("Server.cs", """                await Fill();
                var line = await RequestLine(true);""", """                // RFC 9112 §9.3. Only an idle close can return normally.
                if (!await TryFill())
                {
                    if (active) throw new EndOfStreamException();
                    return;
                }
                var line = await RequestLine(true);"""),
    )
    for name, before, after in changes:
        path = src / name
        text = path.read_text()
        if text.count(before) != 1:
            raise ValueError(f"review {name}")
        path.write_text(text.replace(before, after))


if __name__ == "__main__":
    edit(Path(sys.argv[1]), sys.argv[2])
