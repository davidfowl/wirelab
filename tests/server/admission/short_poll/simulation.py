"""Replay the short-poll schedules with scripted sockets and a manual clock."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import subprocess
import tempfile

from tests.server.simulation import listener
from .run import ARMS, variant


def main():
    template = Path(__file__).with_name("Schedule.cs.in").read_text()
    proof = [Path(__file__).with_name("Policy.lean").read_text(), "open ShortPoll"]
    for arm in ARMS:
        with tempfile.TemporaryDirectory() as folder:
            app = listener.prepare(Path(folder))
            if arm == "short":
                variant(app.parent / "IdleSlots.cs")
            (app / "Directory.Build.props").write_text(
                "<Project><PropertyGroup><StartupObject>Schedule</StartupObject></PropertyGroup></Project>")
            (app / "Schedule.cs").write_text(template.replace("@ARM@", arm))
            with redirect_stdout(StringIO()) as results:
                listener.run(app, 16)
            log = results.getvalue()
            print(log, end="")
            # With two slots stock has a one-claim budget, like .fixed.
            rule = "fixed" if arm == "stock" else "short"
            cases = re.findall(rf"^{arm} visible=(\d+) admitted=(\d+)$", log, re.M)
            if sorted(int(t) for t, _ in cases) != [110, 111, 112, 200, 201, 210, 211, 300, 301]:
                raise ValueError("missing drain boundary")
            for visible, admitted in cases:
                proof.append(f"example : second .{rule} {visible} = {admitted} := by decide")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "Admissions.lean"
        path.write_text("\n".join(proof) + "\n")
        subprocess.run(["lean", "-DwarningAsError=true", path], check=True)
    print("Lean checked 18 second admissions")


if __name__ == "__main__":
    main()
