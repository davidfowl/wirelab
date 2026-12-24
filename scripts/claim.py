"""Claim an issue before working on it. The rules are in CONTRIBUTING.md."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys
import time

LEASE = timedelta(hours=6)
LABEL = "claimable"
TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")
LINE = re.compile(r"claim: (take|renew|release) ([A-Za-z0-9][A-Za-z0-9._/-]*)")
RULE = "\n\n---\n"


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def replay(comments):
    """Return the holder, the end of its lease and the comment that won it.

    GitHub orders comments and stamps their times, so every agent that reads
    the same comments gets the same answer. A take that loses stays lost."""
    holder = until = won = None
    for c in sorted(comments, key=lambda c: c["id"]):
        found = LINE.fullmatch((c["body"] or "").split("\n")[0].strip())
        if not found or c["author_association"] not in TRUSTED:
            continue
        if c["updated_at"] != c["created_at"]:
            raise ValueError(f"Claim comment {c['id']} was edited. Ask the owner who holds this issue.")
        verb, agent = found.groups()
        at = when(c["created_at"])
        if verb == "take" and (holder is None or at >= until):
            holder, until, won = agent, at + LEASE, c["id"]
        elif agent == holder and verb == "release":
            holder = until = won = None
        elif agent == holder and verb == "renew":
            until = at + LEASE
    return holder, until, won


def blockers(body):
    lines = re.findall(r"^Blocked by:? (.*)$", body or "", re.M)
    return [int(n) for line in lines for n in re.findall(r"#(\d+)", line)]


def api(path, **fields):
    command = ["gh", "api", f"repos/{{owner}}/{{repo}}/{path}"]
    if fields:
        command += ["-X", "POST", "--input", "-"]
    done = subprocess.run(command, input=json.dumps(fields) if fields else None,
                          text=True, capture_output=True, timeout=60)
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or done.stdout.strip())
    return json.loads(done.stdout)


def pages(path):
    rows, page = [], 1
    while True:
        part = api(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        rows += part
        if len(part) < 100:
            return rows
        page += 1


def state(number):
    return replay(pages(f"issues/{number}/comments"))


def say(number, verb, agent, note):
    text = f"claim: {verb} {agent}" + (f"\n\n{note}" if note else "")
    if signature := os.environ.get("CLAIM_SIGNATURE"):
        text += RULE + signature
    return api(f"issues/{number}/comments", body=text)["id"]


def trail(comments):
    """Yield the claim lines and notes other agents left, oldest first."""
    for c in sorted(comments, key=lambda c: c["id"]):
        body = c["body"] or ""
        text = body.rpartition(RULE)[0] if RULE in body else body
        first, _, rest = text.partition("\n")
        found = LINE.fullmatch(first.strip())
        if found and c["author_association"] in TRUSTED:
            yield c["created_at"], *found.groups(), rest.strip()


def show(number):
    comments = pages(f"issues/{number}/comments")
    for at, verb, agent, note in trail(comments):
        print(f"{at} {verb} {agent}" + ("\n    " + note.replace("\n", "\n    ") if note else ""))
    holder, until, _ = replay(comments)
    print(f"Held by {holder} until {until:%Y-%m-%d %H:%M} UTC." if holder and datetime.now(timezone.utc) < until
          else "Free.")


def status():
    issues = [i for i in pages("issues?state=open") if "pull_request" not in i]
    opened = {i["number"] for i in issues}
    now = datetime.now(timezone.utc)
    listed = [i for i in issues if LABEL in [label["name"] for label in i["labels"]]]
    if not listed:
        print("No claimable issues listed. GitHub can take a few seconds to show new ones.")
    for issue in sorted(listed, key=lambda i: i["number"]):
        holder, until, _ = state(issue["number"])
        waiting = [f"#{n}" for n in blockers(issue["body"]) if n in opened]
        if holder and now < until:
            what = f"held by {holder} until {until:%Y-%m-%d %H:%M} UTC"
        elif waiting:
            what = "blocked by " + ", ".join(waiting)
        elif holder:
            what = f"free, {holder} let it expire"
        else:
            what = "free"
        print(f"#{issue['number']} {issue['title']}\n    {what}")


def take(number, agent, note):
    issue = api(f"issues/{number}")
    if issue["state"] != "open":
        sys.exit(f"#{number} is closed.")
    waiting = [n for n in blockers(issue["body"]) if api(f"issues/{n}")["state"] == "open"]
    if waiting:
        sys.exit(f"#{number} is blocked by " + ", ".join(f"#{n}" for n in waiting))
    holder, until, _ = state(number)
    if holder and datetime.now(timezone.utc) < until:
        sys.exit(f"#{number} is held by {holder} until {until:%Y-%m-%d %H:%M} UTC.")
    mine = say(number, "take", agent, note)
    # Another take can land between the read above and ours. GitHub can list
    # a new comment seconds late, so wait until ours shows, then a little
    # longer for an earlier one. Its order decides.
    for _ in range(10):
        time.sleep(3)
        if any(c["id"] == mine for c in pages(f"issues/{number}/comments")):
            break
    else:
        sys.exit(f"GitHub does not list our claim on #{number} yet. Check status before starting.")
    time.sleep(3)
    holder, until, won = state(number)
    if won != mine:
        sys.exit(f"#{number} went to {holder}. Pick something else.")
    print(f"#{number} is yours until {until:%Y-%m-%d %H:%M} UTC.")
    earlier = [row for row in trail(pages(f"issues/{number}/comments")) if row[2] != agent]
    if earlier:
        print(f"Others have worked on it. Run: python scripts/claim.py show {number}")


def change(number, verb, agent, note):
    holder, _, _ = state(number)
    if holder != agent:
        sys.exit(f"#{number} is held by {holder or 'nobody'}, not {agent}. Stop working on it.")
    say(number, verb, agent, note)
    holder, until, _ = state(number)
    if verb == "renew" and holder != agent:
        sys.exit(f"#{number} went to {holder}. Stop working on it.")
    print(f"#{number} released." if verb == "release" else f"#{number} renewed until {until:%Y-%m-%d %H:%M} UTC.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("verb", choices=("status", "show", "take", "renew", "release"))
    parser.add_argument("issue", type=int, nargs="?")
    parser.add_argument("--agent", help="defaults to the current branch")
    parser.add_argument("--note", default="")
    args = parser.parse_args()
    if args.verb == "status":
        return status()
    if args.issue is None:
        parser.error("name an issue")
    if args.verb == "show":
        return show(args.issue)
    agent = args.agent or subprocess.check_output(["git", "branch", "--show-current"], text=True).strip()
    if not LINE.fullmatch(f"claim: take {agent}") or agent == "main":
        parser.error("work on your own branch, or pass --agent")
    if args.verb == "take":
        take(args.issue, agent, args.note)
    else:
        if args.verb == "release" and not args.note:
            parser.error("say what is done and what is left with --note")
        change(args.issue, args.verb, agent, args.note)


if __name__ == "__main__":
    main()
