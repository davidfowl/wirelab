from datetime import datetime, timedelta, timezone
import itertools
import unittest
from unittest import mock

from scripts.claim import LEASE, RULE, blockers, replay, take, trail

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def log(*rows):
    made = []
    for i, (after, text) in enumerate(rows):
        at = (START + after).strftime("%Y-%m-%dT%H:%M:%SZ")
        made.append(dict(id=i + 1, body=text + "\n\nnote", created_at=at, updated_at=at, author_association="OWNER"))
    return made


class ClaimTest(unittest.TestCase):
    def holds(self, rows, agent, won=None):
        holder, _, winner = replay(rows)
        self.assertEqual(agent, holder)
        if won:
            self.assertEqual(won, winner)

    def test_one_winner_in_any_read_order(self):
        rows = log((0 * HOUR, "claim: take a"), (0 * HOUR, "claim: take b"), (0 * HOUR, "claim: take c"))
        for order in itertools.permutations(rows):
            self.holds(order, "a", 1)

    def test_same_name_cannot_win_twice(self):
        # Two sessions on one branch must not both believe they won.
        self.holds(log((0 * HOUR, "claim: take a"), (0 * HOUR, "claim: take a")), "a", 1)

    def test_loser_is_not_promoted(self):
        self.holds(log((0 * HOUR, "claim: take a"), (HOUR, "claim: take b"), (2 * HOUR, "claim: release a")), None)

    def test_only_the_holder_can_release_or_renew(self):
        take = (0 * HOUR, "claim: take a")
        self.holds(log(take, (HOUR, "claim: release b")), "a")
        self.holds(log(take, (5 * HOUR, "claim: renew b"), (LEASE, "claim: take c")), "c")

    def test_lease_boundary_and_renewal(self):
        second = timedelta(seconds=1)
        first = (0 * HOUR, "claim: take a")
        self.holds(log(first, (LEASE - second, "claim: take b")), "a")
        self.holds(log(first, (LEASE, "claim: take b")), "b")
        self.holds(log(first, (5 * HOUR, "claim: renew a"), (LEASE, "claim: take b")), "a")
        # Nobody took it, so a late renewal still counts.
        self.holds(log(first, (LEASE + HOUR, "claim: renew a"), (LEASE + 2 * HOUR, "claim: take b")), "a")
        # A renewal cannot win back work that another agent has taken.
        self.holds(log(first, (LEASE, "claim: take b"), (LEASE + HOUR, "claim: renew a")), "b")

    def test_prose_and_strangers_do_not_count(self):
        rows = log((0 * HOUR, "I will claim: take a"), (0 * HOUR, "claim: take b"))
        rows[1]["author_association"] = "NONE"
        self.holds(rows, None)

    def test_edited_claim_stops(self):
        rows = log((0 * HOUR, "claim: take a"))
        rows[0]["updated_at"] = "2026-01-01T00:00:01Z"
        with self.assertRaises(ValueError):
            replay(rows)

    def test_claim_landing_before_ours_wins(self):
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        comments, hidden = [], []

        def post(text):
            comments.append(dict(id=len(comments) + 1, body=text, created_at=now, updated_at=now,
                                 author_association="OWNER"))
            return comments[-1]

        def api(path, **fields):
            if fields:
                # The issue was free when we read it. Another agent gets in first.
                if rival:
                    post("claim: take rival")
                    # The listing omits both new comments twice.
                    hidden.extend([1, 1])
                return post(fields["body"])
            if "comments" in path and hidden:
                hidden.pop()
                return comments[:-2]
            return list(comments) if "comments" in path else dict(state="open", body="")

        with mock.patch("scripts.claim.api", api), mock.patch("time.sleep"), mock.patch("builtins.print"):
            rival = True
            with self.assertRaisesRegex(SystemExit, "went to rival"):
                take(1, "ours", "")
            count = len(comments)
            with self.assertRaisesRegex(SystemExit, "held by rival"):
                take(1, "ours", "")
            self.assertEqual(count, len(comments))
            comments.clear()
            rival = False
            take(1, "ours", "")

    def test_trail_keeps_notes_without_the_footer(self):
        rows = log((0 * HOUR, "claim: take a"), (0 * HOUR, "Unrelated"), (HOUR, "claim: release a"))
        rows[2]["body"] = "claim: release a\n\nDone: x\nNext: y" + RULE + "Signed by a tool"
        rows[0]["body"] = "claim: take a" + RULE + "Signed by a tool"
        self.assertEqual([("take", "a", ""), ("release", "a", "Done: x\nNext: y")],
                         [row[1:] for row in trail(rows)])

    def test_blockers(self):
        self.assertEqual([4, 5], blockers("Text #9\nBlocked by: #4, #5\nTouches: x"))


if __name__ == "__main__":
    unittest.main()
