"""Local publication checks. Never echo the input, filenames or Git diagnostics."""
import argparse
import re
import subprocess
import sys
import tempfile

MARKER = re.compile(
    rb"\b(?:private[\s_-]+(?:draft|disclosure|report)|confidential[\s_-]+(?:disclosure|report)"
    rb"|embargo(?:ed)|under\s+embargo|not\s+for\s+(?:distribution|publication)"
    rb"|do\s+not\s+(?:disclose|publish)(?=[.:!\r\n]|$|\s+(?:this|until|before)\b))\b",
    re.I,
)
GIT = ["git", "--no-replace-objects"]
OID = re.compile(rb"(?:[a-f0-9]{40}|[a-f0-9]{64})")


class Restricted(Exception):
    pass


def check_text(data):
    if MARKER.search(data):
        raise Restricted


def git(*args, data=None):
    return subprocess.check_output([*GIT, *args], input=data, stderr=subprocess.DEVNULL).strip()


def check_tree(tree, width):
    # An existing harmless blob can be reused under a restricted name.
    # Read raw tree entries rather than trusting rev-list's one path per blob.
    offset = 0
    while offset < len(tree):
        end = tree.index(b"\0", offset)
        _mode, name = tree[offset:end].split(b" ", 1)
        if name.lower() == b"private" or b".private." in name.lower():
            raise Restricted
        check_text(name)
        offset = end + 1 + width
    if offset != len(tree):
        raise ValueError


def objects(revisions):
    if git("rev-parse", "--is-shallow-repository") != b"false":
        raise ValueError
    # Only object IDs go to the temporary file. Stream one object at a time.
    with tempfile.TemporaryFile() as ids:
        subprocess.run([*GIT, "rev-list", "--objects", "--no-object-names", *revisions],
                       stdout=ids, stderr=subprocess.DEVNULL, check=True)
        ids.seek(0)
        with subprocess.Popen([*GIT, "cat-file", "--batch"], stdin=ids, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                for line in proc.stdout:
                    oid, kind, size = line.split()
                    data = proc.stdout.read(int(size))
                    if len(data) != int(size) or proc.stdout.read(1) != b"\n":
                        raise ValueError
                    if kind == b"tree":
                        check_tree(data, len(oid) // 2)
                    else:
                        check_text(data)
            except (OSError, ValueError, Restricted, KeyboardInterrupt):
                proc.kill()
                raise
            if proc.wait():
                raise ValueError


def push(lines):
    for line in lines:
        local, new, remote, old = line.split()
        if not (OID.fullmatch(new) and OID.fullmatch(old) and len(new) == len(old)):
            raise ValueError
        if not new.strip(b"0"):
            continue
        check_text(local)
        check_text(remote)
        # For a new branch, walk the complete history, including merge parents.
        revisions = [new.decode()]
        if old.strip(b"0"):
            revisions.append("^" + old.decode())
        objects(revisions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("text", "staged", "push", "history"))
    mode = parser.parse_args().mode
    try:
        if mode == "text":
            check_text(sys.stdin.buffer.read())
        elif mode == "staged":
            objects([git("write-tree").decode()])
        elif mode == "history":
            objects(["--all"])
        else:
            push(sys.stdin.buffer)
    except Restricted:
        sys.exit("Sharing stopped. Review restricted material privately under AGENTS.md.")
    except (OSError, ValueError, subprocess.CalledProcessError):
        sys.exit("Publication check incomplete. Verify local Git objects and inputs before sharing.")


if __name__ == "__main__":
    main()
