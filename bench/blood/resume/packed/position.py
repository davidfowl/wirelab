"""Run the packed listener's three exact helpers against Lean, with two faults."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import CODE, prepare

HERE = Path(__file__).parent


def check():
    lines = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Position.lean"],
                                    text=True).splitlines()
    if len(lines) != 36:
        raise ValueError("boundary sample count")
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "source"
        source.mkdir()
        prepare(source, "packed", False)
        wire = source / "src/blood"
        if not (wire / "room.blood").read_text().endswith(CODE):
            raise ValueError("missing helpers")
        unit = Path(tmp) / "unit"
        unit.mkdir()
        (unit / "package.blood").write_bytes((wire / "package.blood").read_bytes())
        controls = CODE[CODE.index("priv fn seat_of"):].replace("fn ", "fn narrow_")
        controls = controls.replace("% 65536", "% 256").replace("/ 65536", "/ 65536 % 65536")
        assertions = ["namespace wire", CODE, controls, 'test "saved place and cursor agree with Lean" {']
        lost_place = lost_start = 0
        for i, line in enumerate(lines):
            place, start, word, seat, offset = map(int, line.split())
            name = f"word_{i}"
            lost_place += seat >= 256
            lost_start += offset >= 65536
            assertions.extend([
                f"    let {name} = save_position({place}, {start})",
                f"    assert {name} == {word}",
                f"    assert seat_of({name}) == {seat} && start_of({name}) == {offset}",
                f"    assert (narrow_seat_of({name}) == {seat}) == {str(seat < 256).lower()}",
                f"    assert (narrow_start_of({name}) == {offset}) == {str(offset < 65536).lower()}",
            ])
        (unit / "position.blood").write_text("\n".join([*assertions, "}", ""]))
        subprocess.run(["blood", "--db", str(unit/"db"), "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print(len(lines), "native positions and Lean agree, truncated place and start differ",
          lost_place, lost_start)


if __name__ == "__main__":
    check()
