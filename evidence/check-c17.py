"""Conservative changes to C decisions must fail at their intended assertions.

Compile one changed translation unit in a temporary directory. Neither
compilation failure, a different assertion nor a timeout counts as detection.
"""
import argparse
import os
from pathlib import Path
import resource
import signal
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / "src/c"
READER = "reader syntax framing body target options exchange".split()
CONNECTION = ["connection", "echo"]
# (unit, original, replacement, observer, required assertion fragment)
CASES = {
    "method-status": ("syntax", "? 501 : 400", "? 414 : 400", "scan",
                      "wl_long_status(&s) == 501"),
    "target-status": ("syntax", "? 414 : 400", "? 400 : 400", "scan",
                      "wl_long_status(&s) == 414"),
    "one-letter-field": ("syntax", "c->pos - first == 1", "c->pos - first <= 2", "scan",
                         "field.name.len == 1"),
    "version-text": ("connection", "if (status == 505) reply.content",
                     "if (false) reply.content", "connection", "c.pending.len == sizeof required - 1"),
    "line-limit": ("reader", "len >= WL_LINE", "len >= WL_LINE - 1", "scan",
                   "wl_long_status(&s) == 414"),
    "field-count": ("reader", "s->count >= WL_FIELDS +", "s->count >= WL_FIELDS - 1 +", "scan",
                    "WL_FIELDS * 4, true) == WL_MORE"),
    "section-size": ("reader", "s->used >= WL_SECTION", "s->used >= WL_SECTION - 1", "scan",
                     "WL_SECTION, false) == WL_COMPLETE"),
    "line-split": ("reader", "if (result != WL_MORE) return result;",
                   "if (result != WL_MORE) { input->pos = input->n; return result; }",
                   "scan", "c.data + c.pos == wire + end"),
    "transfer-parameter": ("options", "parameters(&c, true)", "parameters(&c, false)", "head",
                           "status == WL_MORE"),
    "authority-form": ("target", "out->form = WL_AUTHORITY;", "return 400;", "target",
                       "status == (expected ? expected : WL_COMPLETE)"),
    "switch-screen": ("exchange", "return wl_eligible_table[index];",
                      "return !tunnel && wl_eligible_table[index];", "exchange", "choice) == expected"),
    "handoff-gate": ("exchange", "wl_publish_table[index] ?", "wl_publish_table[index] && !done ?",
                     "exchange", "&x) == expected"),
    "pipeline": ("exchange", "wl_reuse_table[index] ?", "wl_reuse_table[index] && !done ?",
                 "exchange", "&x) == expected"),
    "body-budget": ("connection", "if (left < bytes)", "if (left <= bytes)", "connection",
                    "left == 0"),
    "body-storage": ("connection", "if (cap > c->charge) cap = c->charge;",
                     "if (cap > c->charge) cap = c->charge + 1;", "connection", "c.capacity == 3"),
    "grant": ("connection", "if (c->head.options.invitation &&",
              "if (c->head.options.invitation == 2 &&", "connection", "c.stage == WL_GRANT"),
    "body-rate": ("connection", "(c->size / 65536)", "(c->size / 65537)", "connection",
                  "c.deadline == 31001"),
    "write-deadline": ("connection", "sent > c->output.len || now >= c->deadline",
                       "sent > c->output.len || now + 1 >= c->deadline", "connection",
                       "wl_written(&c, 1, 60999)"),
}


def check(work, reader):
    units = READER if reader else READER + CONNECTION
    flags = [os.environ.get("CC", "cc"), "-std=c17", "-Wall", "-Wextra", "-Wpedantic",
             "-Werror", "-pthread", "-O2", "-I", str(SOURCE)]
    env = dict(os.environ, LC_ALL="C")
    objects = {unit: work / (unit + ".o") for unit in units}
    for unit, obj in objects.items():
        subprocess.run([*flags, "-c", SOURCE / (unit + ".c"), "-o", obj], check=True)

    def run(test, changed=None):
        exe = work / "observe"
        inputs = [work / "change.o" if name == changed else obj for name, obj in objects.items()]
        subprocess.run([*flags, SOURCE / ("test_" + test + ".c"), *inputs, "-o", exe], check=True)
        return subprocess.run([exe], cwd=work, env=env, text=True, capture_output=True, timeout=10)

    failures = []
    passed = set()
    for name, (unit, old, new, test, witness) in CASES.items():
        if unit not in units:
            continue
        if test not in passed:
            run(test).check_returncode()
            passed.add(test)
        original = (SOURCE / (unit + ".c")).read_text()
        if original.count(old) != 1:
            raise ValueError(f"{name} expected one source site")
        path = work / "change.c"
        path.write_text(original.replace(old, new))
        subprocess.run([*flags, "-c", path, "-o", work / "change.o"], check=True)
        result = run(test, unit)
        if result.returncode != -signal.SIGABRT or witness not in result.stderr:
            failures.append(f"{name} missed its witness in {test}: {result.stderr}")
            continue
        print(f"{name} detected by {test}", flush=True)
    if failures:
        raise RuntimeError("\n".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", action="store_true")
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder), args.reader)
