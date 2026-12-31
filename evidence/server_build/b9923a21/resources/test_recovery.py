"""Exercise isolated recovery replay with synthetic placement and timing, without traffic."""
from copy import deepcopy
from importlib import import_module
import json
from pathlib import Path
from unittest.mock import patch

from bench.soak.origin import sockets
from bench.soak.origin.test_limits import PID, SyntheticOrigin
from bench.soak.origin.test_sockets import HEADER, entry

repeat = import_module("evidence.server_build.97696b55.resources.level.repeat")
SECOND = 1_000_000_000
MS = 1_000_000


class Recovery(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        # Borrow the RC8 exchange counts only as a fixture. Its failed run stays unchanged.
        row = self.record = json.loads(Path(repeat.__file__).with_name("dotnet.json").read_bytes())
        del row["error"], row["passed"]
        base = dict(self.sample(), peak_bytes=384 << 20, hwm_kib=176 << 10)
        row["origin_identity"] = {k: base["identity"][k] for k in ("pid", "start_ticks", "group_inode")}
        row["cadence_seconds"] = 30

        def sample(at):
            return dict(deepcopy(base), began_ns=at, ended_ns=at + MS)

        row["limits"] = [sample(SECOND)]
        for i, wave in enumerate(row["waves"]):
            due = (2 + 30 * i) * SECOND
            wave.update(due_ns=due, started_ns=due + 10 * MS, idle_started_ns=due + 2 * SECOND,
                        idle_ns=28 * SECOND, threads=18)
            for stage in wave["samples"]:
                stage["listener"] = dict(port=row["origin_port"], fd=3, inode=103)
                stage["socket_fds"] = {str(fd): 100 + fd for fd in range(3, 3 + stage["sockets"])}
            recovered = wave["samples"][-1]
            wave.update(fds=recovered["fds"], socket_fds=recovered["socket_fds"].copy())
            row["limits"].append(sample(due + 30 * SECOND))
        row["limits"].append(sample(603 * SECOND))
        queue = dict(listener=dict(port=row["origin_port"], fd=3, inode=103),
                     queued=0, sockets=2, threads=18, fds=51, syn_recv=0, soft=512, hard=512,
                     ListenDrops=0, ListenOverflows=0, somaxconn=4096, tcp_max_syn_backlog=2048,
                     backlog=1024, ss_queued=0)
        row["queues"] = dict(samples=[dict(queue, began_ns=t, ended_ns=t + MS)
                                      for t in range(1500 * MS, 603 * SECOND, 500 * MS)])
        repeat.validate(row, isolated=True)

    def reject(self, target, **change):
        with self.subTest(fields=list(change)), patch.dict(target, change), self.assertRaises(ValueError):
            repeat.validate(self.record, isolated=True)

    def test_placement_and_pressure_are_rechecked_between_waves(self):
        row = self.record
        self.reject(row, limits=row["limits"][:-1])
        self.reject(row["origin_identity"], pid=1)
        point = row["limits"][8]
        self.reject(point["identity"], start_ticks=12346)
        self.reject(point, processes=2)
        self.reject(point, swap="max")
        self.reject(point["events"], high=1)
        self.reject(row["limits"][-1], peak_bytes=(384 << 20) + 1)
        self.reject(row["limits"][-1], hwm_kib=(176 << 10) + 1)

    def test_queue_sampling_through_the_final_quiet_check(self):
        queue = self.record["queues"]
        samples = queue["samples"]
        self.reject(samples[20], queued=57)
        self.reject(samples[-1], ListenOverflows=1)
        self.reject(queue, samples=samples[1:])
        self.reject(queue, samples=samples[:20] + samples[21:])
        self.reject(queue, samples=samples[:-1])

    def test_socket_identities_include_duplicates_but_skip_pipes(self):
        (self.process / "fd").mkdir()
        for fd, link in enumerate(("socket:[71]", "socket:[71]", "socket:[72]", "pipe:[73]")):
            (self.process / "fd" / str(fd)).symlink_to(link)
        (self.process / "net").mkdir()
        (self.process / "net/tcp").write_text(HEADER + entry("0A", 71) + entry("01", 72))
        seen = {}
        snapshot = sockets.snapshot(PID, 8000, self.proc, socket_fds=seen)
        self.assertEqual(seen, {"0": 71, "1": 71, "2": 72})
        self.assertEqual(snapshot["sockets"], len(seen))

    def test_fixed_cadence_and_five_second_recovery(self):
        self.reject(self.record, cadence_seconds=2)
        wave = self.record["waves"][4]
        self.reject(wave, due_ns=wave["due_ns"] - 1)
        wave.update(started_ns=wave["due_ns"] + 100 * MS, recovery_ns=5 * SECOND,
                    idle_started_ns=wave["due_ns"] + 6 * SECOND, idle_ns=24 * SECOND)
        repeat.validate(self.record, isolated=True)
        self.reject(wave, started_ns=wave["due_ns"] + 100 * MS + 1)
        self.reject(wave, idle_ns=wave["idle_ns"] - 1)
        self.reject(wave, recovery_ns=5 * SECOND + 1)

    def test_recovery_keeps_the_descriptor_reserve_and_thread_budget(self):
        waves = self.record["waves"]
        stage = waves[5]["samples"][0]
        self.reject(waves[5], fds=449)
        self.reject(stage, fds=449)
        self.reject(stage, listener=dict(stage["listener"], inode=999), socket_fds={"3": 999, "4": 104})
        self.reject(stage, socket_fds={"3": 103})
        self.reject(stage, sockets=3, socket_fds={"3": 103, "4": 104, "5": 105})
        stage["fds"] = 448
        waves[11]["threads"] = waves[12]["threads"] = 23
        waves[13]["threads"] = 22
        repeat.validate(self.record, isolated=True)
        self.reject(waves[13], threads=23)
