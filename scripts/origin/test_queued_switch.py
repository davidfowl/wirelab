"""The four nginx probes and all direct requests must reach their own generation."""
from unittest import TestCase
from unittest.mock import patch

from . import queued_switch as trial


class ManagedRollback(TestCase):
    def test_replay_requires_the_requested_pair(self):
        for rc12 in (False, True):
            pair = trial.rollout.services(rc12).targets()
            report = dict(builds=[t.identity() for t in pair],
                          template=trial.sha256(trial.driver.template().encode()).hexdigest(), nginx="wrong")
            with self.assertRaisesRegex(ValueError, "wrong inputs"):
                trial.check(report, rc12=not rc12)
            with self.assertRaisesRegex(ValueError, "wrong nginx"):
                trial.check(report, rc12=rc12)

    def test_outcomes(self):
        def totals(n):
            return dict(dict.fromkeys(trial.outcomes.COMMON, 0), HandlerTimeout=0, Completed=n)

        probes = ((0, "POST /sum"), (1, "GET /echo"), (1, "POST /sum"), (2, "GET /echo"))
        log = "".join(f"{i * 2 + 1} -{n} {request} PASSED 127.0.0.1:{8100 + i} 200 200\n"
                      for n, (i, request) in enumerate(probes, 1))
        report = dict(log=log, workers=list("012345"), final_free=trial.BUDGET,
                      switches=[dict(first_worker=0, credit_queries=3, free=trial.BUDGET) for _ in range(2)],
                      outcomes=[totals(4), totals(5), totals(1090)])
        trial.check_counts(report)
        for key, value in (("log", log.replace("8101", "8100")), ("log", log.replace("3 -3", "2 -3")),
                           ("final_free", 0), ("outcomes", [totals(4), totals(6), totals(1089)])):
            with self.subTest(key=key), patch.dict(report, {key: value}), self.assertRaises(ValueError):
                trial.check_counts(report)

    def test_trace(self):
        step = {"queue": {}}
        for tick, name in enumerate(trial.MARKS, 1):
            row = step if name in trial.rollout.MARKS else step["queue"]
            row[name] = tick
        self.assertIn("  stopped 13\n", trial.trace(step))
        with patch.dict(step["queue"], vacancy=step["first"]), self.assertRaises(ValueError):
            trial.trace(step)
