"""Use one native store and budget, with one, two or four independent watches."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .share_build import MAIN, spacing, switch

HOST = """
priv fn host(fd: u32, workers: u16, slots: u16, app: Store, budget: view wire.RequestBodyBudget)
    needs { std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks } {
    let options = wire.ServerOptions { workers, connections: slots }
    let listener = std.os.from_raw(fd.to_i32())
    let result = try budget.listen_on(move listener, options, app)
    assert result is .Ok(_)
}

pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let args = std.os.args()
        if args.len() != 2 && args.len() != 3 && args.len() != 5 { return 2 }
        let capacity = std.num.parse_u16(args[0]) ?? 0
        if capacity != 512 && capacity != 1024 { return 2 }
        let fds: Vec<u32> = []
        for i in 1..args.len() {
            let fd = std.num.parse_u32(args[i]) ?? 0
            if fd < 3 || fd > 2147483647 { return 2 }
            for j in 0..fds.len() { if fds[j] == fd { return 2 } }
            fds.push(fd)
        }
        let app = open_store()
        defer close_store(move app)
        let budget = wire.RequestBodyBudget.new(134217728)
        if fds.len() == 1 {
            host(fds[0], 8, capacity, app, budget)
        } else if fds.len() == 2 {
            let a = fds[0]
            scope {
                let first = fork { host(a, 4, capacity / 2, app, budget) }
                host(fds[1], 4, capacity / 2, app, budget)
                std.tasks.Task.join_ok(move first)
            }
        } else {
            let a = fds[0]
            let b = fds[1]
            let c = fds[2]
            scope {
                let first = fork { host(a, 2, capacity / 4, app, budget) }
                let second = fork { host(b, 2, capacity / 4, app, budget) }
                let third = fork { host(c, 2, capacity / 4, app, budget) }
                host(fds[3], 2, capacity / 4, app, budget)
                std.tasks.Task.join_ok(move first)
                std.tasks.Task.join_ok(move second)
                std.tasks.Task.join_ok(move third)
            }
        }
        0
    }
}
"""


def build(out, stable=False):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = subprocess.check_output(["git", "archive", spacing.BASE if stable else MAIN, "*.blood"], cwd=spacing.ROOT)
        subprocess.run(["tar", "-xC", root], input=files, check=True)
        if stable:
            room = root / "src/blood/room.blood"
            room.write_text(switch(room.read_text(), same=True, trace=False))
        app = root / "comparison/boundary/blood"
        main = app / "main.blood"
        prefix, _ = main.read_text().split("pub fn main()")
        main.write_text(prefix + HOST)
        db = root / "db"
        db.mkdir()
        for args in (["check"], ["lint"], ["build", "-o", out]):
            subprocess.run(["blood", "--db", db, *args], cwd=app, check=True)
        print(sha256(out.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stable", action="store_true")
    args = parser.parse_args()
    build(args.output.resolve(), args.stable)
