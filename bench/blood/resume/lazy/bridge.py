"""Challenge the three generated Blood helpers against the Lean decisions."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import CODE, check_source, prepare

HERE = Path(__file__).parent


def check():
    check_source()
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Remember.lean"],
                                   text=True, timeout=90).splitlines()
    if len(rows) != 20:
        raise ValueError("save schedule")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "tree").mkdir()
        prepare(root / "tree", "lazy", False)
        wire = root / "tree/src/blood"
        room = (wire/"room.blood").read_text()
        shutdown = (wire/"shutdown.blood").read_text()
        idle = (wire/"idle.blood").read_text()
        if not (room.endswith(CODE) and "used: u32,\n    line_start: u32" in room and
                "if remember_line(visit.parked, visit.head.len(), visit.upload is .Some(_)) {\n"
                "        guest.line_start = saved_line(visit.line_start)\n    }" in shutdown and
                shutdown.count("guest.line_start =") == 1 and "guest.used = saved_count(visit.used)" in shutdown and
                "let start = if seen == 0 { 0 } else { visit.line_start }" in idle):
            raise ValueError("caller changed")
        unit = root / "unit"
        unit.mkdir()
        (unit / "package.blood").write_bytes((wire/"package.blood").read_bytes())
        faulty = CODE.replace("fn ", "fn wrong_").replace(" && !upload", " || (upload && parked)")
        faulty = faulty.replace("start.to_u32()", "(start % 65536).to_u32()")
        faulty = faulty.replace("used.to_u32()", "(used % 64).to_u32()")
        checks = ["namespace wire", CODE, faulty, 'test "count and lazy cursor match their bounds" {']
        for row in rows:
            parked, size, upload, expected = row.split()
            args = f"({parked}, {size}, {upload})"
            wrong = "true" if parked == upload == "true" else expected
            checks.append(f"    assert remember_line{args} == {expected}")
            checks.append(f"    assert wrong_remember_line{args} == {wrong}")
        for name, samples, modulus in (
            ("count", (0, 1, 63, 64, 98, 99, 100), 64),
            ("line", (0, 1, 8192, 65535, 65536, 73730), 65536),
        ):
            for x in samples:
                checks.append(f"    assert saved_{name}({x}).to_u64() == {x}")
                checks.append(f"    assert wrong_saved_{name}({x}).to_u64() == {x % modulus}")
        (unit/"check.blood").write_text("\n".join([*checks, "}", ""]))
        subprocess.run(["blood", "--db", root/"db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print("20 save decisions, 7 counts, 6 offsets. Faults differ on 5, 4 and 2 respectively.")


if __name__ == "__main__":
    check()
