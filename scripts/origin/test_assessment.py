"""Offline controls for #535. Keep the original rollout verdict and raw observations."""
from copy import deepcopy
from unittest.mock import patch

from bench.soak.origin.test_limits import SyntheticOrigin
from evidence.server_build.b9923a21.rollout import samples
from . import assessment


class Lifetime(SyntheticOrigin):
    def setUp(self):
        super().setUp()

        def service():
            return dict(origin=self.sample(), parent=dict(peak_bytes=48 << 20))

        self.ready = service()
        self.rows = [dict(self.sample(), began_ns=t, ended_ns=t + 1, soft=512, hard=512,
                          threads=17, sockets=2, fds=42, fd_retries=0, service=service())
                     for t in (10, 20)]
        self.observations = [self.ready["origin"]]
        for row in self.rows:
            self.observations.extend((row, row["service"]["origin"]))

    def check(self):
        original = deepcopy((self.ready, self.rows))
        try:
            return assessment.check_lifetime(self.ready, self.rows)
        finally:
            self.assertEqual((self.ready, self.rows), original)

    def test_single_decrease_anywhere_in_lifetime(self):
        self.assertEqual(self.check(), 0)
        for i, observation in enumerate(self.observations[1:], 1):
            with self.subTest(position=i), patch.dict(observation, hwm_kib=32764):
                self.assertEqual(self.check(), 4)
        with patch.dict(self.rows[1], hwm_kib=32764):
            self.assertEqual(self.check(), 4)
            with self.assertRaisesRegex(ValueError, "lifetime counter decreased"):
                samples.validate(self.rows)

    def test_plateau_below_original_high_water_counts_once(self):
        for observation in self.observations[1:]:
            observation["hwm_kib"] -= 4
        self.assertEqual(self.check(), 4)

    def test_larger_or_second_decrease_even_after_recovery(self):
        with patch.dict(self.observations[-1], hwm_kib=32763), self.assertRaises(ValueError):
            self.check()
        for second in (2, 3, 4):
            with (self.subTest(second=second), patch.dict(self.rows[0], hwm_kib=32766),
                  patch.dict(self.observations[second], hwm_kib=32764 if second == 2 else 32766),
                  self.assertRaises(ValueError)):
                self.check()

    def test_ceilings_even_at_readiness_and_after_last_sample(self):
        for observation in self.observations:
            observation.update(hwm_kib=176 << 10, peak_bytes=384 << 20)
        for service in (self.ready, *(row["service"] for row in self.rows)):
            service["parent"]["peak_bytes"] = 384 << 20
        self.assertEqual(self.check(), 0)
        for i, observation in enumerate(self.observations):
            for key in ("hwm_kib", "peak_bytes"):
                with (self.subTest(position=i, key=key), patch.dict(observation, {key: observation[key] + 1}),
                      self.assertRaises(ValueError)):
                    self.check()
        parent = self.rows[-1]["service"]["parent"]
        with patch.dict(parent, peak_bytes=(384 << 20) + 1), self.assertRaises(ValueError):
            self.check()

    def test_no_allowance_for_other_regressions(self):
        self.rows[1]["hwm_kib"] -= 4
        for i, observation in enumerate(self.observations[1:], 1):
            for item, change in ((observation, dict(peak_bytes=(40 << 20) - 1)),
                                 (observation, dict(rss_kib=32769)),
                                 (observation["cpu"], dict(usage_usec=8999999)),
                                 (observation["cpu"], dict(nr_throttled=2)),
                                 (observation["cpu"], dict(throttled_usec=1233)),
                                 (observation["events"], dict(oom=1)),
                                 (observation["identity"], dict(pid=4243)),
                                 (observation["identity"], dict(start_ticks=12346)),
                                 (observation["identity"], dict(group_inode=1))):
                with self.subTest(position=i, change=change), patch.dict(item, change), self.assertRaises(ValueError):
                    self.check()
        for row in self.rows:
            with patch.dict(row["service"]["parent"], peak_bytes=(48 << 20) - 1), self.assertRaises(ValueError):
                self.check()

    def test_only_original_archives_are_eligible(self):
        with self.assertRaisesRegex(ValueError, "not a reviewed ZIP"):
            assessment.assess(b"repacked")
