"""Build the server adapters from a Git commit in two new directories."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from . import check
from evidence.dotnet_build import check as dotnet


def blood(root, programs):
    for name in programs:
        exe = root / name
        for args in (["check"], ["lint"], ["build", "-o", exe.name]):
            subprocess.run(["blood", *args], cwd=exe.parent, check=True, stdout=sys.stderr)
        # It names the GCC package down to the patch, which two machines need not share.
        subprocess.run(["llvm-objcopy-19", "--remove-section=.comment", exe], check=True)


def rattle(root, targets):
    subprocess.run(["bazel", "--output_user_root=" + str(root.parent / "bazel"), "--batch", "build",
                    "--lockfile_mode=error", "--remote_download_outputs=all", *targets],
                   cwd=root / "src/rattle", check=True, stdout=sys.stderr)


def build(language, revision, work, feed):
    work.mkdir()
    source = check.archive(language, revision)
    if language == "rattle":
        (work / ".tools").symlink_to((check.ROOT.parent / ".tools").resolve(strict=True))
    if language == "dotnet" and not feed:
        feed, _ = dotnet.packages(work, revision)
    roots = [work / "left", work / "longer-right"]
    for root in roots:
        root.mkdir()
        subprocess.run(["tar", "-xf", "-"], input=source, cwd=root, check=True)
        if language == "dotnet":
            subprocess.run(["bash", "scripts/build-dotnet.sh", revision, str(feed)], cwd=root,
                           env=dotnet.environment(root), check=True, stdout=sys.stderr)
        elif language == "blood":
            blood(root, check.BINARIES[language])
        else:
            rattle(root, [":hello", ":handler_checks", ":store"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=check.NAMES, required=True)
    parser.add_argument("--revision", required=True, help="full Git commit ID")
    parser.add_argument("--work", type=Path, required=True, help="new directory to retain")
    parser.add_argument("--feed", type=Path, help="existing local NuGet feed for .NET")
    args = parser.parse_args()
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        parser.error("the socket checks require Python assertions")
    if args.language == "blood" and any(os.environ.get(k) for k in
                                         ("BLOOD_DB", "BLOOD_STORE_BRANCH", "BLOOD_OBJ_CACHE")):
        parser.error("unset Blood store and object cache overrides first")
    if args.feed and args.language != "dotnet":
        parser.error("--feed is only for .NET")
    build(args.language, args.revision, args.work.resolve(), args.feed and args.feed.resolve(strict=True))
