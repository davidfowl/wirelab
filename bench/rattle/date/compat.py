"""Compatibility test for the exact cache code under controlled clock jumps."""
from pathlib import Path
import io
import subprocess
import tarfile
import tempfile

from .assemble import assemble, git, CURRENT

VECTORS = r'''
use std::cell::Cell;
use std::time::Duration;

thread_local! {
    static VALUE: Cell<i64> = const { Cell::new(0) };
    static READS: Cell<u32> = const { Cell::new(0) };
    static FORMATS: Cell<u32> = const { Cell::new(0) };
}

fn sample() -> SystemTime {
    READS.set(READS.get()+1);
    if VALUE.get() < 0 {
        UNIX_EPOCH - Duration::from_nanos(1)
    } else {
        UNIX_EPOCH + Duration::from_secs(VALUE.get() as u64)
    }
}

fn check(entry: &Cache, t: i64, code: &str, expected: Option<&str>, calls: u32) {
    VALUE.set(t);
    let before = READS.get();
    let value = cached(code, Some(entry));
    assert_eq!(READS.get(), before + 1, "clock per response");
    assert_eq!(value, expected.map(|date| format!("HTTP/1.1 {}\r\nDate: {}\r\n", code, date)),
               "wrong date at {}", t);
    assert_eq!(FORMATS.get(), calls, "formatter count");
}

fn main() {
    let entry = Cache::new(None);
    const EPOCH: &str = "Thu, 01 Jan 1970 00:00:00 GMT";
    const BEFORE: &str = "Thu, 29 Feb 2024 23:59:59 GMT";
    const AFTER: &str = "Fri, 01 Mar 2024 00:00:00 GMT";
    check(&entry, 0, "200 OK", Some(EPOCH), 1);
    check(&entry, 0, "404 ", Some(EPOCH), 1);
    check(&entry, 1709251199, "201 ", Some(BEFORE), 2);
    check(&entry, 1709251200, "200 OK", Some(AFTER), 3);
    check(&entry, 1709251199, "200 OK", Some(BEFORE), 4);
    check(&entry, -1, "200 OK", None, 4);
    check(&entry, 1709251199, "200 OK", Some(BEFORE), 4);
    check(&entry, 253402300799, "200 OK", Some("Fri, 31 Dec 9999 23:59:59 GMT"), 5);
    check(&entry, 253402300800, "200 OK", None, 6);
    check(&entry, 253402300799, "200 OK", Some("Fri, 31 Dec 9999 23:59:59 GMT"), 6);
    assert_eq!(rendered(u64::MAX, &entry), None);
    let workers = (0..8).map(|i| std::thread::spawn(move || {
        let time = if i % 2 == 0 { 0 } else { 1709251199 };
        let date = if i % 2 == 0 { EPOCH } else { BEFORE };
        let entry = Cache::new(None);
        assert!(entry.get().is_none());
        for _ in 0..100 {
            check(&entry, time, "200 OK", Some(date), 1);
        }
    })).collect::<Vec<_>>();
    for worker in workers { worker.join().unwrap(); }
    assert_eq!(rendered(253402300799, &entry).unwrap().len(), 29);
    assert_eq!(FORMATS.get(), 7);
}
'''


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(old)
    return text.replace(old, new)


def check():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"src/rattle/src/date.rs"
        archive = git("archive", CURRENT, "src/rattle")
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tmp, filter="data")
        assemble(Path(tmp), True)
        code = path.read_text().replace("SystemTime::now()", "sample()")
        head = "pub fn imf(seconds: u64) -> Option<String> {"
        code = replace(code, head, head+"\n    FORMATS.set(FORMATS.get()+1);")
        mutants = {
            "rollback": ("old == seconds", "old >= seconds", "wrong date at 1709251199"),
            "tick": ("old == seconds", "old == seconds || old + 1 == seconds", "wrong date at 1709251200"),
            "miss": ("old == seconds", "old == seconds && false", "formatter count"),
            "epoch": ("entry.get()", "entry.get().or(Some((0, [0; 29])))", "wrong date at 0"),
        }
        for name in ("normal", *mutants):
            source = code
            if name in mutants:
                old, new, expected = mutants[name]
                source = replace(code, old, new)
            path.write_text(source + VECTORS)
            exe = Path(tmp)/"probe"
            subprocess.run(["rustc", "--edition=2021", path, "-o", exe], check=True)
            result = subprocess.run([exe], capture_output=True, text=True, timeout=10)
            if name in mutants:
                if result.returncode == 0 or expected not in result.stderr:
                    raise ValueError((name, result.stderr))
                print(name, "caught", expected)
            else:
                result.check_returncode()
                print("compatibility clock and worker checks passed")


if __name__ == "__main__":
    check()
