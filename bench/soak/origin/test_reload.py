"""Check the two worker generations and their upstreams without opening sockets."""
import json
from pathlib import Path
from unittest import TestCase

from evidence.server_build.edge import validate
from evidence.server_build.test_edge import fixture

from .reload import check_log, check_refill, endpoint
from .test_sockets import HEADER, entry

WORKERS = ["11", "12", "13", "14"]
PORTS = [8000, 8001]
BUSY = "13 GET /echo?busy REJECTED - - 503\n"
FRESH = "14 GET /echo?fresh PASSED 127.0.0.1:8001 200 200\n"


def post(i):
    slot = 2 if i == 55 else i % 2
    return f"{WORKERS[slot]} POST /sum?{i} PASSED 127.0.0.1:{PORTS[slot // 2]} 200 200\n"


LOG = BUSY + post(0) + FRESH + "".join(post(i) for i in range(55, 0, -1))


class Reload(TestCase):
    def test_listener_retires_before_the_old_readers(self):
        active = entry("01", 82) * 55 + entry("01", 85, port=8001) + entry("06", 0)
        self.assertEqual(endpoint(HEADER + entry("0A", 71) + active, 8000), [1, 55])
        self.assertEqual(endpoint(HEADER + active, 8000), [0, 55])
        for text in ("", active, HEADER + "truncated\n"):
            with self.assertRaises(ValueError):
                endpoint(text, 8000)

    def test_only_the_replacement_can_refill_all_places(self):
        full = "14 GET /echo?full REJECTED - - 503\n"
        uploads = "".join(f"13 POST /sum?{i} PASSED 127.0.0.1:8001 200 200\n" for i in range(56, 112))
        log = LOG + full + uploads
        self.assertEqual(check_refill(log, PORTS, WORKERS),
                         dict(old=[27, 28], new=1, rejected=2, replacement=1, refilled=56))
        for change in (uploads.replace("13 POST", "12 POST", 1), uploads.replace("8001", "8000", 1),
                       uploads.replace("?56 ", "?55 "), uploads.replace("?111 ", "?110 "), uploads.rstrip()):
            with self.assertRaises(ValueError):
                check_refill(LOG + full + change, PORTS, WORKERS)
        for invalid in (LOG, LOG + uploads + full, log.replace("?full REJECTED - -", "?full PASSED 127.0.0.1:8001 503")):
            with self.assertRaises(ValueError):
                check_refill(invalid, PORTS, WORKERS)

    def test_saved_reload_is_bound_to_both_origins(self):
        directory = Path(__file__).resolve().parents[3] / "evidence/server_build/1b9c934e/reload"
        for language in ("dotnet", "blood", "rattle"):
            single, expected = fixture(language)
            row = json.loads((directory / f"{language}.json").read_text())
            validate(row, *expected, across_reload=True)
            for invalid in (single, row | {"retired": 1}, row | {"drained": False},
                            row | {"free": [pair[::-1] for pair in row["free"]]},
                            row | {"events": row["events"][:-1]}, row | {"files": {}},
                            row | {"proxy": row["proxy"] | {"old": [0, 55]}}):
                with self.assertRaises(ValueError):
                    validate(invalid, *expected, across_reload=True)

    def test_old_upload_releases_one_place_on_new_generation(self):
        self.assertEqual(check_log(LOG, PORTS, WORKERS),
                         dict(old=[27, 28], new=1, rejected=1, replacement=1))
        # The replacement requests need not use both new workers.
        self.assertEqual(check_log(LOG.replace("14 GET", "13 GET"), PORTS, WORKERS)["new"], 1)

    def test_draining_origin_cannot_claim_a_post_stop_reading(self):
        directory = Path(__file__).resolve().parents[3] / "evidence/server_build/1b9c934e/reload/drain"
        for language in ("dotnet", "blood", "rattle"):
            _, expected = fixture(language)
            row = json.loads((directory / f"{language}.json").read_text())
            validate(row, *expected, across_reload=True, drain=True)
            with self.assertRaises(ValueError):
                validate(row, *expected, across_reload=True)
            for changes in (dict(free=row["free"][:3] + [row["free"][2]] + row["free"][4:]),
                            dict(checked=111), dict(log_rows=114), dict(gets=[503, 200]),
                            dict(listener=[[1, 55], [1, 55], [0, 54]]), dict(drained=False),
                            dict(events=row["events"][:-1]), dict(proxy=row["proxy"] | {"refilled": 55})):
                with self.assertRaises(ValueError):
                    validate(row | changes, *expected, across_reload=True, drain=True)

    def test_wrong_worker_route_or_order(self):
        for before, after in (
            ("REJECTED - -", "PASSED 127.0.0.1:8001 503"),
            ("13 GET", "11 GET"), ("14 GET", "99 GET"),
            (FRESH, FRESH.replace("8001", "8000")),
            (post(55), post(55).replace("13 POST", "11 POST")),
            (post(13), post(13).replace("8000", "8001")),
            (post(53), post(51)), (post(1), ""), (post(2), post(2) * 2),
            (post(0) + FRESH, FRESH + post(0)),
            ("8000 200 200", "8000, 127.0.0.1:8000 502, 200 200"),
        ):
            with self.subTest(after=after), self.assertRaises(ValueError):
                check_log(LOG.replace(before, after, 1), PORTS, WORKERS)
        for text in (LOG.rstrip(), LOG.replace("12 POST", "11 POST")):
            with self.assertRaises(ValueError):
                check_log(text, PORTS, WORKERS)
